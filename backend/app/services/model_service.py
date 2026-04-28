import os
import base64
import json
import logging
import time
import asyncio
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Dict, Optional
import httpx
import tempfile

from ..config import settings
from .ssh_service import get_ssh_service

# 配置日志
logger = logging.getLogger(__name__)

# 线程池用于并行文件操作
_executor = ThreadPoolExecutor(max_workers=4)


async def call_cloud_model(image1_path: str, image2_path: str) -> Optional[Dict[str, Any]]:
    """
    根据配置调用不同的模型服务：
    - ssh: 通过SSH连接远程服务器执行推理
    - cloud: 通过HTTP调用云端接口
    - local: 本地模型推理（待实现）
    """
    if settings.MODEL_TYPE == "ssh":
        return await call_ssh_model(image1_path, image2_path)
    elif settings.MODEL_TYPE == "cloud":
        return await call_http_model(image1_path, image2_path)
    elif settings.MODEL_TYPE == "local":
        # 本地模型调用（待实现）
        return {
            "resultImage": None,
            "stats": {
                "changedPixels": 0,
                "changePercentage": "0.00",
                "imageSize": "0 × 0",
                "totalPixels": 0,
            },
            "note": "本地模型调用功能待实现"
        }
    else:
        # 未配置时返回占位响应
        return {
            "resultImage": None,
            "stats": {
                "changedPixels": 0,
                "changePercentage": "0.00",
                "imageSize": "0 × 0",
                "totalPixels": 0,
            },
            "note": f"未配置模型类型 (MODEL_TYPE={settings.MODEL_TYPE})，返回占位结果。请在 .env 中设置。"
        }


