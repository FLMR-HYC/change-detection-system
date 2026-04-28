import os
import uuid
import logging
import base64
import tempfile
import time
import json
from typing import List, Optional, Dict, Any
from datetime import datetime
import re
import oss2
from fastapi import FastAPI, UploadFile, File, HTTPException, Form, Body, Query, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.status import HTTP_400_BAD_REQUEST, HTTP_500_INTERNAL_SERVER_ERROR
from sqlalchemy.orm import Session


from .config import settings
from .services.model_service import call_cloud_model
from .services.ssh_service import get_ssh_service
from database.database import init_db, get_db
from database.schemas.auth import UserLogin, UserRegister, Token, UserResponse
from database.services.auth_service import (
    authenticate_user,
    create_access_token,
    get_password_hash,
    get_user_by_username,
)
from .dependencies.auth import get_current_user
from database.models.user import User


# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

app = FastAPI(title="Change Detection Backend", version="0.2.0")

# CORS
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

BACKEND_ROOT = os.path.dirname(os.path.dirname(__file__))
UPLOAD_DIR = os.path.join(BACKEND_ROOT, "uploads")
PUBLIC_DIR = os.path.join(UPLOAD_DIR, "public")
PUBLIC_RESULTS_DIR = os.path.join(PUBLIC_DIR, "results")
PUBLIC_REPORTS_DIR = os.path.join(PUBLIC_DIR, "reports")
DATA_DIR = os.path.join(BACKEND_ROOT, "data")
INSPECTION_RECORDS_FILE = os.path.join(DATA_DIR, "inspection_records.json")

os.makedirs(PUBLIC_RESULTS_DIR, exist_ok=True)
(os.makedirs(PUBLIC_REPORTS_DIR, exist_ok=True))
os.makedirs(UPLOAD_DIR, exist_ok=True)
os.makedirs(DATA_DIR, exist_ok=True)

# 初始化数据库（应用启动时）
@app.on_event("startup")
async def startup_event():
    """应用启动时初始化数据库"""
    try:
        init_db()
        logger.info("数据库初始化成功")
    except Exception as e:
        logger.error(f"数据库初始化失败: {e}")


# 阿里云 OSS 根目录前缀（批量检测云端文件夹的起始目录）
ALIYUN_ROOT_PREFIX = (settings.aliyun_root_prefix or "").strip("/") + ("/" if settings.aliyun_root_prefix else "")


@app.get("/api/health")
async def health():
    return {"status": "OK", "timestamp": settings.now_iso()}


# ============== 认证相关API ==============

@app.post("/api/auth/register", response_model=UserResponse)
async def register(
    user_data: UserRegister,
    db: Session = Depends(get_db)
):
    """
    用户注册
    """
    # 检查用户名是否已存在
    existing_user = get_user_by_username(db, user_data.username)
    if existing_user:
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST,
            detail="用户名已存在"
        )
    
    # 创建新用户
    hashed_password = get_password_hash(user_data.password)
    new_user = User(
        username=user_data.username,
        password_hash=hashed_password,
        email=user_data.email,
        role="user",
        is_active=True
    )
    
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    
    logger.info(f"新用户注册: {new_user.username}")
    return new_user


@app.post("/api/auth/login", response_model=Token)
async def login(
    user_data: UserLogin,
    db: Session = Depends(get_db)
):
    """
    用户登录
    返回JWT Token
    """
    # 验证用户
    user = authenticate_user(db, user_data.username, user_data.password)
    if not user:
        raise HTTPException(
            status_code=HTTP_400_BAD_REQUEST,
            detail="用户名或密码错误"
        )
    
    # 生成Token
    access_token = create_access_token(data={"sub": user.username})
    
    logger.info(f"用户登录: {user.username}")
    return {"access_token": access_token, "token_type": "bearer"}


@app.get("/api/auth/me", response_model=UserResponse)
async def get_me(current_user: User = Depends(get_current_user)):
    """
    获取当前登录用户信息
    """
    return current_user


@app.get("/api/aliyun-connect")
async def aliyun_connect():
    """
    批量检测导航点击时调用：
    - 使用配置中的阿里云凭据尝试连接到 OSS bucket
    - 固定以 ALIYUN_ROOT_PREFIX 作为后续浏览的根目录前缀
    成功 / 失败都返回清晰信息，供前端 alert 提示。
    """
    access_key_id = settings.aliyun_access_key_id
    access_key_secret = settings.aliyun_access_key_secret
    endpoint = settings.aliyun_oss_endpoint
    bucket_name = settings.aliyun_oss_bucket

    missing = [
        name
        for name, value in [
            ("aliyun_access_key_id", access_key_id),
            ("aliyun_access_key_secret", access_key_secret),
            ("aliyun_oss_endpoint", endpoint),
            ("aliyun_oss_bucket", bucket_name),
            ("aliyun_root_prefix", ALIYUN_ROOT_PREFIX),
        ]
        if not value
    ]
    if missing:
        msg = f"缺少阿里云配置项: {', '.join(missing)}（请在 .env 中配置）"
        logger.error(msg)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=msg)

    try:
        auth = oss2.Auth(access_key_id, access_key_secret)
        bucket = oss2.Bucket(auth, endpoint, bucket_name)

        # 通过获取 bucket 信息验证连通性与权限
        bucket_info = bucket.get_bucket_info()
        logger.info(
            "[Aliyun] 连接成功: bucket=%s, location=%s, storage_class=%s",
            bucket_name,
            bucket_info.location,
            bucket_info.storage_class,
        )

        # 可选：在指定前缀下尝试列举一个对象，验证前缀可访问
        root_prefix = ALIYUN_ROOT_PREFIX
        _ = next(oss2.ObjectIterator(bucket, prefix=root_prefix), None)

        return {
            "status": "success",
            "bucket": bucket_name,
            "endpoint": endpoint,
            "root_prefix": root_prefix,
            "location": bucket_info.location,
            "storage_class": bucket_info.storage_class,
        }
    except oss2.exceptions.NoSuchBucket:
        msg = f"阿里云 bucket 不存在: {bucket_name}"
        logger.error(msg)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=msg)
    except oss2.exceptions.AccessDenied:
        msg = f"无权访问阿里云 bucket: {bucket_name}，请检查 AccessKey 与权限策略"
        logger.error(msg)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=msg)
    except Exception as exc:  # noqa: BLE001
        logger.exception("连接阿里云 OSS 失败: %r", exc)
        raise HTTPException(
            HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"连接阿里云 OSS 失败: {exc}",
        )


def _get_aliyun_bucket_and_root() -> tuple[oss2.Bucket, str]:
    """
    工具函数：
    - 使用 settings 中的配置创建 Bucket 客户端
    - 返回 (bucket, ALIYUN_ROOT_PREFIX)
    """
    access_key_id = settings.aliyun_access_key_id
    access_key_secret = settings.aliyun_access_key_secret
    endpoint = settings.aliyun_oss_endpoint
    bucket_name = settings.aliyun_oss_bucket

    missing = [
        name
        for name, value in [
            ("aliyun_access_key_id", access_key_id),
            ("aliyun_access_key_secret", access_key_secret),
            ("aliyun_oss_endpoint", endpoint),
            ("aliyun_oss_bucket", bucket_name),
            ("aliyun_root_prefix", ALIYUN_ROOT_PREFIX),
        ]
        if not value
    ]
    if missing:
        msg = f"缺少阿里云配置项: {', '.join(missing)}（请在 .env 中配置）"
        logger.error(msg)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=msg)

    try:
        auth = oss2.Auth(access_key_id, access_key_secret)
        bucket = oss2.Bucket(auth, endpoint, bucket_name)
        # 简单验证 bucket 是否存在 / 可访问
        bucket.get_bucket_info()
        return bucket, ALIYUN_ROOT_PREFIX
    except oss2.exceptions.NoSuchBucket as exc:
        msg = f"阿里云 bucket 不存在: {bucket_name}"
        logger.error(msg)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=msg) from exc
    except oss2.exceptions.AccessDenied as exc:
        msg = f"无权访问阿里云 bucket: {bucket_name}，请检查 AccessKey 与权限策略"
        logger.error(msg)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=msg) from exc
    except Exception as exc:  # noqa: BLE001
        logger.exception("初始化阿里云 OSS 失败: %r", exc)
        raise HTTPException(
            HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"初始化阿里云 OSS 失败: {exc}",
        ) from exc


@app.get("/api/aliyun-routes")
async def aliyun_routes():
    """
    列出 OSS 根目录(ALIYUN_ROOT_PREFIX) 下的一层子目录名，作为“航线”下拉框选项。

    示例：
    - root_prefix: fh_sync/.../e3ed.../
    - routes: ChangJ, ChangJ1, HZH ...
    """
    try:
        bucket, root_prefix = _get_aliyun_bucket_and_root()
    except HTTPException:
        raise

    # 航线来自 root_prefix 下一层目录
    base_prefix = root_prefix.rstrip("/") + "/"

    logger.info("[AliyunRoutes] root_prefix=%s, base_prefix=%s", root_prefix, base_prefix)

    routes: list[dict[str, str]] = []
    inspected_any = False
    try:
        for obj in oss2.ObjectIterator(bucket, prefix=base_prefix, delimiter="/"): 
            inspected_any = True
            if getattr(obj, "is_prefix", lambda: False)():
                full = getattr(obj, "prefix", None) or getattr(obj, "key", "") or ""
                if not full:
                    continue
                if full.rstrip("/") == base_prefix.rstrip("/"):
                    continue
                name = full[len(base_prefix):].strip("/")
                if not name:
                    continue
                routes.append({"name": name, "prefix": full})

        # 去重 & 排序
        uniq: dict[str, str] = {}
        for r in routes:
            uniq[r["name"]] = r["prefix"]
        routes = [{"name": k, "prefix": uniq[k]} for k in sorted(uniq.keys())]

        logger.info(
            "[AliyunRoutes] collected routes under %s: count=%d, routes=%s",
            base_prefix,
            len(routes),
            [r["name"] for r in routes],
        )
        if not inspected_any:
            logger.warning("[AliyunRoutes] ObjectIterator returned no entries under prefix=%s", base_prefix)
    except Exception as exc:  # noqa: BLE001
        logger.exception("列出阿里云航线失败: %r", exc)
        raise HTTPException(
            HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"列出阿里云航线失败: {exc}",
        ) from exc

    return {
        "status": "success",
        "root_prefix": root_prefix,
        "base_prefix": base_prefix,
        "routes": routes,
    }


@app.get("/api/aliyun-folders")
async def aliyun_folders(
    route: str = Query(..., description="航线名称(子目录名)，例如 ChangJ"),
):
    """
    根据“航线”列出该航线目录下的一层子目录（日期目录），用于 T1/T2 下拉框。

    目录结构约定：
    - root_prefix/{route}/{date}/...images

    返回值字段保持为 folders，便于前端复用：
    - folders: [".../{route}/2025-07-14/", ".../{route}/2025-08-24/", ...]
    """
    try:
        bucket, root_prefix = _get_aliyun_bucket_and_root()
    except HTTPException:
        # 直接向上抛出，让 FastAPI 处理
        raise

    # 航线目录：root_prefix/{route}/
    route_name = (route or "").strip().strip("/")
    if not route_name:
        raise HTTPException(HTTP_400_BAD_REQUEST, detail="缺少参数 route")
    route_prefix = root_prefix.rstrip("/") + "/" + route_name + "/"

    logger.info(
        "[AliyunFolders] root_prefix=%s, route=%s, route_prefix=%s",
        root_prefix,
        route_name,
        route_prefix,
    )

    # 使用 delimiter='/' 仅列出 route_prefix 下的一层目录
    folders: list[str] = []
    inspected_any = False
    try:
        for obj in oss2.ObjectIterator(bucket, prefix=route_prefix, delimiter="/"):
            inspected_any = True
            # 目录前缀对象或文件对象都会走这里，我们都打印一下，方便排查
            prefix_attr = getattr(obj, "prefix", None)
            key_attr = getattr(obj, "key", None)
            logger.info(
                "[AliyunFolders] iter obj: is_prefix=%s, prefix=%s, key=%s",
                getattr(obj, "is_prefix", lambda: False)(),
                prefix_attr,
                key_attr,
            )

            # 目录前缀对象
            if getattr(obj, "is_prefix", lambda: False)():
                # 有的 SDK 版本目录信息在 obj.prefix，有的只在 obj.key，这里统一兼容
                full = getattr(obj, "prefix", None) or getattr(obj, "key", "") or ""
                if not full:
                    continue
                # 跳过根前缀本身
                if full.rstrip("/") == route_prefix.rstrip("/"):
                    continue
                # 只保留目录名部分，展示更友好；值仍然返回完整 OSS 前缀
                name = full[len(route_prefix) :].strip("/")
                if not name:
                    continue
                folders.append(full)
        # 去重 & 排序，便于前端展示
        folders = sorted(set(folders))
        logger.info(
            "[AliyunFolders] collected folders under %s: count=%d, folders=%s",
            route_prefix,
            len(folders),
            folders,
        )
        if not inspected_any:
            logger.warning("[AliyunFolders] ObjectIterator returned no entries under prefix=%s", route_prefix)
    except Exception as exc:  # noqa: BLE001
        logger.exception("列出阿里云目录失败: %r", exc)
        raise HTTPException(
            HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"列出阿里云目录失败: {exc}",
        ) from exc

    logger.info(
        "[AliyunFolders] date folders under %s: %s",
        route_prefix,
        [f[len(route_prefix):].strip("/") for f in folders],
    )

    return {
        "status": "success",
        "root_prefix": root_prefix,
        "route_prefix": route_prefix,
        "folders": folders,
    }

