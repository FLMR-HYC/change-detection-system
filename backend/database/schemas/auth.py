"""
认证相关的Pydantic Schema
用于API请求和响应的数据验证
"""
from pydantic import BaseModel, EmailStr
from typing import Optional
from datetime import datetime


class UserLogin(BaseModel):
    """
    用户登录请求Schema
    """
    username: str
    password: str
    
    class Config:
        json_schema_extra = {
            "example": {
                "username": "admin",
                "password": "your_password"
            }
        }


class UserRegister(BaseModel):
    """
    用户注册请求Schema
    """
    username: str
    password: str
    email: Optional[EmailStr] = None
    
    class Config:
        json_schema_extra = {
            "example": {
                "username": "newuser",
                "password": "secure_password",
                "email": "user@example.com"
            }
        }


class Token(BaseModel):
    """
    Token响应Schema
    """
    access_token: str
    token_type: str = "bearer"
    
    class Config:
        json_schema_extra = {
            "example": {
                "access_token": "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9...",
                "token_type": "bearer"
            }
        }


class UserResponse(BaseModel):
    """
    用户信息响应Schema
    """
    id: int
    username: str
    email: Optional[str] = None
    role: str
    is_active: bool
    created_at: datetime
    
    class Config:
        from_attributes = True  # 允许从ORM对象创建
        json_schema_extra = {
            "example": {
                "id": 1,
                "username": "admin",
                "email": "admin@example.com",
                "role": "admin",
                "is_active": True,
                "created_at": "2024-01-01T00:00:00"
            }
        }
