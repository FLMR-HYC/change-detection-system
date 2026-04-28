"""
认证服务
提供密码加密、JWT Token生成和验证等功能
"""
from datetime import datetime, timedelta
from typing import Optional
from jose import JWTError, jwt
from sqlalchemy.orm import Session

from ..models.user import User

# 尝试导入bcrypt，如果失败则使用passlib
try:
    import bcrypt
    USE_DIRECT_BCRYPT = True
except ImportError:
    USE_DIRECT_BCRYPT = False
    from passlib.context import CryptContext

# 导入配置 - 使用绝对导入避免相对导入问题
import sys
import os
# 获取backend目录路径
backend_path = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(__file__))))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

try:
    from app.config import settings
except ImportError:
    # 如果还是失败，尝试从环境变量读取（备用方案）
    import os as os_env
    class Settings:
        SECRET_KEY = os_env.getenv("SECRET_KEY", "your-secret-key-change-this-in-production")
        ALGORITHM = "HS256"
        ACCESS_TOKEN_EXPIRE_MINUTES = int(os_env.getenv("ACCESS_TOKEN_EXPIRE_MINUTES", "120"))
    settings = Settings()

# 密码加密上下文
# 优先使用直接bcrypt，避免passlib的版本兼容性问题
if USE_DIRECT_BCRYPT:
    # 直接使用bcrypt库，更稳定
    BCRYPT_ROUNDS = 12
else:
    # 使用passlib作为备用方案
    try:
        pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")
    except Exception:
        # 最后的备用方案
        pwd_context = CryptContext(schemes=["pbkdf2_sha256"], deprecated="auto")

# JWT配置（从settings中读取）
SECRET_KEY = settings.SECRET_KEY
ALGORITHM = settings.ALGORITHM
ACCESS_TOKEN_EXPIRE_MINUTES = settings.ACCESS_TOKEN_EXPIRE_MINUTES


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """
    验证密码
    
    Args:
        plain_password: 明文密码
        hashed_password: 加密后的密码
        
    Returns:
        bool: 密码是否正确
    """
    try:
        if USE_DIRECT_BCRYPT:
            # 直接使用bcrypt验证
            password_bytes = plain_password.encode('utf-8')
            if len(password_bytes) > 72:
                password_bytes = password_bytes[:72]
            # hashed_password可能是字符串，需要转换为bytes
            if isinstance(hashed_password, str):
                hashed_bytes = hashed_password.encode('utf-8')
            else:
                hashed_bytes = hashed_password
            return bcrypt.checkpw(password_bytes, hashed_bytes)
        else:
            # 使用passlib验证
            password_bytes = plain_password.encode('utf-8')
            if len(password_bytes) > 72:
                plain_password = password_bytes[:72].decode('utf-8', errors='ignore')
            return pwd_context.verify(plain_password, hashed_password)
    except Exception:
        # 如果验证失败，返回False
        return False


def get_password_hash(password: str) -> str:
    """
    加密密码
    
    Args:
        password: 明文密码
        
    Returns:
        str: 加密后的密码
    """
    try:
        # bcrypt限制密码长度不能超过72字节
        password_bytes = password.encode('utf-8')
        if len(password_bytes) > 72:
            # 截断到72字节
            password_bytes = password_bytes[:72]
        
        if USE_DIRECT_BCRYPT:
            # 直接使用bcrypt加密
            salt = bcrypt.gensalt(rounds=BCRYPT_ROUNDS)
            hashed = bcrypt.hashpw(password_bytes, salt)
            return hashed.decode('utf-8')
        else:
            # 使用passlib加密
            password_str = password_bytes.decode('utf-8', errors='ignore')
            hashed = pwd_context.hash(password_str)
            return hashed
    except Exception as e:
        # 如果加密失败，抛出更详细的错误信息
        raise ValueError(f"密码加密失败: {e}. 密码长度: {len(password.encode('utf-8'))} 字节")


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """
    创建JWT Token
    
    Args:
        data: 要编码的数据（通常是用户ID和用户名）
        expires_delta: 过期时间增量，如果为None则使用默认值
        
    Returns:
        str: JWT Token字符串
    """
    to_encode = data.copy()
    
    if expires_delta:
        expire = datetime.utcnow() + expires_delta
    else:
        expire = datetime.utcnow() + timedelta(minutes=ACCESS_TOKEN_EXPIRE_MINUTES)
    
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, SECRET_KEY, algorithm=ALGORITHM)
    return encoded_jwt


def verify_token(token: str) -> Optional[dict]:
    """
    验证JWT Token
    
    Args:
        token: JWT Token字符串
        
    Returns:
        dict: Token解码后的数据，如果Token无效则返回None
    """
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
        return payload
    except JWTError:
        return None


def get_user_by_username(db: Session, username: str) -> Optional[User]:
    """
    根据用户名获取用户
    
    Args:
        db: 数据库会话
        username: 用户名
        
    Returns:
        User: 用户对象，如果不存在则返回None
    """
    return db.query(User).filter(User.username == username).first()


def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    """
    验证用户登录
    
    Args:
        db: 数据库会话
        username: 用户名
        password: 密码
        
    Returns:
        User: 如果验证成功返回用户对象，否则返回None
    """
    user = get_user_by_username(db, username)
    if not user:
        return None
    if not verify_password(password, user.password_hash):
        return None
    if not user.is_active:
        return None
    return user