def _extract_date_from_filename(name: str) -> Optional[str]:
    if not name:
        return None
    # 支持 20251217、2025-12-17、2025_12_17 等
    m = re.search(r'(20\d{2})[-_]?(\d{2})[-_]?(\d{2})', name)
    if not m:
        return None
    y, mo, d = m.groups()
    return f"{y}-{mo}-{d}"

async def handle_polder_upload(local_image1: str, local_image2: str, extracted_date: str):
    """
    仅在选择圈圩(ChangeFormer)时调用：
    - 以图片名中提取的日期(YYYY-MM-DD)为前缀，创建 {single}/{YYYY-MM-DD-随机6位}/{A,B}
    - 上传两张图片为 A/1.png 与 B/1.png
    - 不运行任何推理脚本，只返回远程保存路径
    """
    start_time = time.time()
    logger.info("[CF] 圈圩预处理流程开始")

    ssh = get_ssh_service()
    if not ssh.connect():
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="SSH 连接失败")

    # 构造任务目录：YYYY-MM-DD-xxxxxx
    t_dir_start = time.time()
    suffix = uuid.uuid4().hex[:6]
    folder_name = f"{extracted_date}-{suffix}"
    base_dir = f"{settings.SSH_CHANGEFORMER_SINGLE_DIR}/{folder_name}"
    dir_a = f"{base_dir}/A"
    dir_b = f"{base_dir}/B"

    # 创建目录
    label_dir = f"{base_dir}/label"
    list_dir = f"{base_dir}/list"
    for d in [base_dir, dir_a, dir_b, label_dir, list_dir]:
        ok, _, err = ssh.execute_command(f"mkdir -p '{d}'")
        if not ok:
            raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"创建目录失败: {d} {err}")
    t_dir = time.time() - t_dir_start

    # 上传文件到远程
    t_upload_start = time.time()
    remote_a = f"{dir_a}/1.png"
    remote_b = f"{dir_b}/1.png"
    if not ssh.upload_file(local_image1, remote_a):
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="上传 T1 失败")
    if not ssh.upload_file(local_image2, remote_b):
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="上传 T2 失败")
    t_upload = time.time() - t_upload_start

    # 预处理：复制 label 与生成 list/test.txt
    t_aux_start = time.time()
    label_source = f"{settings.SSH_CHANGEFORMER_REAL_TEST_DIR}/1.png"
    label_file = f"{label_dir}/1.png"
    ok, _, err = ssh.execute_command(f"cp '{label_source}' '{label_file}'")
    if not ok:
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"复制 label 失败: {err}")

    list_file = f"{list_dir}/test.txt"
    # 为兼容部分数据集使用 np.loadtxt 读取单行会返回标量而非数组的情况，这里写入两行相同文件名
    ok, _, err = ssh.execute_command(f"printf '1.png\n1.png\n' > '{list_file}'")
    if not ok:
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"生成 list/test.txt 失败: {err}")
    t_aux = time.time() - t_aux_start

    # 验证
    t_verify_start = time.time()
    ssh.execute_command(f"ls -lh '{dir_a}' || true")
    ssh.execute_command(f"ls -lh '{dir_b}' || true")
    ssh.execute_command(f"ls -lh '{label_dir}' || true")
    ssh.execute_command(f"ls -lh '{list_dir}' || true")
    t_verify = time.time() - t_verify_start

    total_time = time.time() - start_time
    logger.info("[CF] 圈圩预处理流程完成")
    logger.info(f"[CF]  - 创建任务目录与子目录耗时: {t_dir:.2f}秒")
    logger.info(f"[CF]  - 上传 A/B 图片耗时: {t_upload:.2f}秒")
    logger.info(f"[CF]  - 准备 label 与 list 耗时: {t_aux:.2f}秒")
    logger.info(f"[CF]  - 验证文件耗时: {t_verify:.2f}秒")
    logger.info(f"[CF]  - 总耗时: {total_time:.2f}秒")

    return {
        "status": "success",
        "message": "圈圩(ChangeFormer) 预处理完成，图片与辅助文件已就绪",
        "remote_dir": base_dir,
        "image1_path": remote_a,
        "image2_path": remote_b,
        "label_file": label_file,
        "list_file": list_file,
        "resultImage": None,
        "stats": {"status": "uploaded"}
    }

async def _copy_to_input_and_run_changeformer_batch(task_dir: str, extracted_date: str):
    """
    批量圈圩检测推理流程：
    - 将 task_dir 下的 A/B/label/list 复制到固定 input 目录
    - 执行 ChangeFormer 批量推理脚本
    - 查找所有结果图片（eval_*.jpg）
    - 将结果图片压缩为zip并下载到本地，返回下载URL
    """
    start_time = time.time()
    logger.info("[CF] ==== ChangeFormer 批量推理流程开始 ====")

    ssh = get_ssh_service()
    if not ssh.connect():
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="SSH 连接失败")

    input_dir = settings.CF_INPUT_DIR
    # 清空并准备 input 目录
    prep_start = time.time()
    prep_cmd = (
        f"mkdir -p '{input_dir}' && "
        f"rm -rf '{input_dir}/A' '{input_dir}/B' '{input_dir}/label' '{input_dir}/list' && "
        f"cp -r '{task_dir}/A' '{input_dir}/A' && "
        f"cp -r '{task_dir}/B' '{input_dir}/B' && "
        f"cp -r '{task_dir}/label' '{input_dir}/label' && "
        f"cp -r '{task_dir}/list' '{input_dir}/list'"
    )
    ok, stdout, stderr = ssh.execute_command(prep_cmd)
    if not ok:
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"准备 input 目录失败: {stderr}")
    prep_time = time.time() - prep_start
    logger.info(f"[CF] 准备 input 目录耗时: {prep_time:.2f}秒")

    vis_root = task_dir.rstrip('/') + '/'
    logger.info(f"ChangeFormer 批量任务目录: {task_dir} (日期: {extracted_date})")
    cmd = (
        f"CUDA_VISIBLE_DEVICES={settings.CF_CUDA_VISIBLE} "
        f"{settings.CF_PYTHON} {settings.CF_EVAL_SCRIPT} "
        f"--split test --net_G {settings.CF_NET_G} --embed_dim {settings.CF_EMBED_DIM} "
        f"--img_size {settings.CF_IMG_SIZE} --vis_root '{vis_root}' "
        f"--checkpoints_root '{settings.CF_CHECKPOINTS_ROOT}' --checkpoint_name {settings.CF_CHECKPOINT_NAME} "
        f"--gpu_ids {settings.CF_GPU_IDS} --project_name {settings.CF_PROJECT_NAME} --data_name {settings.CF_DATA_NAME}"
    )
    log_file = f"{vis_root}inference.log"

    # 同步执行推理，将stdout/stderr重定向到 inference.log 中
    infer_start = time.time()
    run_cmd = (
        f"cd '{settings.SSH_CHANGEFORMER_ROOT}' && "
        f"bash -lc \"{cmd}\" > '{log_file}' 2>&1"
    )
    logger.info(f"执行 ChangeFormer 批量推理命令: {cmd}")
    ok, stdout, stderr = ssh.execute_command(run_cmd)
    if not ok:
        logger.error(f"ChangeFormer 批量推理失败: {stderr}")
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"ChangeFormer 批量推理失败: {stderr}")
    infer_time = time.time() - infer_start
    logger.info(f"[CF] 推理脚本执行耗时: {infer_time:.2f}秒")

    # 根据 vis_root 与 project_name 推断结果目录
    project_dir = f"{vis_root}{settings.CF_PROJECT_NAME}".rstrip("/")
    logger.info(f"ChangeFormer 结果目录预期为: {project_dir}")

    # 查找所有结果图片（eval_*.jpg）
    find_start = time.time()
    ls_cmd = f"ls -1 '{project_dir}'/eval_*.jpg 2>/dev/null | sort -V"
    ok_ls, out_ls, _ = ssh.execute_command(ls_cmd)
    if not ok_ls or not out_ls.strip():
        # 兜底：查找所有jpg文件
        logger.warning("未找到 eval_*.jpg，尝试查找所有 .jpg 文件")
        ls_cmd = f"ls -1 '{project_dir}'/*.jpg 2>/dev/null | sort -V"
        ok_ls, out_ls, _ = ssh.execute_command(ls_cmd)
        if not ok_ls or not out_ls.strip():
            logger.error(f"未在 {project_dir} 中找到任何 .jpg 结果文件")
            raise HTTPException(
                HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"未找到 ChangeFormer 结果图片 (目录: {project_dir})"
            )
    
    result_files = [p.strip() for p in out_ls.strip().split('\n') if p.strip()]
    logger.info(f"找到 {len(result_files)} 个结果文件")
    find_time = time.time() - find_start

    # 压缩结果图片为zip
    zip_start = time.time()
    zip_name = f"polder_results_{uuid.uuid4().hex[:8]}.zip"
    remote_zip = f"{task_dir}/{zip_name}"
    # 将所有结果图片压缩到zip中（使用find命令确保找到所有jpg文件）
    zip_cmd = f"cd '{project_dir}' && find . -maxdepth 1 -name '*.jpg' -type f -exec zip -q '{remote_zip}' {{}} +"
    logger.info(f"压缩结果命令: {zip_cmd}")
    ok, stdout, stderr = ssh.execute_command(zip_cmd)
    if not ok:
        logger.error(f"压缩结果失败: {stderr}")
        # 检查zip文件是否创建成功
        ok_check, _, _ = ssh.execute_command(f"test -f '{remote_zip}'")
        if not ok_check:
            raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"压缩结果失败: {stderr}")
    zip_time = time.time() - zip_start
    logger.info(f"[CF] 压缩结果耗时: {zip_time:.2f}秒")

    # 下载zip到本地可访问目录
    dl_start = time.time()
    local_zip = os.path.join(PUBLIC_RESULTS_DIR, zip_name)
    if os.path.exists(local_zip):
        # 避免被占用，追加随机后缀
        base, ext = os.path.splitext(zip_name)
        zip_name = f"{base}_{uuid.uuid4().hex[:6]}{ext}"
        local_zip = os.path.join(PUBLIC_RESULTS_DIR, zip_name)
    
    logger.info(f"下载 ChangeFormer 结果zip: {remote_zip} -> {local_zip}")
    if not ssh.download_file(remote_zip, local_zip):
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="下载 ChangeFormer 结果zip失败")
    dl_time = time.time() - dl_start
    logger.info(f"[CF] 结果zip下载耗时: {dl_time:.2f}秒")

    results_url = f"/static/results/{zip_name}"

    total_time = time.time() - start_time
    logger.info("[CF] ==== ChangeFormer 批量推理流程完成 ====")
    logger.info(f"[CF]  - 准备 input 目录: {prep_time:.2f}秒")
    logger.info(f"[CF]  - 推理脚本执行: {infer_time:.2f}秒")
    logger.info(f"[CF]  - 查找结果文件: {find_time:.2f}秒")
    logger.info(f"[CF]  - 压缩结果: {zip_time:.2f}秒")
    logger.info(f"[CF]  - 下载结果zip: {dl_time:.2f}秒")
    logger.info(f"[CF]  - 总耗时: {total_time:.2f}秒")

    return {
        "started": ok,
        "cmd": cmd,
        "vis_root": vis_root,
        "input_dir": input_dir,
        "log_file": log_file,
        "project_dir": project_dir,
        "task_dir": task_dir,  # 添加 task_dir，用于报告生成
        "remote_result_files": result_files,
        "result_count": len(result_files),
        "results_url": results_url,
        "zip_name": zip_name,
        "remote_zip": remote_zip,
    }

