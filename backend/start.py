#!/usr/bin/env python
"""
变化检测系统后端启动脚本
"""
import os
import sys
import uvicorn
from pathlib import Path

# 添加当前目录到Python路径
backend_dir = Path(__file__).parent
sys.path.insert(0, str(backend_dir))

def main():
    """启动FastAPI应用"""
    # 检查环境变量文件
    env_file = backend_dir / ".env"
    if not env_file.exists():
        env_example = backend_dir / ".env.example"
        if env_example.exists():
            print("=" * 60)
            print("警告: 未找到 .env 配置文件")
            print(f"请复制 {env_example} 为 .env 并修改配置")
            print("=" * 60)
        else:
            print("提示: 将使用默认配置或环境变量")
    
    # 从环境变量获取配置，或使用默认值
    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", 8000))
    reload = os.getenv("RELOAD", "true").lower() == "true"
    workers = int(os.getenv("WORKERS", 1))
    
    print("=" * 60)
    print("变化检测系统后端")
    print("=" * 60)
    print(f"启动地址: http://{host}:{port}")
    print(f"开发模式: {reload}")
    print(f"工作进程数: {workers}")
    print("=" * 60)
    print("API文档: http://localhost:8000/docs")
    print("健康检查: http://localhost:8000/api/health")
    print("=" * 60)
    
    # 启动应用
    if reload and workers == 1:
        # 开发模式：自动重载
        uvicorn.run(
            "backend.app.main:app",
            host=host,
            port=port,
            reload=reload,
            reload_dirs=[str(backend_dir / "app")],
        )
    else:
        # 生产模式：多进程
        uvicorn.run(
            "backend.app.main:app",
            host=host,
            port=port,
            workers=workers,
        )

if __name__ == "__main__":
    main()






























