import os
import logging
from typing import Optional, Tuple
import paramiko
from scp import SCPClient

from ..config import settings

logger = logging.getLogger(__name__)


class SSHService:
    """SSH连接服务，用于连接远程服务器并执行命令"""
    
    def __init__(self):
        self.client: Optional[paramiko.SSHClient] = None
        self.scp_client: Optional[SCPClient] = None
    
    def is_connected(self) -> bool:
        """检查SSH连接是否有效"""
        if self.client is None:
            return False
        try:
            # 尝试发送一个空命令来检查连接是否活跃
            transport = self.client.get_transport()
            if transport is None:
                return False
            return transport.is_active()
        except:
            return False
    
    def connect(self) -> bool:
        """建立SSH连接（如果已连接则复用）"""
        # 如果连接已存在且有效，直接返回
        if self.is_connected():
            logger.debug("复用现有SSH连接")
            return True
        
        # 关闭旧连接
        self.disconnect()
        
        try:
            self.client = paramiko.SSHClient()
            self.client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            
            self.client.connect(
                hostname=settings.SSH_HOST,
                port=settings.SSH_PORT,
                username=settings.SSH_USERNAME,
                password=settings.SSH_PASSWORD,
                timeout=10
            )
            
            # 创建SCP客户端用于文件传输
            self.scp_client = SCPClient(self.client.get_transport())
            logger.info(f"SSH连接成功: {settings.SSH_HOST}:{settings.SSH_PORT}")
            return True
        except Exception as e:
            logger.error(f"SSH连接失败: {e}")
            return False
    
    def disconnect(self):
        """关闭SSH连接"""
        if self.scp_client:
            self.scp_client.close()
        if self.client:
            self.client.close()
        self.client = None
        self.scp_client = None
    
    def upload_file(self, local_path: str, remote_path: str) -> bool:
        """上传文件到远程服务器"""
        try:
            if not self.is_connected():
                if not self.connect():
                    return False
            logger.debug(f"上传文件: {local_path} -> {remote_path}")
            self.scp_client.put(local_path, remote_path)
            return True
        except Exception as e:
            logger.error(f"文件上传失败: {e}")
            # 连接可能已断开，尝试重新连接
            if not self.is_connected():
                if self.connect():
                    try:
                        self.scp_client.put(local_path, remote_path)
                        return True
                    except Exception as e2:
                        logger.error(f"重连后上传仍然失败: {e2}")
            return False
    
    def download_file(self, remote_path: str, local_path: str) -> bool:
        """从远程服务器下载文件"""
        try:
            if not self.is_connected():
                if not self.connect():
                    return False
            logger.debug(f"下载文件: {remote_path} -> {local_path}")
            self.scp_client.get(remote_path, local_path)
            return True
        except Exception as e:
            logger.error(f"文件下载失败: {e}")
            # 连接可能已断开，尝试重新连接
            if not self.is_connected():
                if self.connect():
                    try:
                        self.scp_client.get(remote_path, local_path)
                        return True
                    except Exception as e2:
                        logger.error(f"重连后下载仍然失败: {e2}")
            return False
    
    def execute_command(self, command: str) -> Tuple[bool, str, str]:
        """
        在远程服务器执行命令
        返回: (成功标志, 标准输出, 错误输出)
        """
        try:
            if not self.is_connected():
                if not self.connect():
                    return False, "", "SSH连接失败"
            
            stdin, stdout, stderr = self.client.exec_command(command)
            exit_status = stdout.channel.recv_exit_status()
            
            stdout_text = stdout.read().decode('utf-8', errors='ignore')
            stderr_text = stderr.read().decode('utf-8', errors='ignore')
            
            return exit_status == 0, stdout_text, stderr_text
        except Exception as e:
            # 连接可能已断开，尝试重新连接
            if not self.is_connected():
                if self.connect():
                    try:
                        stdin, stdout, stderr = self.client.exec_command(command)
                        exit_status = stdout.channel.recv_exit_status()
                        stdout_text = stdout.read().decode('utf-8', errors='ignore')
                        stderr_text = stderr.read().decode('utf-8', errors='ignore')
                        return exit_status == 0, stdout_text, stderr_text
                    except Exception as e2:
                        return False, "", str(e2)
            return False, "", str(e)
    
    def file_exists(self, remote_path: str) -> bool:
        """检查远程文件是否存在"""
        try:
            if not self.is_connected():
                if not self.connect():
                    return False
            stdin, stdout, stderr = self.client.exec_command(f"test -f {remote_path} && echo 'exists'")
            exit_status = stdout.channel.recv_exit_status()
            output = stdout.read().decode('utf-8', errors='ignore')
            return exit_status == 0 and 'exists' in output
        except:
            return False
    
    def files_exist(self, remote_paths: list) -> dict:
        """批量检查多个远程文件是否存在（优化：一次命令检查多个文件）"""
        if not remote_paths:
            return {}
        try:
            if not self.is_connected():
                if not self.connect():
                    return {path: False for path in remote_paths}
            
            # 使用一个命令检查所有文件
            check_cmd = " && ".join([f"test -f '{path}' && echo '{path}:exists'" for path in remote_paths])
            stdin, stdout, stderr = self.client.exec_command(check_cmd)
            exit_status = stdout.channel.recv_exit_status()
            output = stdout.read().decode('utf-8', errors='ignore')
            
            # 解析输出
            results = {path: False for path in remote_paths}
            for line in output.strip().split('\n'):
                if ':exists' in line:
                    path = line.split(':exists')[0]
                    if path in results:
                        results[path] = True
            
            return results
        except:
            return {path: False for path in remote_paths}
    
    def __enter__(self):
        """上下文管理器入口"""
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        """上下文管理器出口"""
        self.disconnect()


# 全局SSH服务实例（单例模式）
_ssh_service: Optional[SSHService] = None


def get_ssh_service() -> SSHService:
    """获取SSH服务实例（单例）"""
    global _ssh_service
    if _ssh_service is None:
        _ssh_service = SSHService()
    return _ssh_service