async def _copy_to_input_and_run_changeformer(task_dir: str, extracted_date: str):
    """
    将 task_dir 下的 A/B/label/list 复制到固定 input 目录，并同步执行 ChangeFormer 推理，
    然后在 {vis_root}/{project_name}/ 目录中查找 eval_0.jpg（或最新的 .jpg）并返回给前端。
    """
    start_time = time.time()
    logger.info("[CF] ==== ChangeFormer 推理流程开始 ====")

    ssh = get_ssh_service()
    if not ssh.connect():
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="SSH 连接失败")

    input_dir = settings.CF_INPUT_DIR
    # 清空并准备 input 目录
    prep_start = time.time()
    prep_cmd = (
        f"mkdir -p '{input_dir}' && "
        f"rm -rf '{input_dir}/A' '{input_dir}/B' '{input_dir}/label' '{input_dir}/list' && "
        f"cp -r '{task_dir}/A' '{input_dir}/A' && "
        f"cp -r '{task_dir}/B' '{input_dir}/B' && "
        f"cp -r '{task_dir}/label' '{input_dir}/label' && "
        f"cp -r '{task_dir}/list' '{input_dir}/list'"
    )
    ok, stdout, stderr = ssh.execute_command(prep_cmd)
    if not ok:
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"准备 input 目录失败: {stderr}")
    prep_time = time.time() - prep_start
    logger.info(f"[CF] 准备 input 目录耗时: {prep_time:.2f}秒")

    vis_root = task_dir.rstrip('/') + '/'
    logger.info(f"ChangeFormer 任务目录: {task_dir} (日期: {extracted_date})")
    cmd = (
        f"CUDA_VISIBLE_DEVICES={settings.CF_CUDA_VISIBLE} "
        f"{settings.CF_PYTHON} {settings.CF_EVAL_SCRIPT} "
        f"--split test --net_G {settings.CF_NET_G} --embed_dim {settings.CF_EMBED_DIM} "
        f"--img_size {settings.CF_IMG_SIZE} --vis_root '{vis_root}' "
        f"--checkpoints_root '{settings.CF_CHECKPOINTS_ROOT}' --checkpoint_name {settings.CF_CHECKPOINT_NAME} "
        f"--gpu_ids {settings.CF_GPU_IDS} --project_name {settings.CF_PROJECT_NAME} --data_name {settings.CF_DATA_NAME}"
    )
    log_file = f"{vis_root}inference.log"

    # 同步执行推理，将stdout/stderr重定向到 inference.log 中
    infer_start = time.time()
    run_cmd = (
        f"cd '{settings.SSH_CHANGEFORMER_ROOT}' && "
        f"bash -lc \"{cmd}\" > '{log_file}' 2>&1"
    )
    logger.info(f"执行 ChangeFormer 推理命令: {cmd}")
    ok, stdout, stderr = ssh.execute_command(run_cmd)
    if not ok:
        logger.error(f"ChangeFormer 推理失败: {stderr}")
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"ChangeFormer 推理失败: {stderr}")
    infer_time = time.time() - infer_start
    logger.info(f"[CF] 推理脚本执行耗时: {infer_time:.2f}秒")

    # 根据 vis_root 与 project_name 推断结果目录
    project_dir = f"{vis_root}{settings.CF_PROJECT_NAME}".rstrip("/")
    logger.info(f"ChangeFormer 结果目录预期为: {project_dir}")

    # 首选 eval_0.jpg
    remote_eval = f"{project_dir}/eval_0.jpg"
    file_exists = ssh.file_exists(remote_eval)
    logger.info(f"检查结果文件是否存在: {remote_eval} -> {file_exists}")

    if not file_exists:
        # 兜底：在结果目录中按时间排序找最新的一张jpg
        logger.warning("未找到 eval_0.jpg，尝试在结果目录中搜索最新的 .jpg 文件")
        ls_cmd = f"ls -t '{project_dir}'/*.jpg 2>/dev/null | head -n 1"
        ok_ls, out_ls, _ = ssh.execute_command(ls_cmd)
        if ok_ls and out_ls.strip():
            remote_eval = out_ls.strip().splitlines()[0]
            logger.info(f"使用备选结果文件: {remote_eval}")
        else:
            logger.error(f"未在 {project_dir} 中找到任何 .jpg 结果文件")
            raise HTTPException(
                HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"未找到 ChangeFormer 结果图片 (目录: {project_dir})"
            )

    # 下载结果图片到本地临时目录并转为 base64
    dl_start = time.time()
    local_eval = os.path.join(tempfile.gettempdir(), f"cf_eval_{uuid.uuid4().hex}.jpg")
    logger.info(f"下载 ChangeFormer 结果图片: {remote_eval} -> {local_eval}")
    if not ssh.download_file(remote_eval, local_eval):
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="下载 ChangeFormer 结果图片失败")
    dl_time = time.time() - dl_start
    logger.info(f"[CF] 结果图片下载耗时: {dl_time:.2f}秒")

    result_b64 = None
    stats = {
        "changedPixels": 0,
        "changePercentage": "0.00",
        "imageSize": "0 × 0",
        "totalPixels": 0,
    }
    read_start = time.time()
    try:
        # 直接读取原始结果图，并尽量获取尺寸信息（不再做旋转）
        with open(local_eval, "rb") as f:
            data = f.read()
        result_b64 = base64.b64encode(data).decode("utf-8")

        try:
            from PIL import Image  # type: ignore

            img = Image.open(local_eval)
            width, height = img.size
            stats["imageSize"] = f"{width} × {height}"
            stats["totalPixels"] = width * height
        except Exception:
            # 没有 PIL 或解析失败时忽略尺寸信息
            pass
    finally:
        try:
            if os.path.exists(local_eval):
                os.remove(local_eval)
        except Exception:
            pass
    read_time = time.time() - read_start
    logger.info(f"[CF] 结果文件读取与编码耗时: {read_time:.2f}秒")

    total_time = time.time() - start_time
    sum_time = prep_time + infer_time + dl_time + read_time
    logger.info("[CF] ==== ChangeFormer 推理流程完成 ====")
    logger.info(f"[CF]  - 准备 input 目录: {prep_time:.2f}秒")
    logger.info(f"[CF]  - 推理脚本执行: {infer_time:.2f}秒")
    logger.info(f"[CF]  - 下载结果图片: {dl_time:.2f}秒")
    logger.info(f"[CF]  - 读取与编码结果: {read_time:.2f}秒")
    logger.info(f"[CF]  - 总耗时: {total_time:.2f}秒")
    logger.info(f"[CF]  - 步骤累计: {sum_time:.2f}秒 (与总耗时差异: {abs(total_time - sum_time):.2f}秒)")

    return {
        "started": ok,
        "cmd": cmd,
        "vis_root": vis_root,
        "input_dir": input_dir,
        "log_file": log_file,
        "project_dir": project_dir,
        "remote_result_path": remote_eval,
        "resultImage": result_b64,
        "stats": stats,
        "checkpoints_root": settings.CF_CHECKPOINTS_ROOT,
        "project_name": settings.CF_PROJECT_NAME,
        "data_name": settings.CF_DATA_NAME,
    }

@app.post("/api/detect-changes")
async def detect_changes(image1: UploadFile = File(...), image2: UploadFile = File(...), model: str = Form("building")):
    logger.info("=" * 50)
    logger.info("收到变化检测请求")
    logger.info(f"图片1文件名: {image1.filename}, 类型: {image1.content_type}")
    logger.info(f"图片2文件名: {image2.filename}, 类型: {image2.content_type}")
    
    # 基础校验
    if not image1.content_type or not image1.content_type.startswith("image/"):
        logger.error(f"图片1类型无效: {image1.content_type}")
        raise HTTPException(HTTP_400_BAD_REQUEST, detail="image1 不是图片类型")
    if not image2.content_type or not image2.content_type.startswith("image/"):
        logger.error(f"图片2类型无效: {image2.content_type}")
        raise HTTPException(HTTP_400_BAD_REQUEST, detail="image2 不是图片类型")

    # 从content_type推断文件扩展名
    def get_extension_from_content_type(content_type: str) -> str:
        mapping = {
            'image/jpeg': '.jpg',
            'image/jpg': '.jpg',
            'image/png': '.png',
            'image/gif': '.gif',
            'image/webp': '.webp',
            'image/bmp': '.bmp'
        }
        return mapping.get(content_type.lower(), '.jpg')
    
    def get_file_extension(filename: str, content_type: str) -> str:
        if filename:
            _, ext = os.path.splitext(filename)
            if ext:
                return ext
        return get_extension_from_content_type(content_type)
    
    ext1 = get_file_extension(image1.filename or '', image1.content_type or '')
    ext2 = get_file_extension(image2.filename or '', image2.content_type or '')
    
    def _sanitize_filename(name: str) -> str:
        name = os.path.basename(name or "")
        name = name.replace("\x00", "")
        name = re.sub(r"[^A-Za-z0-9._\-\u4e00-\u9fff]+", "_", name)
        name = re.sub(r"_+", "_", name).strip("._")
        return name or f"upload_{uuid.uuid4().hex}"

    def _unique_path(dir_path: str, filename: str) -> str:
        base, ext = os.path.splitext(filename)
        candidate = os.path.join(dir_path, filename)
        if not os.path.exists(candidate):
            return candidate
        return os.path.join(dir_path, f"{base}_{uuid.uuid4().hex[:8]}{ext}")

    orig1 = _sanitize_filename(image1.filename or f"image1{ext1}")
    orig2 = _sanitize_filename(image2.filename or f"image2{ext2}")

    if not os.path.splitext(orig1)[1]:
        orig1 = orig1 + ext1
    if not os.path.splitext(orig2)[1]:
        orig2 = orig2 + ext2

    fn1 = _unique_path(UPLOAD_DIR, orig1)
    fn2 = _unique_path(UPLOAD_DIR, orig2)

    try:
        logger.info("保存图片到本地临时目录:")
        logger.info(f"  图片1: {fn1} (扩展名: {ext1})")
        logger.info(f"  图片2: {fn2} (扩展名: {ext2})")
        
        with open(fn1, "wb") as f:
            image1_data = await image1.read()
            f.write(image1_data)
            logger.info(f"  图片1大小: {len(image1_data)} 字节")
        
        with open(fn2, "wb") as f:
            image2_data = await image2.read()
            f.write(image2_data)
            logger.info(f"  图片2大小: {len(image2_data)} 字节")

        # 根据模型类型分支处理（圈圩 -> ChangeFormer 仅上传；建筑 -> BAN 推理）
        mdl = (model or "").strip().lower()
        logger.info(f"选择的模型: {mdl}")
        if mdl in ("polder", "enclosure"):
            logger.info("使用圈圩(ChangeFormer)流程：上传图片并执行 ChangeFormer 推理")
            # 从文件名提取日期，优先两张都存在的情况；允许一张缺失但另一张存在
            raw_name1 = image1.filename or ""
            raw_name2 = image2.filename or ""
            date1 = _extract_date_from_filename(raw_name1)
            date2 = _extract_date_from_filename(raw_name2)

            extracted_date: Optional[str] = None
            if date1 or date2:
                extracted_date = date1 or date2
                if date1 and date2 and date1 != date2:
                    logger.warning(f"两张图片的日期不一致: {date1} vs {date2}，将使用第一个日期 '{date1}' 作为任务日期")
                    extracted_date = date1
            else:
                # 特殊情况：文件名只是简单的数字编号(1.png / 2.jpg 等)，视为“当前任务”，用当前日期
                def _is_simple_index(name: str) -> bool:
                    base = os.path.splitext(os.path.basename(name))[0]
                    return base.isdigit()

                if _is_simple_index(raw_name1) and _is_simple_index(raw_name2):
                    from datetime import datetime

                    extracted_date = datetime.utcnow().strftime("%Y-%m-%d")
                    logger.info(
                        f"两张图片名均为简单编号({raw_name1}, {raw_name2})，"
                        f"无法提取日期，使用当前日期作为任务日期: {extracted_date}"
                    )
                else:
                    raise HTTPException(
                        HTTP_400_BAD_REQUEST,
                        detail="无法从文件名中提取日期(支持: 20251217/2025-12-17/2025_12_17，"
                               "或文件名为简单数字编号如 1.png/2.png 时自动使用当前日期)",
                    )
            logger.info(f"圈圩目录日期: {extracted_date}")
            result = await handle_polder_upload(fn1, fn2, extracted_date)
            # 复制到固定 input 并执行推理，拿到 eval_0.jpg 并回传给前端
            infer_info = await _copy_to_input_and_run_changeformer(result.get("remote_dir"), extracted_date)
            # 将结果图片填充到统一字段，前端即可直接展示
            if infer_info.get("resultImage"):
                result["resultImage"] = infer_info["resultImage"]
                result["stats"] = infer_info.get("stats", result.get("stats", {}))
            # 其余调试信息保留在 inference 字段中
            result["inference"] = {k: v for k, v in infer_info.items() if k not in ("resultImage", "stats")}
        else:
            logger.info("使用建筑(BAN)模型：调用云端推理服务")
            result = await call_cloud_model(fn1, fn2)

        if result is None:
            logger.error("模型服务返回空结果")
            raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="处理结果为空")

        logger.info("处理完成，返回结果")
        logger.info("=" * 50)
        return JSONResponse(result)

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"服务内部错误: {e}")
    finally:
        for fp in (fn1, fn2):
            try:
                if os.path.exists(fp):
                    os.remove(fp)
            except Exception:
                pass

# ============== 新增：批量文件夹上传与推理 ==============

def _posix_join(*parts: str) -> str:
    return "/".join([p.strip("/") for p in parts if p is not None])


def _extract_parent_and_pair(path_like: str, marker: str) -> (str, str):
    """
    从带有相对路径的文件名中，提取到包含 marker(A/B) 的父目录与 pair 名称。
    例如: '011/011-1_2048x2048/A/img.png' + 'A' -> ('011/011-1_2048x2048/A', '011-1_2048x2048')
    """
    rel = path_like.replace("\\", "/")
    token = f"/{marker}/"
    if token in rel:
        parent = rel.split(token)[0] + f"/{marker}"
    else:
        # 如果没有上层目录，可能以 'A/xxx' 开头
        if rel.startswith(f"{marker}/"):
            parent = marker
        else:
            # 退化处理：直接使用 marker
            parent = marker
    # pair 为 parent 去掉末尾 '/A' 或 '/B' 后的最后一段
    pair_base = parent.rsplit("/", 1)[0] if "/" in parent else parent
    pair = pair_base.split("/")[-1]
    return parent, pair


