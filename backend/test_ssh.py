"""
测试SSH连接脚本
运行方式：python test_ssh.py
"""
import sys
import os

# 添加app目录到路径
sys.path.insert(0, os.path.dirname(__file__))

from app.services.ssh_service import get_ssh_service
from app.config import settings


def test_ssh_connection():
    """测试SSH连接"""
    print("=" * 50)
    print("测试SSH连接")
    print("=" * 50)
    print(f"服务器地址: {settings.SSH_HOST}:{settings.SSH_PORT}")
    print(f"用户名: {settings.SSH_USERNAME}")
    print(f"密码: {'*' * len(settings.SSH_PASSWORD)}")
    print()
    
    ssh = get_ssh_service()
    
    # 测试连接
    print("1. 测试连接...")
    if ssh.connect():
        print("✓ SSH连接成功！")
    else:
        print("✗ SSH连接失败！")
        return
    
    # 测试执行命令
    print("\n2. 测试执行命令...")
    success, stdout, stderr = ssh.execute_command("echo 'Hello from remote server'")
    if success:
        print(f"✓ 命令执行成功: {stdout.strip()}")
    else:
        print(f"✗ 命令执行失败: {stderr}")
    
    # 测试Python环境
    print("\n3. 测试Python环境...")
    success, stdout, stderr = ssh.execute_command(f"{settings.SSH_PYTHON_PATH} --version")
    if success:
        print(f"✓ Python版本: {stdout.strip()}")
    else:
        print(f"✗ Python不可用: {stderr}")
    
    # 测试工作目录
    if settings.SSH_WORK_DIR:
        print(f"\n4. 测试工作目录: {settings.SSH_WORK_DIR}")
        success, stdout, stderr = ssh.execute_command(f"mkdir -p {settings.SSH_WORK_DIR} && ls -la {settings.SSH_WORK_DIR}")
        if success:
            print(f"✓ 工作目录可访问")
        else:
            print(f"✗ 工作目录访问失败: {stderr}")
    else:
        print("\n4. 测试默认临时目录: /tmp/change_detection")
        success, stdout, stderr = ssh.execute_command("mkdir -p /tmp/change_detection && ls -la /tmp/change_detection")
        if success:
            print(f"✓ 临时目录可访问")
        else:
            print(f"✗ 临时目录访问失败: {stderr}")
    
    # 测试模型路径
    if settings.SSH_MODEL_PATH:
        print(f"\n5. 测试模型路径: {settings.SSH_MODEL_PATH}")
        success, stdout, stderr = ssh.execute_command(f"test -f {settings.SSH_MODEL_PATH} && echo 'exists' || echo 'not found'")
        if success and 'exists' in stdout:
            print(f"✓ 模型文件存在")
        else:
            print(f"✗ 模型文件不存在或无法访问")
    else:
        print("\n5. 模型路径未配置 (SSH_MODEL_PATH)")
    
    ssh.disconnect()
    print("\n" + "=" * 50)
    print("测试完成")
    print("=" * 50)


if __name__ == "__main__":
    test_ssh_connection()