async def call_ssh_model(image1_path: str, image2_path: str) -> Optional[Dict[str, Any]]:
    """
    通过SSH连接远程服务器执行模型推理
    
    工作流程：
    1. 上传两张图片到远程服务器临时目录
    2. 执行推理命令（需要根据实际模型调整）
    3. 下载结果文件
    4. 读取结果并返回
    """
    start_time = time.time()
    logger.info("=" * 50)
    logger.info("开始SSH模型调用流程")
    logger.info(f"本地图片1路径: {image1_path}")
    logger.info(f"本地图片2路径: {image2_path}")
    
    ssh = get_ssh_service()
    
    # 创建远程临时目录
    remote_temp_dir = settings.SSH_WORK_DIR or "/tmp/change_detection"

    base1 = os.path.basename(image1_path)
    base2 = os.path.basename(image2_path)

    # 方案B：若两张图文件名不同，则远端直接使用原名；若相同，为避免覆盖仍加 input1_/input2_ 前缀
    if base1 != base2:
        remote_image1 = f"{remote_temp_dir}/{base1}"
        remote_image2 = f"{remote_temp_dir}/{base2}"
    else:
        remote_image1 = f"{remote_temp_dir}/input1_{base1}"
        remote_image2 = f"{remote_temp_dir}/input2_{base2}"

    remote_result_image = f"{remote_temp_dir}/result_{os.urandom(8).hex()}.png"  # 使用随机文件名避免冲突

    try:
        # 1. 连接SSH（复用现有连接）
        connect_start = time.time()
        if not ssh.connect():
            return {
                "resultImage": None,
                "stats": {"changedPixels": 0, "changePercentage": "0.00", "imageSize": "0 × 0", "totalPixels": 0},
                "error": "SSH连接失败"
            }
        connect_time = time.time() - connect_start
        logger.info(f"SSH连接耗时: {connect_time:.2f}秒")
        
        # 2. 创建远程临时目录
        mkdir_start = time.time()
        logger.info(f"创建远程临时目录: {remote_temp_dir}")
        success, stdout, stderr = ssh.execute_command(f"mkdir -p {remote_temp_dir}")
        if not success:
            logger.error(f"创建目录失败: {stderr}")
        else:
            logger.info(f"目录创建成功")
        mkdir_time = time.time() - mkdir_start
        logger.info(f"创建目录耗时: {mkdir_time:.2f}秒")
        
        # 3. 并行上传两张图片到远程服务器
        upload_start = time.time()
        logger.info(f"开始并行上传图片...")
        
        def upload_with_new_connection(local_path: str, remote_path: str) -> bool:
            """使用新的SSH连接上传文件（避免SCP并发冲突）"""
            from .ssh_service import SSHService
            import paramiko
            from scp import SCPClient
            
            temp_ssh = SSHService()
            try:
                if not temp_ssh.connect():
                    logger.error(f"创建临时SSH连接失败")
                    return False
                # 直接使用已连接的SCP客户端上传，避免重复检查
                logger.debug(f"上传文件: {local_path} -> {remote_path}")
                temp_ssh.scp_client.put(local_path, remote_path)
                return True
            except Exception as e:
                logger.error(f"文件上传失败: {e}")
                return False
            finally:
                temp_ssh.disconnect()
        
        def upload_image1():
            return upload_with_new_connection(image1_path, remote_image1)
        
        def upload_image2():
            return upload_with_new_connection(image2_path, remote_image2)
        
        # 使用线程池并行上传（每个任务使用独立的SSH连接）
        loop = asyncio.get_event_loop()
        future1 = loop.run_in_executor(_executor, upload_image1)
        future2 = loop.run_in_executor(_executor, upload_image2)
        
        result1, result2 = await asyncio.gather(future1, future2)
        
        if not result1:
            logger.error(f"上传图片1失败")
            return {"error": "上传图片1失败"}
        if not result2:
            logger.error(f"上传图片2失败")
            return {"error": "上传图片2失败"}
        
        upload_time = time.time() - upload_start
        logger.info(f"并行上传完成，耗时: {upload_time:.2f}秒")
        
        # 4. 批量验证文件是否上传成功（优化：一次命令检查两个文件）
        verify_start = time.time()
        logger.info(f"验证远程文件是否存在...")
        file_check_results = ssh.files_exist([remote_image1, remote_image2])
        
        if not file_check_results.get(remote_image1, False):
            logger.error(f"✗ 远程文件1不存在: {remote_image1}")
            return {"error": f"上传后验证失败: {remote_image1} 不存在"}
        if not file_check_results.get(remote_image2, False):
            logger.error(f"✗ 远程文件2不存在: {remote_image2}")
            return {"error": f"上传后验证失败: {remote_image2} 不存在"}
        
        logger.info(f"✓ 远程文件验证通过")
        verify_time = time.time() - verify_start
        logger.info(f"文件验证耗时: {verify_time:.2f}秒")
        
        # 5. 执行推理命令
        # 使用实际的推理脚本，确保使用虚拟环境中的Python
        inference_start = time.time()
        # 根据配置为 BAN 指定 CUDA_VISIBLE_DEVICES（例如只用 GPU 1）
        cuda_prefix = (
            f"CUDA_VISIBLE_DEVICES={settings.SSH_CUDA_VISIBLE} "
            if getattr(settings, 'SSH_CUDA_VISIBLE', None)
            else ""
        )
        inference_command = (
            f"cd {os.path.dirname(settings.SSH_INFERENCE_SCRIPT)} && "
            f"{cuda_prefix}{settings.SSH_PYTHON_PATH} {settings.SSH_INFERENCE_SCRIPT} "
            f"--img_a '{remote_image1}' "
            f"--img_b '{remote_image2}' "
            f"--output '{remote_result_image}' "
            f"--bbox_pad {settings.SSH_BBOX_PAD}"
        )
        
        logger.info(f"执行推理命令:")
        logger.info(f"  命令: {inference_command}")
        logger.info(f"  远程结果输出路径: {remote_result_image}")
        
        success, stdout, stderr = ssh.execute_command(inference_command)
        inference_time = time.time() - inference_start
        logger.info(f"推理命令执行结果:")
        logger.info(f"  成功: {success}")
        logger.info(f"  推理耗时: {inference_time:.2f}秒")
        if stdout:
            logger.info(f"  标准输出: {stdout}")
        if stderr:
            logger.warning(f"  错误输出: {stderr}")
        
        if not success:
            logger.error(f"推理执行失败")
            return {
                "error": f"推理执行失败: {stderr}",
                "stdout": stdout
            }
        
        # 6. 下载结果文件
        download_start = time.time()
        local_result_image = os.path.join(tempfile.gettempdir(), f"result_{os.urandom(8).hex()}.png")
        logger.info(f"准备下载结果文件:")
        logger.info(f"  远程路径: {remote_result_image}")
        logger.info(f"  本地路径: {local_result_image}")
        
        # 下载结果图片
        logger.info(f"检查远程结果文件是否存在...")
        file_exists = ssh.file_exists(remote_result_image)
        logger.info(f"  文件存在: {file_exists}")
        if not file_exists:
            logger.error(f"推理完成但未找到结果图片: {remote_result_image}")
            return {
                "error": "推理完成但未找到结果图片",
                "stdout": stdout,
                "stderr": stderr,
                "remote_result_path": remote_result_image
            }
        
        logger.info(f"开始下载结果文件...")
        if not ssh.download_file(remote_result_image, local_result_image):
            logger.error(f"下载结果图片失败: {remote_result_image} -> {local_result_image}")
            return {"error": "下载结果图片失败"}
        download_time = time.time() - download_start
        logger.info(f"结果文件下载成功，耗时: {download_time:.2f}秒")
        
        # 7. 读取结果
        read_start = time.time()
        result = {
            "resultImage": None,
            "stats": {
                "changedPixels": 0,
                "changePercentage": "0.00",
                "imageSize": "0 × 0",
                "totalPixels": 0,
            }
        }
        read_time = 0.0  # 初始化，确保变量在正确作用域
        
        # 读取结果图片（base64编码）
        logger.info(f"读取本地结果文件:")
        logger.info(f"  文件路径: {local_result_image}")
        logger.info(f"  文件存在: {os.path.exists(local_result_image)}")
        
        if os.path.exists(local_result_image):
            try:
                # 读取图片并转换为base64
                with open(local_result_image, 'rb') as f:
                    image_data = f.read()
                    file_size = len(image_data)
                    logger.info(f"  文件大小: {file_size} 字节 ({file_size / 1024:.2f} KB)")
                    result["resultImage"] = base64.b64encode(image_data).decode('utf-8')
                    logger.info(f"  Base64编码长度: {len(result['resultImage'])} 字符")
                read_time = time.time() - read_start
                logger.info(f"文件读取和编码耗时: {read_time:.2f}秒")
                
                # 尝试从图片中获取尺寸信息（使用PIL或opencv）
                # 这里先使用简单的占位，如果需要统计信息，可以后续添加图片分析
                try:
                    from PIL import Image
                    img = Image.open(local_result_image)
                    width, height = img.size
                    total_pixels = width * height
                    result["stats"]["imageSize"] = f"{width} × {height}"
                    result["stats"]["totalPixels"] = total_pixels
                except ImportError:
                    # 如果没有PIL，跳过尺寸统计
                    pass
                except Exception as e:
                    print(f"获取图片尺寸失败: {e}")
                    
            except Exception as e:
                logger.error(f"读取结果图片失败: {str(e)}")
                logger.error(f"  文件路径: {local_result_image}")
                return {
                    "error": f"读取结果图片失败: {str(e)}",
                    "resultImage": None,
                    "stats": result["stats"]
                }
        else:
            logger.error(f"结果图片文件不存在: {local_result_image}")
            return {
                "error": "结果图片文件不存在",
                "resultImage": None,
                "stats": result["stats"]
            }
        
        # 清理本地临时文件
        try:
            if os.path.exists(local_result_image):
                logger.info(f"清理本地临时文件: {local_result_image}")
                os.remove(local_result_image)
        except Exception as e:
            logger.warning(f"清理本地临时文件失败: {e}")
        
        # 清理远程临时文件
        cleanup_start = time.time()
        logger.info(f"清理远程临时文件...")
        cleanup_command = f"rm -f '{remote_image1}' '{remote_image2}' '{remote_result_image}'"
        success, stdout, stderr = ssh.execute_command(cleanup_command)
        if success:
            logger.info(f"远程临时文件清理成功")
            logger.info(f"  已删除: {remote_image1}")
            logger.info(f"  已删除: {remote_image2}")
            logger.info(f"  已删除: {remote_result_image}")
        else:
            logger.warning(f"远程临时文件清理失败: {stderr}")
        cleanup_time = time.time() - cleanup_start
        logger.info(f"清理耗时: {cleanup_time:.2f}秒")
        
        total_time = time.time() - start_time
        logger.info(f"SSH模型调用流程完成")
        logger.info(f"性能统计:")
        logger.info(f"  总耗时: {total_time:.2f}秒")
        logger.info(f"  - SSH连接: {connect_time:.2f}秒")
        logger.info(f"  - 创建目录: {mkdir_time:.2f}秒")
        logger.info(f"  - 并行上传: {upload_time:.2f}秒")
        logger.info(f"  - 文件验证: {verify_time:.2f}秒")
        logger.info(f"  - 模型推理: {inference_time:.2f}秒")
        logger.info(f"  - 下载结果: {download_time:.2f}秒")
        logger.info(f"  - 读取编码: {read_time:.2f}秒")
        logger.info(f"  - 清理文件: {cleanup_time:.2f}秒")
        
        # 验证时间统计的合理性
        sum_time = connect_time + mkdir_time + upload_time + verify_time + inference_time + download_time + read_time + cleanup_time
        logger.info(f"  各步骤累计: {sum_time:.2f}秒 (与总耗时差异: {abs(total_time - sum_time):.2f}秒)")
        logger.info("=" * 50)
        
        # 注意：不在这里断开SSH连接，保持连接打开以便下次复用
        # ssh.disconnect()
        
        return result
        
    except Exception as e:
        logger.error(f"SSH模型调用异常: {str(e)}")
        return {
            "error": f"SSH模型调用异常: {str(e)}",
            "resultImage": None,
            "stats": {"changedPixels": 0, "changePercentage": "0.00", "imageSize": "0 × 0", "totalPixels": 0}
        }
    # 注意：不在finally中断开连接，保持连接打开以便复用
    # finally:
    #     ssh.disconnect()