@app.post("/api/upload-folders")
async def upload_folders(
    model: str = Form("building"),
    t1_files: List[UploadFile] = File(...),
    t2_files: List[UploadFile] = File(...),
):
    """
    处理本地文件夹上传：
    - building(四乱): 将T1/T2文件上传，调用BAN批量推理脚本
    - polder(圈圩): 上传文件、重命名为1.png/2.png等、准备label和list文件，仅做预处理验证
    """
    if not t1_files or not t2_files:
        raise HTTPException(HTTP_400_BAD_REQUEST, detail="缺少 T1/T2 文件")

    ssh = get_ssh_service()
    if not ssh.connect():
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="SSH 连接失败")

    mdl = (model or "").strip().lower()
    logger.info(f"批量检测模型类型: {mdl}")

    # 圈圩批量检测预处理流程
    if mdl in ("polder", "enclosure"):
        logger.info("使用圈圩(ChangeFormer)批量预处理流程")
        start_time = time.time()

        # 从文件夹路径中提取文件夹名（包含日期信息）
        # 例如：2025-0715/image1.jpg -> 2025-0715
        def extract_folder_name(file: UploadFile) -> str:
            """从文件的 webkitRelativePath 或 filename 中提取文件夹名"""
            # 优先使用 webkitRelativePath（如果浏览器支持）
            rel_path = getattr(file, 'webkitRelativePath', None) or file.filename or ""
            # 将路径标准化（处理 Windows 路径分隔符）
            rel_path = rel_path.replace("\\", "/")
            # 提取第一层目录名
            parts = rel_path.split("/")
            if len(parts) > 1:
                folder_name = parts[0]
                logger.debug(f"从路径提取文件夹名: {rel_path} -> {folder_name}")
                return folder_name
            # 如果没有路径信息，尝试从文件名提取日期
            date = _extract_date_from_filename(rel_path)
            if date:
                return date.replace("-", "")
            return "unknown"

        # 提取T1和T2的文件夹名
        t1_folder_name = extract_folder_name(t1_files[0])
        t2_folder_name = extract_folder_name(t2_files[0])
        
        logger.info(f"提取的文件夹名: T1={t1_folder_name}, T2={t2_folder_name}")

        # 从文件夹名提取日期（用于任务目录命名）
        date1 = _extract_date_from_filename(t1_folder_name)
        date2 = _extract_date_from_filename(t2_folder_name)

        extracted_date: Optional[str] = None
        if date1 or date2:
            extracted_date = date1 or date2
            if date1 and date2 and date1 != date2:
                logger.warning(f"两个文件夹的日期不一致: {date1} vs {date2}，使用第一个日期")
        else:
            # 如果无法提取日期，使用当前日期
            from datetime import datetime
            extracted_date = datetime.utcnow().strftime("%Y-%m-%d")
            logger.info(f"无法从文件夹名提取日期，使用当前日期: {extracted_date}")

        # 创建任务目录：{SSH_CHANGEFORMER_BATCH_DIR}/{日期}-{随机6位}/
        suffix = uuid.uuid4().hex[:6]
        folder_name = f"{extracted_date}-{suffix}"
        base_dir = f"{settings.SSH_CHANGEFORMER_BATCH_DIR}/{folder_name}"
        
        # 创建原始文件夹目录（保存原始文件夹结构和文件名）
        # 目录名与用户上传的文件夹名保持一致（不再添加 original_T1 / original_T2 前缀）
        # 例如：T1 原始文件夹名为 2025-0715，则远端目录为 {base_dir}/2025-0715
        original_t1_dir = f"{base_dir}/{t1_folder_name}"
        original_t2_dir = f"{base_dir}/{t2_folder_name}"
        
        # 创建处理目录
        dir_a = f"{base_dir}/A"
        dir_b = f"{base_dir}/B"
        label_dir = f"{base_dir}/label"
        list_dir = f"{base_dir}/list"

        logger.info(f"圈圩批量任务目录: {base_dir}")
        logger.info(f"原始文件夹目录: T1={original_t1_dir}, T2={original_t2_dir}")

        # 创建所有目录
        for d in [base_dir, original_t1_dir, original_t2_dir, dir_a, dir_b, label_dir, list_dir]:
            ok, _, err = ssh.execute_command(f"mkdir -p '{d}'")
            if not ok:
                raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"创建目录失败: {d} {err}")

        # 上传文件到原始文件夹目录（保持原始文件夹结构和文件名）
        async def _save_and_upload_polder_original(file: UploadFile, remote_dir: str, folder_name: str):
            """上传文件到原始文件夹目录，保持原始路径结构"""
            filename = file.filename or f"file_{uuid.uuid4().hex[:8]}"
            # filename 可能包含完整路径（如 2025-0715/image1.jpg）
            rel_path = filename.replace("\\", "/")
            
            # 提取相对路径（去掉第一层文件夹名）
            parts = rel_path.split("/")
            if len(parts) > 1:
                # 检查第一部分是否是文件夹名
                if parts[0] == folder_name or parts[0].startswith(folder_name.split("_")[-1] if "_" in folder_name else folder_name):
                    # 去掉第一层文件夹名，保留子路径
                    sub_path = "/".join(parts[1:])
                else:
                    # 如果第一部分不是文件夹名，保留完整路径
                    sub_path = rel_path
            else:
                # 如果没有路径，直接使用文件名
                sub_path = os.path.basename(filename)
            
            remote_path = f"{remote_dir}/{sub_path}"
            remote_parent = os.path.dirname(remote_path)
            
            # 确保父目录存在
            if remote_parent != remote_dir:
                ok, _, err = ssh.execute_command(f"mkdir -p '{remote_parent}'")
                if not ok:
                    raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"创建原始文件夹子目录失败: {remote_parent} {err}")
            
            local_tmp = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{os.path.basename(sub_path)}")
            with open(local_tmp, "wb") as f:
                f.write(await file.read())
            ok = ssh.upload_file(local_tmp, remote_path)
            try:
                os.remove(local_tmp)
            except Exception:
                pass
            if not ok:
                raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"上传原始文件失败: {filename}")
            return sub_path

        # 上传文件到处理目录（用于后续处理）
        async def _save_and_upload_polder(file: UploadFile, remote_dir: str):
            """上传文件到处理目录，只保留文件名"""
            filename = file.filename or f"file_{uuid.uuid4().hex[:8]}"
            basename = os.path.basename(filename)
            remote_path = f"{remote_dir}/{basename}"
            
            # 读取文件内容
            file_content = await file.read()
            
            # 验证文件是否是有效的图片（至少检查文件头）
            if len(file_content) < 4:
                raise HTTPException(HTTP_400_BAD_REQUEST, detail=f"文件太小，可能不是有效的图片: {filename}")
            
            # 检查常见的图片文件头
            image_signatures = [
                b'\xff\xd8\xff',  # JPEG
                b'\x89PNG\r\n\x1a\n',  # PNG
                b'GIF87a',  # GIF87a
                b'GIF89a',  # GIF89a
                b'BM',  # BMP
            ]
            is_image = any(file_content.startswith(sig) for sig in image_signatures)
            if not is_image:
                logger.warning(f"文件 {filename} 可能不是有效的图片格式（文件头不匹配）")
            
            local_tmp = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{basename}")
            with open(local_tmp, "wb") as f:
                f.write(file_content)
            
            # 验证本地文件是否可读
            try:
                from PIL import Image
                img = Image.open(local_tmp)
                img.verify()  # 验证图片完整性
                logger.debug(f"验证图片文件: {filename} -> {img.format}, {img.size}")
            except Exception as e:
                logger.error(f"图片验证失败: {filename}, 错误: {e}")
                try:
                    os.remove(local_tmp)
                except Exception:
                    pass
                raise HTTPException(HTTP_400_BAD_REQUEST, detail=f"文件不是有效的图片格式: {filename}, 错误: {e}")
            
            ok = ssh.upload_file(local_tmp, remote_path)
            try:
                os.remove(local_tmp)
            except Exception:
                pass
            if not ok:
                raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"上传失败: {filename}")
            
            # 返回文件名和扩展名信息
            return basename

        # 第一步：读取所有文件内容到内存（避免重复读取）
        logger.info("第一步：读取文件内容到内存...")
        read_start = time.time()
        
        # 读取T1文件内容
        t1_file_contents = []
        for f in t1_files:
            filename = f.filename or f"file_{uuid.uuid4().hex[:8]}"
            file_content = await f.read()
            t1_file_contents.append({
                "filename": filename,
                "content": file_content,
                "file": f  # 保留文件对象引用（虽然已经读取）
            })
            logger.debug(f"读取T1文件: {filename}, 大小: {len(file_content)} 字节")
        
        # 读取T2文件内容
        t2_file_contents = []
        for f in t2_files:
            filename = f.filename or f"file_{uuid.uuid4().hex[:8]}"
            file_content = await f.read()
            t2_file_contents.append({
                "filename": filename,
                "content": file_content,
                "file": f  # 保留文件对象引用（虽然已经读取）
            })
            logger.debug(f"读取T2文件: {filename}, 大小: {len(file_content)} 字节")
        
        read_time = time.time() - read_start
        logger.info(f"文件读取完成，耗时: {read_time:.2f}秒")
        logger.info(f"读取文件: T1={len(t1_file_contents)}个, T2={len(t2_file_contents)}个")

        # 第二步：保存原始文件夹（保留日期信息和原始文件名）
        logger.info("第二步：保存原始文件夹（保留日期信息和原始文件名）...")
        logger.info(f"原始文件夹名: T1={t1_folder_name}, T2={t2_folder_name}")
        original_start = time.time()
        original_t1_files = []
        original_t2_files = []
        
        async def _save_original_from_content(file_info: dict, remote_dir: str, folder_name: str):
            """从内存中的文件内容保存到原始文件夹"""
            filename = file_info["filename"]
            file_content = file_info["content"]
            rel_path = filename.replace("\\", "/")
            
            # 提取相对路径（去掉第一层文件夹名）
            parts = rel_path.split("/")
            if len(parts) > 1:
                if parts[0] == folder_name or parts[0].startswith(folder_name.split("_")[-1] if "_" in folder_name else folder_name):
                    sub_path = "/".join(parts[1:])
                else:
                    sub_path = rel_path
            else:
                sub_path = os.path.basename(filename)
            
            remote_path = f"{remote_dir}/{sub_path}"
            remote_parent = os.path.dirname(remote_path)
            
            if remote_parent != remote_dir:
                ok, _, err = ssh.execute_command(f"mkdir -p '{remote_parent}'")
                if not ok:
                    raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"创建原始文件夹子目录失败: {remote_parent} {err}")
            
            local_tmp = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{os.path.basename(sub_path)}")
            with open(local_tmp, "wb") as f:
                f.write(file_content)
            ok = ssh.upload_file(local_tmp, remote_path)
            try:
                os.remove(local_tmp)
            except Exception:
                pass
            if not ok:
                raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"上传原始文件失败: {filename}")
            return sub_path
        
        for file_info in t1_file_contents:
            rel_path = await _save_original_from_content(file_info, original_t1_dir, t1_folder_name)
            original_t1_files.append(rel_path)
            logger.debug(f"保存原始T1文件: {file_info['filename']} -> {rel_path}")
        
        for file_info in t2_file_contents:
            rel_path = await _save_original_from_content(file_info, original_t2_dir, t2_folder_name)
            original_t2_files.append(rel_path)
            logger.debug(f"保存原始T2文件: {file_info['filename']} -> {rel_path}")
        
        original_time = time.time() - original_start
        logger.info(f"原始文件夹保存完成，耗时: {original_time:.2f}秒")
        logger.info(f"原始文件: T1={len(original_t1_files)}个, T2={len(original_t2_files)}个")

        # 第三步：上传文件到A和B目录（用于后续处理）
        logger.info("第三步：上传文件到A和B目录（用于后续处理）...")
        uploaded_a_files = []
        uploaded_b_files = []
        
        async def _save_to_ab_from_content(file_info: dict, remote_dir: str):
            """从内存中的文件内容保存到A/B目录"""
            filename = file_info["filename"]
            file_content = file_info["content"]
            basename = os.path.basename(filename)
            remote_path = f"{remote_dir}/{basename}"
            
            # 验证文件是否是有效的图片（至少检查文件头）
            if len(file_content) < 4:
                raise HTTPException(HTTP_400_BAD_REQUEST, detail=f"文件太小，可能不是有效的图片: {filename}")
            
            # 检查常见的图片文件头
            image_signatures = [
                b'\xff\xd8\xff',  # JPEG
                b'\x89PNG\r\n\x1a\n',  # PNG
                b'GIF87a',  # GIF87a
                b'GIF89a',  # GIF89a
                b'BM',  # BMP
            ]
            is_image = any(file_content.startswith(sig) for sig in image_signatures)
            if not is_image:
                logger.warning(f"文件 {filename} 可能不是有效的图片格式（文件头不匹配）")
            
            local_tmp = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{basename}")
            with open(local_tmp, "wb") as f:
                f.write(file_content)
            
            # 验证本地文件是否可读
            try:
                from PIL import Image
                img = Image.open(local_tmp)
                img.verify()  # 验证图片完整性
                logger.debug(f"验证图片文件: {filename} -> {img.format}, {img.size}")
            except Exception as e:
                logger.error(f"图片验证失败: {filename}, 错误: {e}")
                try:
                    os.remove(local_tmp)
                except Exception:
                    pass
                raise HTTPException(HTTP_400_BAD_REQUEST, detail=f"文件不是有效的图片格式: {filename}, 错误: {e}")
            
            ok = ssh.upload_file(local_tmp, remote_path)
            try:
                os.remove(local_tmp)
            except Exception:
                pass
            if not ok:
                raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"上传失败: {filename}")
            return basename
        
        for file_info in t1_file_contents:
            basename = await _save_to_ab_from_content(file_info, dir_a)
            uploaded_a_files.append(basename)
        
        for file_info in t2_file_contents:
            basename = await _save_to_ab_from_content(file_info, dir_b)
            uploaded_b_files.append(basename)

        logger.info(f"上传完成: A目录 {len(uploaded_a_files)} 个文件, B目录 {len(uploaded_b_files)} 个文件")

        # 检查A和B目录文件数量是否一致
        if len(uploaded_a_files) != len(uploaded_b_files):
            raise HTTPException(
                HTTP_400_BAD_REQUEST,
                detail=f"A目录和B目录文件数量不一致: A={len(uploaded_a_files)}, B={len(uploaded_b_files)}"
            )

        # 重命名A和B目录中的图片为1.png, 2.png, 3.png等
        # 注意：如果原文件不是PNG格式，需要先转换格式
        logger.info("开始重命名图片文件...")
        rename_start = time.time()
        
        # 重命名并转换格式的函数
        async def rename_and_convert_image(old_path: str, new_path: str, orig_name: str, new_name: str):
            """重命名图片文件，如果不是PNG格式则转换"""
            # 先检查文件是否存在
            check_cmd = f"test -f '{old_path}' && echo 'exists'"
            ok, stdout, _ = ssh.execute_command(check_cmd)
            if not ok or 'exists' not in stdout:
                raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"文件不存在: {old_path}")
            
            # 获取文件扩展名
            _, ext = os.path.splitext(orig_name)
            ext = ext.lower()
            
            # 如果已经是PNG格式，直接重命名
            if ext == '.png':
                ok, _, err = ssh.execute_command(f"mv '{old_path}' '{new_path}'")
                if not ok:
                    raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"重命名文件失败: {orig_name} -> {new_name}, {err}")
            else:
                # 如果不是PNG格式，需要转换（使用ImageMagick或PIL）
                # 先尝试使用ImageMagick的convert命令
                convert_cmd = f"convert '{old_path}' '{new_path}' 2>&1"
                ok, stdout, stderr = ssh.execute_command(convert_cmd)
                if not ok:
                    # 如果ImageMagick不可用，尝试使用Python PIL转换
                    logger.warning(f"ImageMagick转换失败，尝试使用Python PIL: {stderr}")
                    # 下载文件到本地临时目录，转换后再上传
                    local_tmp_old = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{orig_name}")
                    local_tmp_new = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{new_name}")
                    
                    # 下载原文件
                    if not ssh.download_file(old_path, local_tmp_old):
                        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"下载文件失败: {old_path}")
                    
                    try:
                        # 使用PIL转换
                        from PIL import Image
                        img = Image.open(local_tmp_old)
                        # 转换为RGB模式（如果需要）
                        if img.mode != 'RGB':
                            img = img.convert('RGB')
                        img.save(local_tmp_new, 'PNG')
                        
                        # 上传转换后的文件
                        if not ssh.upload_file(local_tmp_new, new_path):
                            raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"上传转换后的文件失败: {new_path}")
                        
                        # 删除原文件
                        ssh.execute_command(f"rm -f '{old_path}'")
                    finally:
                        # 清理本地临时文件
                        for tmp_file in [local_tmp_old, local_tmp_new]:
                            try:
                                if os.path.exists(tmp_file):
                                    os.remove(tmp_file)
                            except Exception:
                                pass
                else:
                    # ImageMagick转换成功，删除原文件
                    ssh.execute_command(f"rm -f '{old_path}'")
        
        for idx, orig_name in enumerate(uploaded_a_files, start=1):
            new_name = f"{idx}.png"
            old_path = f"{dir_a}/{orig_name}"
            new_path = f"{dir_a}/{new_name}"
            await rename_and_convert_image(old_path, new_path, orig_name, new_name)
            logger.debug(f"重命名A目录文件: {orig_name} -> {new_name}")

        for idx, orig_name in enumerate(uploaded_b_files, start=1):
            new_name = f"{idx}.png"
            old_path = f"{dir_b}/{orig_name}"
            new_path = f"{dir_b}/{new_name}"
            await rename_and_convert_image(old_path, new_path, orig_name, new_name)
            logger.debug(f"重命名B目录文件: {orig_name} -> {new_name}")
        
        rename_time = time.time() - rename_start
        logger.info(f"重命名完成，耗时: {rename_time:.2f}秒")
        
        # 验证重命名后的文件是否有效
        logger.info("验证重命名后的图片文件...")
        verify_start = time.time()
        for idx in range(1, len(uploaded_a_files) + 1):
            img_path_a = f"{dir_a}/{idx}.png"
            img_path_b = f"{dir_b}/{idx}.png"
            
            # 使用Python PIL验证（更可靠）
            # 将Python代码写入临时脚本文件，避免命令行引号问题
            for img_path, label in [(img_path_a, "A"), (img_path_b, "B")]:
                # 创建临时验证脚本（使用系统临时目录，避免触发uvicorn文件监控）
                verify_script = f"/tmp/verify_img_{uuid.uuid4().hex[:8]}.py"
                script_content = f"""from PIL import Image
import sys
try:
    img = Image.open('{img_path}')
    img.verify()
    img2 = Image.open('{img_path}')
    print('OK', img2.format, img2.size, img2.mode)
except Exception as e:
    print('ERROR', str(e))
    sys.exit(1)
"""
                # 使用系统临时目录创建本地脚本文件（不会触发uvicorn文件监控）
                local_script_fd = None
                local_script = None
                try:
                    # 使用tempfile创建临时文件，自动清理
                    local_script_fd, local_script = tempfile.mkstemp(suffix='.py', prefix='verify_', text=True)
                    with os.fdopen(local_script_fd, 'w', encoding='utf-8') as f:
                        f.write(script_content)
                    local_script_fd = None  # 文件已关闭，标记为None
                    
                    # 上传脚本到远程
                    if not ssh.upload_file(local_script, verify_script):
                        logger.warning(f"上传验证脚本失败，跳过验证: {img_path}")
                        continue
                    
                    # 执行验证脚本
                    verify_cmd = f"{settings.CF_PYTHON} '{verify_script}'"
                    ok, stdout, stderr = ssh.execute_command(verify_cmd)
                    
                    # 清理远程脚本
                    ssh.execute_command(f"rm -f '{verify_script}'")
                    
                    if not ok:
                        logger.error(f"图片验证失败 ({label}): {img_path}")
                        logger.error(f"  错误输出: {stderr}")
                        logger.error(f"  标准输出: {stdout}")
                        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"图片文件验证失败: {img_path} ({label}), 错误: {stderr or stdout}")
                    else:
                        logger.info(f"图片验证成功 ({label}): {img_path}, {stdout.strip()}")
                finally:
                    # 清理本地脚本（确保即使出现异常也能清理）
                    if local_script_fd is not None:
                        try:
                            os.close(local_script_fd)
                        except Exception:
                            pass
                    if local_script and os.path.exists(local_script):
                        try:
                            os.remove(local_script)
                        except Exception:
                            pass
        
        verify_time = time.time() - verify_start
        logger.info(f"图片验证完成，耗时: {verify_time:.2f}秒")

        # 复制label文件：与A文件夹中图片数量相同，文件名为1.png, 2.png, 3.png等
        logger.info("开始复制label文件...")
        label_start = time.time()
        label_source = f"{settings.SSH_CHANGEFORMER_REAL_TEST_DIR}/1.png"
        for idx in range(1, len(uploaded_a_files) + 1):
            label_file = f"{label_dir}/{idx}.png"
            ok, _, err = ssh.execute_command(f"cp '{label_source}' '{label_file}'")
            if not ok:
                raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"复制label文件失败: {idx}.png, {err}")
        label_time = time.time() - label_start
        logger.info(f"复制label文件完成，耗时: {label_time:.2f}秒")

        # 生成list/test.txt，将A文件夹中所有图片名存入，一行一个名
        logger.info("生成list/test.txt...")
        list_start = time.time()
        list_file = f"{list_dir}/test.txt"
        # 使用bash循环生成文件内容，每行一个图片名（1.png, 2.png, ...）
        list_cmd = f"bash -c \"for i in {{1..{len(uploaded_a_files)}}}; do echo \\$i.png; done > '{list_file}'\""
        ok, _, err = ssh.execute_command(list_cmd)
        if not ok:
            raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"生成list文件失败: {err}")
        list_time = time.time() - list_start
        logger.info(f"生成list/test.txt完成，耗时: {list_time:.2f}秒")

        # 验证预处理是否成功
        logger.info("开始验证预处理结果...")
        verify_start = time.time()
        
        # 检查A目录文件
        ok_a, out_a, _ = ssh.execute_command(f"ls -1 '{dir_a}' | wc -l")
        count_a = int(out_a.strip()) if ok_a and out_a.strip().isdigit() else 0
        
        # 检查B目录文件
        ok_b, out_b, _ = ssh.execute_command(f"ls -1 '{dir_b}' | wc -l")
        count_b = int(out_b.strip()) if ok_b and out_b.strip().isdigit() else 0
        
        # 检查label目录文件
        ok_label, out_label, _ = ssh.execute_command(f"ls -1 '{label_dir}' | wc -l")
        count_label = int(out_label.strip()) if ok_label and out_label.strip().isdigit() else 0
        
        # 检查list文件
        ok_list, out_list, _ = ssh.execute_command(f"wc -l < '{list_file}'")
        count_list = int(out_list.strip()) if ok_list and out_list.strip().isdigit() else 0
        
        # 获取示例文件列表
        ok_sample_a, out_sample_a, _ = ssh.execute_command(f"ls -1 '{dir_a}' | head -n 5")
        samples_a = [p.strip() for p in out_sample_a.strip().split('\n') if p.strip()] if ok_sample_a else []
        
        ok_sample_b, out_sample_b, _ = ssh.execute_command(f"ls -1 '{dir_b}' | head -n 5")
        samples_b = [p.strip() for p in out_sample_b.strip().split('\n') if p.strip()] if ok_sample_b else []
        
        verify_time = time.time() - verify_start
        
        # 验证结果
        if count_a != len(uploaded_a_files) or count_b != len(uploaded_b_files):
            raise HTTPException(
                HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"文件数量验证失败: A目录期望{len(uploaded_a_files)}个，实际{count_a}个；B目录期望{len(uploaded_b_files)}个，实际{count_b}个"
            )
        
        if count_label != len(uploaded_a_files):
            raise HTTPException(
                HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"label文件数量验证失败: 期望{len(uploaded_a_files)}个，实际{count_label}个"
            )
        
        if count_list != len(uploaded_a_files):
            raise HTTPException(
                HTTP_500_INTERNAL_SERVER_ERROR,
                detail=f"list文件行数验证失败: 期望{len(uploaded_a_files)}行，实际{count_list}行"
            )

        total_time = time.time() - start_time
        logger.info("[CF] 圈圩批量预处理流程完成")
        logger.info(f"[CF]  - 保存原始文件夹耗时: {original_time:.2f}秒")
        logger.info(f"[CF]  - 上传文件到A/B目录耗时: {time.time() - start_time - original_time - rename_time - label_time - list_time - verify_time:.2f}秒")
        logger.info(f"[CF]  - 重命名文件耗时: {rename_time:.2f}秒")
        logger.info(f"[CF]  - 复制label文件耗时: {label_time:.2f}秒")
        logger.info(f"[CF]  - 生成list文件耗时: {list_time:.2f}秒")
        logger.info(f"[CF]  - 验证耗时: {verify_time:.2f}秒")
        logger.info(f"[CF]  - 总耗时: {total_time:.2f}秒")

        # 预处理完成后，执行批量推理
        logger.info("[CF] 预处理验证成功，开始执行批量推理...")
        infer_result = await _copy_to_input_and_run_changeformer_batch(base_dir, extracted_date)

        return {
            "status": "success",
            "message": "圈圩(ChangeFormer)批量检测完成",
            "model": "polder",
            "remote_dir": base_dir,
            "result_dir": base_dir,  # 添加 result_dir，对于圈圩检测，使用 base_dir（任务目录）
            "folder_a": dir_a,
            "folder_b": dir_b,
            "label_dir": label_dir,
            "list_file": list_file,
            "extracted_date": extracted_date,
            "t1_folder_name": t1_folder_name,  # 添加原始文件夹名
            "t2_folder_name": t2_folder_name,  # 添加原始文件夹名
            "original_t1_dir": original_t1_dir,  # 添加原始文件夹目录
            "original_t2_dir": original_t2_dir,  # 添加原始文件夹目录
            "file_count": len(uploaded_a_files),
            "remote_a_count": count_a,
            "remote_b_count": count_b,
            "remote_label_count": count_label,
            "list_file_lines": count_list,
            "remote_a_samples": samples_a,
            "remote_b_samples": samples_b,
            "preprocessing_time": total_time,
            "original_save_time": original_time,  # 添加原始文件夹保存耗时
            "results_url": infer_result.get("results_url"),
            "result_count": infer_result.get("result_count", 0),
            "remote_result_files": infer_result.get("remote_result_files", []),
            "inference": {
                "cmd": infer_result.get("cmd"),
                "vis_root": infer_result.get("vis_root"),
                "project_dir": infer_result.get("project_dir"),  # 结果目录（包含 eval_*.jpg）
                "task_dir": infer_result.get("task_dir"),  # 任务目录（用于 batch_dir）
                "log_file": infer_result.get("log_file"),
            },
        }

    # 原有的building(四乱)批量检测流程
    else:
        logger.info("使用建筑(BAN)批量检测流程")
    # 生成批次运行ID（例：20251216-071633-abc123）
    from datetime import datetime
    ts = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    run_id = f"{ts}-{uuid.uuid4().hex[:6]}"

    # 本次批量任务目录结构：/tmp/batch/<run_id>/{input,output}
    remote_run_root = "/" + _posix_join(settings.SSH_BATCH_ROOT, run_id)
    remote_job_input_base = "/" + _posix_join(remote_run_root, settings.SSH_BATCH_INPUT_DIRNAME)
    output_dir = "/" + _posix_join(remote_run_root, settings.SSH_BATCH_OUTPUT_DIRNAME)

    # A/B 子目录
    remote_folder_a = "/" + _posix_join(remote_job_input_base, "A")
    remote_folder_b = "/" + _posix_join(remote_job_input_base, "B")

    logger.info(f"批次运行目录:")
    logger.info(f"  run_id: {run_id}")
    logger.info(f"  run_root: {remote_run_root}")
    logger.info(f"  input_base: {remote_job_input_base}")
    logger.info(f"  output_dir: {output_dir}")
    logger.info(f"  folder_a: {remote_folder_a}")
    logger.info(f"  folder_b: {remote_folder_b}")

    # 创建远程目录（run_root、input、A、B、output）
    for d in [remote_run_root, remote_job_input_base, remote_folder_a, remote_folder_b, output_dir]:
        ssh.execute_command(f"mkdir -p '{d}'")

    # 上传文件工具
    async def _save_and_upload(file: UploadFile, remote_root: str, marker: str):
        # 目标相对路径（去掉 A/ 或 B/ 前缀）
        rel = (file.filename or os.path.basename(file.filename or ""))
        rel = rel.replace("\\", "/")
        token = f"/{marker}/"
        if token in rel:
            suffix = rel.split(token, 1)[1]
        elif rel.startswith(f"{marker}/"):
            suffix = rel[len(marker)+1:]
        else:
            suffix = os.path.basename(rel)
        remote_path = "/" + _posix_join(remote_root, suffix)
        remote_dir = "/" + _posix_join(*remote_path.split("/")[:-1])
        ssh.execute_command(f"mkdir -p '{remote_dir}'")

        # 保存到本地临时再通过SCP上传（UploadFile.file 是 SpooledTemporaryFile，不可直接 scp）
        local_tmp = os.path.join(UPLOAD_DIR, f"{uuid.uuid4().hex}_{os.path.basename(suffix)}")
        with open(local_tmp, "wb") as f:
            f.write(await file.read())
        ok = ssh.upload_file(local_tmp, remote_path)
        try:
            os.remove(local_tmp)
        except Exception:
            pass
        if not ok:
            raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"上传失败: {file.filename}")

    # 顺序上传（稳定为主，必要时可并发）
    for f in t1_files:
        await _save_and_upload(f, remote_folder_a, "A")
    for f in t2_files:
        await _save_and_upload(f, remote_folder_b, "B")

    # 远程校验：统计上传后的文件数量与示例文件
    def _count_and_sample(remote_dir: str):
        ok_c, out_c, _ = ssh.execute_command(f"find '{remote_dir}' -type f | wc -l")
        ok_s, out_s, _ = ssh.execute_command(f"find '{remote_dir}' -type f | head -n 5")
        cnt = int(out_c.strip()) if ok_c and out_c.strip().isdigit() else None
        samples = [p.strip() for p in out_s.strip().split('\n') if p.strip()] if ok_s else []
        return cnt, samples

    remote_t1_count, sample_a = _count_and_sample(remote_folder_a)
    remote_t2_count, sample_b = _count_and_sample(remote_folder_b)

    # 执行批量推理命令
    # - building: 使用 folders_inference_vis1.py
    # - road_bridge: 与 building 参数一致，仅脚本替换为 folders_inference_vis2.py
    inference_script = settings.SSH_FOLDER_INFERENCE_SCRIPT
    if mdl in ("road_bridge", "road-bridge", "roadbridge"):
        inference_script = settings.SSH_ROAD_BRIDGE_FOLDER_INFERENCE_SCRIPT

    cuda_visible = (settings.SSH_CUDA_VISIBLE or "").strip() or None
    cuda_prefix = f"CUDA_VISIBLE_DEVICES={cuda_visible} " if cuda_visible else ""

    inference_cmd = (
        f"{cuda_prefix}{settings.SSH_PYTHON_PATH} {inference_script} "
        f"--folder_a '{remote_folder_a}' --folder_b '{remote_folder_b}' "
        f"--output_dir '{output_dir}' --bbox_pad {settings.SSH_BBOX_PAD}"
    )
    logger.info(f"执行批量推理命令: {inference_cmd}")
    ok, stdout, stderr = ssh.execute_command(inference_cmd)
    if not ok:
        logger.error(stderr)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"远程推理失败: {stderr}")

    # 压缩结果目录（以 run_id 命名 zip，位置在 run_root 下）
    zip_name = f"{run_id}.zip"
    remote_zip = "/" + _posix_join(remote_run_root, zip_name)
    # 将 output 目录整体压缩为 run_id.zip
    zip_cmd = f"cd '{remote_run_root}' && zip -r -q '{zip_name}' '{settings.SSH_BATCH_OUTPUT_DIRNAME}'"
    logger.info(f"压缩结果命令: {zip_cmd}")
    ok, stdout, stderr = ssh.execute_command(zip_cmd)
    if not ok:
        logger.error(stderr)
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=f"远程压缩失败: {stderr}")

    # 下载zip到本地可访问目录
    local_zip = os.path.join(PUBLIC_RESULTS_DIR, zip_name)
    if os.path.exists(local_zip):
        # 避免被占用，追加随机后缀
        base, ext = os.path.splitext(zip_name)
        zip_name = f"{base}_{uuid.uuid4().hex[:6]}{ext}"
        local_zip = os.path.join(PUBLIC_RESULTS_DIR, zip_name)
    ok = ssh.download_file(remote_zip, local_zip)
    if not ok:
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="下载结果包失败")

    results_url = f"/static/results/{zip_name}"

    return {
        "results_url": results_url,
        "result_dir": output_dir,
        "folder_a": remote_folder_a,
        "folder_b": remote_folder_b,
        "run_id": run_id,
        "run_root": remote_run_root,
        "uploaded_t1_count": len(t1_files),
        "uploaded_t2_count": len(t2_files),
        "remote_t1_count": remote_t1_count,
        "remote_t2_count": remote_t2_count,
        "remote_t1_samples": sample_a,
        "remote_t2_samples": sample_b,
        "model": model,
        }


@app.post("/api/batch-detect-oss-preview")
async def batch_detect_oss_preview(payload: dict = Body(...)):
    """
    云端(OSS)批量检测命令预览：
    - 暂时不真正执行 SSH/推理，只根据前端传来的云端文件夹前缀构造“计划执行的远程命令”
    - 方便在前端弹出 alert 查看命令是否符合预期

    预期参数（JSON Body）:
    - model: 模型类型（例如 "building" / "polder"）
    - t1_folder: OSS 上前时相(T1)文件夹前缀，例如 fh_sync/.../ChangJ/2025-07-14/A/
    - t2_folder: OSS 上后时相(T2)文件夹前缀，例如 fh_sync/.../ChangJ/2025-08-24/B/
    """
    model = (payload.get("model") or "").strip().lower()
    oss_folder_a = (payload.get("t1_folder") or "").strip()
    oss_folder_b = (payload.get("t2_folder") or "").strip()

    if not model or not oss_folder_a or not oss_folder_b:
        raise HTTPException(
            HTTP_400_BAD_REQUEST,
            detail="缺少必要参数: model, t1_folder, t2_folder",
        )
    if oss_folder_a == oss_folder_b:
        raise HTTPException(
            HTTP_400_BAD_REQUEST,
            detail="T1 与 T2 的云端文件夹不能相同",
        )

    # 仅用于预览：生成一次性运行ID，用于组织结果输出目录
    from datetime import datetime

    ts = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    run_id = f"{ts}-{uuid.uuid4().hex[:6]}"

    # scene_dir 用于组织结果输出目录：按所选“航线”(t1/t2 路径中 root_prefix 后的第一段)分目录
    def _extract_route_from_oss_path(oss_path: str, root_prefix: str) -> Optional[str]:
        p = (oss_path or "").strip()
        rp = (root_prefix or "").strip()
        if not p or not rp:
            return None
        # 归一化为以 / 结尾，便于前缀匹配
        rp2 = rp if rp.endswith("/") else rp + "/"
        if not p.startswith(rp2):
            return None
        rest = p[len(rp2):]
        parts = [x for x in rest.split("/") if x]
        return parts[0] if parts else None

    scene_dir = _extract_route_from_oss_path(oss_folder_a, ALIYUN_ROOT_PREFIX) \
        or _extract_route_from_oss_path(oss_folder_b, ALIYUN_ROOT_PREFIX) \
        or "misc"

    # task_runner 的 local_save_path 前缀：{SSH_OSS_RESULT_ROOT}/{scene_dir}/{run_id}
    local_save_path = "/" + _posix_join(settings.SSH_OSS_RESULT_ROOT, scene_dir, run_id)

    # 计划中的 task_runner 脚本：
    # python task_runner.py --oss_path_a ... --oss_path_b ... --local_save_path ... --bbox_pad ...
    cmd = (
        f"{settings.SSH_PYTHON_PATH} {settings.SSH_OSS_BATCH_SCRIPT} "
        f"--oss_path_a '{oss_folder_a}' --oss_path_b '{oss_folder_b}' "
        f"--local_save_path '{local_save_path}' --bbox_pad {settings.SSH_BBOX_PAD}"
    )

    return {
        "model": model,
        "run_id": run_id,
        "local_save_path": local_save_path,
        "oss_folder_a": oss_folder_a,
        "oss_folder_b": oss_folder_b,
        "ssh_command": cmd,
    }