async def call_http_model(image1_path: str, image2_path: str) -> Optional[Dict[str, Any]]:
    """
    通过HTTP调用云端模型接口
    """
    if not settings.CLOUD_MODEL_URL:
        return {
            "resultImage": None,
            "stats": {
                "changedPixels": 0,
                "changePercentage": "0.00",
                "imageSize": "0 × 0",
                "totalPixels": 0,
            },
            "note": "未配置 CLOUD_MODEL_URL，返回占位结果。请在 .env 中设置。"
        }

    headers = {}
    if settings.CLOUD_MODEL_API_KEY:
        headers["Authorization"] = f"Bearer {settings.CLOUD_MODEL_API_KEY}"

    timeout = httpx.Timeout(settings.REQUEST_TIMEOUT)

    # 以流的形式上传，避免一次性读入内存
    async with httpx.AsyncClient(timeout=timeout, headers=headers, verify=True) as client:
        with open(image1_path, "rb") as f1, open(image2_path, "rb") as f2:
            files = {
                "image1": (os.path.basename(image1_path), f1, "application/octet-stream"),
                "image2": (os.path.basename(image2_path), f2, "application/octet-stream"),
            }
            resp = await client.post(str(settings.CLOUD_MODEL_URL), files=files)
            resp.raise_for_status()
            return resp.json()