@app.post("/api/batch-detect-oss")
async def batch_detect_oss(payload: dict = Body(...)):
    """
    云端(OSS)批量检测实际执行接口：
    - 根据前端传来的 OSS 云端文件夹前缀触发远程脚本，完成批量检测
    - 将远程结果目录打包为 zip 并下载到本地 /static/results 下，返回可下载链接

    预期参数（JSON Body）:
    - model: 模型类型（例如 "building" / "polder"）
    - t1_folder: OSS 上前时相(T1)文件夹前缀，例如 fh_sync/.../ChangJ/2025-07-14/A/
    - t2_folder: OSS 上后时相(T2)文件夹前缀，例如 fh_sync/.../ChangJ/2025-08-24/B/
    """
    model = (payload.get("model") or "").strip().lower()
    oss_folder_a = (payload.get("t1_folder") or "").strip()
    oss_folder_b = (payload.get("t2_folder") or "").strip()

    if not model or not oss_folder_a or not oss_folder_b:
        raise HTTPException(
            HTTP_400_BAD_REQUEST,
            detail="缺少必要参数: model, t1_folder, t2_folder",
        )
    if oss_folder_a == oss_folder_b:
        raise HTTPException(
            HTTP_400_BAD_REQUEST,
            detail="T1 与 T2 的云端文件夹不能相同",
        )

    # 仅用于本次运行的 ID
    from datetime import datetime

    ts = datetime.utcnow().strftime("%Y%m%d-%H%M%S")
    run_id = f"{ts}-{uuid.uuid4().hex[:6]}"

    # scene_dir 用于组织结果输出目录：按所选“航线”(t1/t2 路径中 root_prefix 后的第一段)分目录
    def _extract_route_from_oss_path(oss_path: str, root_prefix: str) -> Optional[str]:
        p = (oss_path or "").strip()
        rp = (root_prefix or "").strip()
        if not p or not rp:
            return None
        rp2 = rp if rp.endswith("/") else rp + "/"
        if not p.startswith(rp2):
            return None
        rest = p[len(rp2):]
        parts = [x for x in rest.split("/") if x]
        return parts[0] if parts else None

    scene_dir = _extract_route_from_oss_path(oss_folder_a, ALIYUN_ROOT_PREFIX) \
        or _extract_route_from_oss_path(oss_folder_b, ALIYUN_ROOT_PREFIX) \
        or "misc"

    # task_runner 的 local_save_path 前缀：/data/.../result_oss/{scene_dir}/{run_id}
    local_save_path = "/" + _posix_join(settings.SSH_OSS_RESULT_ROOT, scene_dir, run_id)

    ssh = get_ssh_service()
    if not ssh.connect():
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="SSH 连接失败")

    # 包装命令以在正确的 conda 环境中执行
    def wrap_in_conda_env(cmd: str, env_name: str = "BAN", cuda_visible: Optional[str] = None) -> str:
        """
        包装命令以在指定的 conda 环境中执行。
        可选设置 CUDA_VISIBLE_DEVICES。
        """
        cuda_prefix = f"CUDA_VISIBLE_DEVICES={cuda_visible} " if cuda_visible else ""
        return f"source /data/anaconda3/etc/profile.d/conda.sh && conda activate {env_name} && {cuda_prefix}{cmd}"

    # 执行远程批量推理脚本
    base_cmd = (
        f"{settings.SSH_PYTHON_PATH} {settings.SSH_OSS_BATCH_SCRIPT} "
        f"--oss_path_a '{oss_folder_a}' --oss_path_b '{oss_folder_b}' "
        f"--local_save_path '{local_save_path}' --bbox_pad {settings.SSH_BBOX_PAD}"
    )

    # 云端 OSS 批量任务（BAN）默认使用 settings.SSH_CUDA_VISIBLE，可被前端 payload.gpu 覆盖
    gpu_override = (payload.get("gpu") or payload.get("cuda") or payload.get("cuda_visible") or "").strip()
    cuda_visible = gpu_override or (settings.SSH_CUDA_VISIBLE or "").strip() or None

    # 包装命令以在 BAN 环境中执行
    inference_cmd = wrap_in_conda_env(base_cmd, "BAN", cuda_visible=cuda_visible)

    logger.info(
        "[OSS] 执行云端批量推理命令 (已激活 BAN 环境, CUDA_VISIBLE_DEVICES=%s): %s",
        cuda_visible,
        base_cmd,
    )
    ok, stdout, stderr = ssh.execute_command(inference_cmd)
    if not ok:
        logger.error("[OSS] 远程推理失败: %s", stderr)
        raise HTTPException(
            HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"远程推理失败: {stderr}",
        )

    # 将结果目录压缩为 zip
    parent_dir = os.path.dirname(local_save_path.rstrip("/")) or "/"
    zip_name = f"{run_id}.zip"
    remote_zip = f"{parent_dir}/{zip_name}"
    zip_cmd = (
        f"cd '{parent_dir}' && "
        f"zip -r -q '{zip_name}' '{os.path.basename(local_save_path.rstrip('/'))}'"
    )
    logger.info(f"[OSS] 压缩结果命令: {zip_cmd}")
    ok, stdout, stderr = ssh.execute_command(zip_cmd)
    if not ok:
        logger.error("[OSS] 压缩结果失败: %s", stderr)
        raise HTTPException(
            HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"远程压缩失败: {stderr}",
        )

    # 下载 zip 到本地可访问目录
    local_zip = os.path.join(PUBLIC_RESULTS_DIR, zip_name)
    if os.path.exists(local_zip):
        base, ext = os.path.splitext(zip_name)
        zip_name = f"{base}_{uuid.uuid4().hex[:6]}{ext}"
        local_zip = os.path.join(PUBLIC_RESULTS_DIR, zip_name)

    logger.info(f"[OSS] 下载结果zip: {remote_zip} -> {local_zip}")
    if not ssh.download_file(remote_zip, local_zip):
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="下载结果包失败")

    results_url = f"/static/results/{zip_name}"

    return {
        "results_url": results_url,
        # 这里的 result_dir 为远程结果根目录，后续如需生成报告可以扩展使用
        "result_dir": local_save_path,
        "folder_a": oss_folder_a,
        "folder_b": oss_folder_b,
        "run_id": run_id,
        "model": model,
        "ssh_command": inference_cmd,
    }


@app.post("/api/batch-report")
async def batch_report(payload: dict = Body(...)):
    """
    生成报告：
    需要参数：
    - result_dir（推理结果目录）
    - folder_b（B时相文件夹，可以是本地路径或OSS路径，圈圩检测时不需要）
    - model（模型类型：building 或 polder）
    - project_dir（圈圩检测的结果目录，包含 eval_*.jpg）
    - task_dir（圈圩检测的任务目录，用于 batch_dir 参数）
    
    根据模型类型选择不同的报告脚本：
    - building（四乱）: 使用 generate_report.py
    - polder（圈圩）: 使用 report.py
    """
    model = (payload.get("model") or "building").strip().lower()
    result_dir = payload.get("result_dir") or payload.get("results_dir") or payload.get("output_dir")
    folder_b = payload.get("folder_b")
    project_dir = payload.get("project_dir")  # 圈圩检测的结果目录
    task_dir = payload.get("task_dir")  # 圈圩检测的任务目录
    
    logger.info(f"[报告生成] ===== 开始生成报告 =====")
    logger.info(f"[报告生成] 模型类型: {model}")
    logger.info(f"[报告生成] 参数: result_dir={result_dir}, folder_b={folder_b}, project_dir={project_dir}, task_dir={task_dir}")
    
    if not result_dir:
        raise HTTPException(HTTP_400_BAD_REQUEST, detail="缺少参数 result_dir")
    
    ssh = get_ssh_service()
    if not ssh.connect():
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="SSH 连接失败")

    # 根据模型类型选择不同的报告脚本
    if model in ("polder", "enclosure"):
        # 圈圩检测：使用 report.py
        logger.info("[报告生成] 使用圈圩检测报告脚本 (report.py)")
        
        if not project_dir:
            # 尝试从 result_dir 推断 project_dir
            logger.warning("[报告生成] 未提供 project_dir，尝试从 result_dir 推断")
            check_cmd = f"test -f '{result_dir}/eval_0.jpg' && echo 'is_project_dir'"
            ok, stdout, _ = ssh.execute_command(check_cmd)
            if ok and 'is_project_dir' in stdout:
                project_dir = result_dir
                logger.info(f"[报告生成] result_dir 就是 project_dir: {project_dir}")
            else:
                raise HTTPException(HTTP_400_BAD_REQUEST, detail="圈圩检测需要 project_dir 参数（包含 eval_*.jpg 的目录）")
        
        if not task_dir:
            # 尝试从 project_dir 推断 task_dir（上一级目录）
            task_dir = os.path.dirname(project_dir.rstrip("/"))
            logger.info(f"[报告生成] 从 project_dir 推断 task_dir: {task_dir}")
        
        # 验证目录存在
        logger.info(f"[报告生成] 验证目录存在性...")
        check_project = f"test -d '{project_dir}' && echo 'exists'"
        ok, stdout, _ = ssh.execute_command(check_project)
        if not ok or 'exists' not in stdout:
            raise HTTPException(HTTP_400_BAD_REQUEST, detail=f"project_dir 不存在: {project_dir}")
        logger.info(f"[报告生成] ✓ project_dir 存在: {project_dir}")
        
        check_task = f"test -d '{task_dir}' && echo 'exists'"
        ok, stdout, _ = ssh.execute_command(check_task)
        if not ok or 'exists' not in stdout:
            raise HTTPException(HTTP_400_BAD_REQUEST, detail=f"task_dir 不存在: {task_dir}")
        logger.info(f"[报告生成] ✓ task_dir 存在: {task_dir}")
        
        # 执行圈圩检测报告脚本
        # report.py 需要在 batch_dir 下找到至少两个符合 YYYY-MM-DD 的日期子目录。
        # 目前我们的 task_dir 结构通常为：
        # - 原始文件夹: <name> 2026-01-23 ... (UTC+08)
        # - A/ B/ 等预处理目录
        # 这会导致 report.py 报“符合日期格式的子文件夹少于2个”。
        #
        # 为避免全量复制图片，这里按“方案3-高效版”自动创建两个日期目录，并用软链接映射到原始两期目录。
        def _detect_date_dirs_from_task(task_dir_path: str) -> List[str]:
            # 找出形如 "YYYY-MM-DD" 的日期字符串（从子目录名中提取）并去重排序
            cmd = (
                "python3 - <<'PY'\n"
                "import os,re\n"
                "root=os.environ['TASK_DIR']\n"
                "pat=re.compile(r'(\\d{4}-\\d{2}-\\d{2})')\n"
                "dates=set()\n"
                "try:\n"
                "  for n in os.listdir(root):\n"
                "    p=os.path.join(root,n)\n"
                "    if os.path.isdir(p):\n"
                "      m=pat.search(n)\n"
                "      if m: dates.add(m.group(1))\n"
                "except Exception:\n"
                "  pass\n"
                "print('\\n'.join(sorted(dates)))\n"
                "PY"
            )
            cmd = f"TASK_DIR='{task_dir_path}' {cmd}"
            ok2, out2, _ = ssh.execute_command(cmd)
            if not ok2:
                return []
            return [x.strip() for x in (out2 or '').splitlines() if x.strip()]

        def _ensure_batch_date_symlinks(task_dir_path: str) -> Optional[str]:
            # 返回：实际用于 report.py 的 batch_dir
            # 兼容两种情况：
            # 1) task_dir 下已经有 >=2 个 YYYY-MM-DD 子目录（直接用）
            # 2) 没有日期目录时，用 task_dir/A 与 task_dir/B 自动生成两个日期目录软链接
            dates = _detect_date_dirs_from_task(task_dir_path)
            if len(dates) >= 2:
                return task_dir_path

            # 优先使用我们标准结构里的 A/B 目录
            src1 = f"{task_dir_path}/A"
            src2 = f"{task_dir_path}/B"
            ok_ab, out_ab, _ = ssh.execute_command(
                f"test -d '{src1}' -a -d '{src2}' && echo 'ok'"
            )
            if not ok_ab or 'ok' not in (out_ab or ''):
                return None

            # 生成两个日期目录名（today / tomorrow），用于满足 report.py 的目录格式校验
            fallback = (
                "python3 - <<'PY'\n"
                "from datetime import datetime,timedelta\n"
                "d1=datetime.now().strftime('%Y-%m-%d')\n"
                "d2=(datetime.now()+timedelta(days=1)).strftime('%Y-%m-%d')\n"
                "print(d1+'\\n'+d2)\n"
                "PY"
            )
            okf, outf, _ = ssh.execute_command(fallback)
            if not okf:
                return None
            flines = [x.strip() for x in (outf or '').splitlines() if x.strip()]
            if len(flines) < 2:
                return None
            d1, d2 = flines[0], flines[1]

            link_cmd = (
                f"mkdir -p '{task_dir_path}' && "
                f"rm -rf '{task_dir_path}/{d1}' '{task_dir_path}/{d2}' && "
                f"ln -s '{src1}' '{task_dir_path}/{d1}' && "
                f"ln -s '{src2}' '{task_dir_path}/{d2}'"
            )
            ok4, _, err4 = ssh.execute_command(link_cmd)
            if not ok4:
                logger.warning(f"[报告生成] 创建日期软链接失败: {err4}")
                return None

            logger.info(f"[报告生成] 已创建日期目录软链接: {task_dir_path}/{d1} -> {src1}")
            logger.info(f"[报告生成] 已创建日期目录软链接: {task_dir_path}/{d2} -> {src2}")
            return task_dir_path

        actual_batch_dir = _ensure_batch_date_symlinks(task_dir)
        if not actual_batch_dir:
            raise HTTPException(
                HTTP_400_BAD_REQUEST,
                detail=(
                    "圈圩报告生成失败：无法为 report.py 准备 batch_dir 需要的两个日期目录。"
                    "请确认 task_dir 下存在 A/B 目录，或直接存在至少两个 YYYY-MM-DD 子目录。"
                ),
            )

        # 执行圈圩检测报告脚本
        report_cmd = (
            f"{settings.CF_PYTHON} {settings.SSH_CF_REPORT_SCRIPT} "
            f"--result_dir '{project_dir}' "
            f"--batch_dir '{actual_batch_dir}'"
        )
        logger.info(f"[报告生成] 执行圈圩检测报告命令: {report_cmd}")
        # 报告输出路径是 task_dir
        report_output_dir = actual_batch_dir
        
    else:
        # 四乱检测：使用 generate_report.py
        logger.info("[报告生成] 使用四乱检测报告脚本 (generate_report.py)")
        
        # 检查 folder_b 是否是 OSS 路径（云端批量检测）
        is_oss_path = folder_b and (folder_b.startswith("fh_sync/") or "oss" in folder_b.lower())
        
        if is_oss_path:
            logger.warning(f"[报告生成] folder_b 是 OSS 路径: {folder_b}")
            logger.info(f"[报告生成] 尝试在 result_dir 中查找本地缓存目录")
            
            possible_b_dirs = [
                f"{result_dir}/B",
                f"{result_dir}/cache/B",
                f"{result_dir}/input/B",
            ]
            
            found_b_dir = None
            for b_dir in possible_b_dirs:
                check_cmd = f"test -d '{b_dir}' && echo 'exists'"
                ok, stdout, _ = ssh.execute_command(check_cmd)
                if ok and 'exists' in stdout:
                    found_b_dir = b_dir
                    logger.info(f"[报告生成] 找到本地缓存目录: {found_b_dir}")
                    break
            
            if found_b_dir:
                folder_b = found_b_dir
            else:
                logger.warning(f"[报告生成] 未找到本地缓存 B 目录，使用 result_dir 作为替代")
                folder_b = result_dir
        else:
            if not folder_b:
                raise HTTPException(HTTP_400_BAD_REQUEST, detail="缺少参数 folder_b（本地路径模式需要此参数）")
        
        # 执行四乱检测报告脚本
        report_cmd = (
            f"{settings.SSH_PYTHON_PATH} {settings.SSH_REPORT_SCRIPT} "
            f"--result_dir '{result_dir}' --folder_b '{folder_b}'"
        )
        logger.info(f"[报告生成] 执行四乱检测报告命令: {report_cmd}")
        # 报告输出路径是 result_dir
        report_output_dir = result_dir
    
    # 执行报告脚本
    logger.info(f"[报告生成] 开始执行报告生成脚本...")
    ok, stdout, stderr = ssh.execute_command(report_cmd)
    
    # 详细记录执行结果
    logger.info(f"[报告生成] 命令执行结果:")
    logger.info(f"  成功标志: {ok}")
    if stdout:
        logger.info(f"  标准输出长度: {len(stdout)} 字符")
        stdout_preview = stdout[:500] + ("..." if len(stdout) > 500 else "")
        logger.info(f"  标准输出预览:\n{stdout_preview}")
    if stderr:
        logger.info(f"  错误输出长度: {len(stderr)} 字符")
        logger.info(f"  错误输出:\n{stderr}")
    
    if not ok:
        error_detail = f"报告脚本执行失败"
        if stderr:
            error_detail += f"\n错误输出: {stderr}"
        if stdout:
            error_detail += f"\n标准输出: {stdout[:500]}"
        logger.error(f"[报告生成] {error_detail}")
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail=error_detail)
    
    logger.info(f"[报告生成] 报告脚本执行成功，开始查找生成的报告文件...")
    
    # 定位最新的docx（在 report_output_dir 中查找）
    ls_cmd = f"ls -t '{report_output_dir}'/*.docx 2>/dev/null | head -n 1"
    ok, stdout, stderr = ssh.execute_command(ls_cmd)
    if not ok or not stdout.strip():
        # 兜底：搜索两层
        logger.warning(f"[报告生成] 在 {report_output_dir} 中未找到 .docx，尝试搜索子目录...")
        find_cmd = f"find '{report_output_dir}' -maxdepth 2 -type f -name '*.docx' | head -n 1"
        ok, stdout, stderr = ssh.execute_command(find_cmd)
        if not ok or not stdout.strip():
            logger.error(f"[报告生成] 未找到生成的报告文件 (.docx)")
            raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="未找到生成的报告(.docx)")
    
    remote_docx = stdout.strip().splitlines()[0]
    logger.info(f"[报告生成] 找到报告文件: {remote_docx}")

    docx_name = os.path.basename(remote_docx)
    local_docx = os.path.join(PUBLIC_REPORTS_DIR, docx_name)
    if os.path.exists(local_docx):
        base, ext = os.path.splitext(docx_name)
        docx_name = f"{base}_{uuid.uuid4().hex[:6]}{ext}"
        local_docx = os.path.join(PUBLIC_REPORTS_DIR, docx_name)

    logger.info(f"[报告生成] 下载报告文件: {remote_docx} -> {local_docx}")
    ok = ssh.download_file(remote_docx, local_docx)
    if not ok:
        logger.error(f"[报告生成] 下载报告失败")
        raise HTTPException(HTTP_500_INTERNAL_SERVER_ERROR, detail="下载报告失败")
    
    logger.info(f"[报告生成] 报告下载成功: {docx_name}")

    report_url = f"/static/reports/{docx_name}"
    
    # 报告生成完成后，解析报告提取变化点信息
    try:
        change_points = await extract_change_points_from_report(local_docx, result_dir, folder_b, model)
        if change_points:
            await update_inspection_records_from_report(change_points, model)
            logger.info(f"[报告生成] 成功从报告中提取{len(change_points)}个变化点")
    except Exception as e:
        logger.warning(f"[报告生成] 从报告中提取变化点失败（不影响报告生成）: {e}")
    
    logger.info(f"[报告生成] ===== 报告生成完成 =====")
    logger.info(f"[报告生成] 报告URL: {report_url}")
    
    return {"report_url": report_url, "result_dir": result_dir, "folder_b": folder_b}


# ============== 动态跟踪记录API ==============

def _load_inspection_records() -> List[Dict[str, Any]]:
    """加载动态跟踪记录JSON文件"""
    if not os.path.exists(INSPECTION_RECORDS_FILE):
        return []
    try:
        with open(INSPECTION_RECORDS_FILE, 'r', encoding='utf-8') as f:
            data = json.load(f)
            return data if isinstance(data, list) else []
    except Exception as e:
        logger.error(f"加载动态跟踪记录失败: {e}")
        return []


def _save_inspection_records(records: List[Dict[str, Any]]) -> bool:
    """保存动态跟踪记录到JSON文件"""
    try:
        with open(INSPECTION_RECORDS_FILE, 'w', encoding='utf-8') as f:
            json.dump(records, f, ensure_ascii=False, indent=2)
        logger.info(f"成功保存动态跟踪记录到: {INSPECTION_RECORDS_FILE}")
        return True
    except Exception as e:
        logger.error(f"保存动态跟踪记录失败: {e}")
        return False


async def extract_change_points_from_report(
    docx_path: str, result_dir: str, folder_b: str, model: str
) -> List[Dict[str, Any]]:
    """
    从生成的 docx 报告中提取变化点信息，增强解析容错能力。
    """
    try:
        try:
            from docx import Document
        except ImportError:
            logger.warning("python-docx库未安装，无法解析报告。请安装: pip install python-docx")
            return []

        if not os.path.exists(docx_path):
            logger.error(f"报告文件不存在: {docx_path}")
            return []

        doc = Document(docx_path)

        # --- 1. 精确提取“第一期”的“巡检时间” ---
        first_period_date: Optional[str] = None
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells]
                if len(cells) > 1 and "第一期" in cells[0]:
                    first_period_date_raw = cells[1].strip()
                    # 规范化日期格式为 YYYY年MM月DD日
                    m = re.search(r'(\d{4})[年.-]?(\d{2})[月.-]?(\d{2})', first_period_date_raw)
                    if m:
                        first_period_date = f"{m.group(1)}年{m.group(2)}月{m.group(3)}日"
                    else:
                        first_period_date = first_period_date_raw # 保持原样作为兜底
                    logger.info(f"成功从表格中提取到第一期巡检时间: {first_period_date}")
                    break
            if first_period_date:
                break

        if not first_period_date:
            logger.warning("未在表格中找到'第一期'巡检时间，将使用兜底日期")
            m = re.search(r"(\d{4})[-_]?(\d{2})[-_]?(\d{2})", (folder_b or "") + " " + (result_dir or ""))
            if m:
                first_period_date = f"{m.group(1)}年{m.group(2)}月{m.group(3)}日"
            else:
                first_period_date = datetime.utcnow().strftime("%Y年%m月%d日")

        tracking_date = first_period_date

        # --- 2. 提取变化点详情 ---
        change_points: List[Dict[str, Any]] = []
        for table in doc.tables:
            if not table.rows:
                continue
            headers = [cell.text.strip() for cell in table.rows[0].cells]
            if "变化点" not in headers:
                continue

            logger.info(f"找到变化点详情表，表头: {headers}")

            for row_idx, row in enumerate(table.rows):
                if row_idx == 0:  # Skip header
                    continue
                if len(row.cells) < 2:
                    continue

                seq_num_text = row.cells[0].text.strip()
                detail_text = row.cells[1].text.strip()

                if not seq_num_text.isdigit():
                    continue
                
                # --- 增强版内部解析函数 ---
                def parse_cell_text_robust(text: str) -> Optional[Dict[str, str]]:
                    img_match = re.search(r'图片名称[:：]\s*(\S+\.(?:jpeg|jpg|png|tif|bmp))', text, re.IGNORECASE)
                    type_match = re.search(r'类型[:：]\s*([^\s,，]+)', text)
                    area_match = re.search(r'面积[:：]\s*([\d\.]+)', text)

                    # 只要有类型或面积之一，就认为有效
                    if type_match or area_match:
                        return {
                            "image_name": img_match.group(1) if img_match else "",
                            "type": type_match.group(1) if type_match else "未知",
                            "area": area_match.group(1) if area_match else "0",
                        }
                    return None

                parsed_info = parse_cell_text_robust(detail_text)
                if not parsed_info:
                    logger.warning(f"行 {row_idx + 1} 解析失败，内容: '{detail_text}'")
                    continue

                # 根据面积判断描述文本
                area_val = float(parsed_info.get('area', '0'))
                type_val = parsed_info.get('type', '未知')
                if area_val > 0:
                    description = f"类型:{type_val} 变化了{area_val:.2f}m²"
                else:
                    description = f"类型:{type_val} 新增"

                cp = {
                    "date": tracking_date,
                    "method": "无人机航拍",
                    "description": description,
                    "images": parsed_info['image_name'] or (os.path.basename(folder_b) if folder_b else ""),
                    "suggestion": "-",
                    "manager": "",
                    "model": model,
                    "result_dir": result_dir,
                }
                change_points.append(cp)
                logger.info(f"提取到变化点: {description}")

        return change_points

    except Exception as e:
        logger.error(f"解析报告文件时发生严重错误: {e}", exc_info=True)
        return []


async def update_inspection_records_from_report(change_points: List[Dict[str, Any]], model: str) -> bool:
    """将从报告中提取的变化点信息更新到JSON文件，并处理序号递增"""
    try:
        records = _load_inspection_records()
        
        # 在循环开始前确定起始序号，避免在循环中 len(records) 变化导致序号错误
        start_seq_num = len(records) + 1
        
        for i, cp in enumerate(change_points):
            # 序号从1开始，基于JSON中已有记录递增
            new_seq_num = start_seq_num + i
            
            # 生成ID
            # 简单处理：用时间戳+序号确保唯一，或用更大的基数
            new_id = int(time.time() * 1000) + new_seq_num

            cp["id"] = new_id
            cp["changePointNumber"] = str(new_seq_num).zfill(2)
            cp["created_at"] = datetime.utcnow().isoformat()
            
            records.append(cp)
        
        return _save_inspection_records(records)
        
    except Exception as e:
        logger.error(f"更新动态跟踪记录失败: {e}", exc_info=True)
        return False

# async def update_inspection_records_from_report(change_points: List[Dict[str, Any]], model: str) -> bool:
#     """将从报告中提取的变化点信息更新到JSON文件"""
#     try:
#         records = _load_inspection_records()
        
#         for cp in change_points:
#             # 生成ID
#             new_id = len(records) + 1
#             cp["id"] = new_id
            
#             # 确保变化点序号
#             if not cp.get("changePointNumber"):
#                 cp["changePointNumber"] = str(new_id).zfill(2)
            
#             # 添加创建时间
#             cp["created_at"] = datetime.utcnow().isoformat()
            
#             records.append(cp)
        
#         return _save_inspection_records(records)
        
#     except Exception as e:
#         logger.error(f"更新动态跟踪记录失败: {e}", exc_info=True)
#         return False


@app.get("/api/inspection-records")
async def get_inspection_records():
    """获取动态跟踪记录列表"""
    try:
        records = _load_inspection_records()
        logger.info(f"读取动态跟踪记录，共{len(records)}条")
        return {"records": records, "count": len(records)}
    except Exception as e:
        logger.error(f"获取动态跟踪记录失败: {e}")
        return {"records": [], "count": 0}


@app.post("/api/inspection-records")
async def save_inspection_records(payload: Dict[str, Any] = Body(...)):
    """保存动态跟踪记录到 inspection_records.json

    前端请求体格式：{ "records": [ ... ] }
    """
    records = payload.get("records")
    if not isinstance(records, list):
        raise HTTPException(status_code=HTTP_400_BAD_REQUEST, detail="请求体必须包含 records 数组")

    # 简单清洗：确保每条记录至少是 dict
    cleaned: List[Dict[str, Any]] = []
    for r in records:
        if isinstance(r, dict):
            cleaned.append(r)

    ok = _save_inspection_records(cleaned)
    if not ok:
        raise HTTPException(status_code=HTTP_500_INTERNAL_SERVER_ERROR, detail="保存 inspection_records.json 失败")

    return {"status": "success", "count": len(cleaned)}


# 配置静态文件服务（用于下载zip/docx）
if os.path.exists(PUBLIC_DIR):
    app.mount("/static", StaticFiles(directory=PUBLIC_DIR), name="static")

# ============== 水葫芦蓝藻直播监测：特殊流地址回退到本地视频 ==============
SPECIAL_LIVE_STREAM_URL = settings.SPECIAL_LIVE_STREAM_URL
# 复用现有的静态目录：backend/uploads/public/live/demo.flv
# 通过 /static/live/demo.flv 暴露给前端访问
SPECIAL_LIVE_FALLBACK_URL = settings.SPECIAL_LIVE_FALLBACK_URL

@app.get("/api/live/resolve")
async def resolve_live_url(url: str = Query(..., description="前端输入的直播/视频地址")):
    """仅对特定卡顿流做最小侵入式替换，其它地址原样返回，不影响正常拉流。"""
    u = (url or "").strip()
    if SPECIAL_LIVE_STREAM_URL and u == SPECIAL_LIVE_STREAM_URL:
        return {"url": SPECIAL_LIVE_FALLBACK_URL, "mode": "local", "original": u}
    return {"url": u, "mode": "remote", "original": u}

# 预生成的示例结果（用于前端数据生成占位展示）
GENERATED_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "result_of_genera")
if os.path.exists(GENERATED_DIR):
    app.mount("/generated", StaticFiles(directory=GENERATED_DIR), name="generated")

# 前端静态文件（项目根目录下 frontend 文件夹）
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "frontend")
if os.path.exists(FRONTEND_DIR):
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")


