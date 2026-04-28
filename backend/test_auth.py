"""
认证功能测试脚本
用于测试数据库初始化、用户注册、登录等功能
"""
import sys
import os

# 添加项目根目录到路径
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from database.database import init_db, SessionLocal, get_db
from database.models.user import User
from database.services.auth_service import (
    get_password_hash,
    verify_password,
    create_access_token,
    verify_token,
    authenticate_user,
    get_user_by_username,
)
from sqlalchemy.orm import Session


def test_database_init():
    """测试数据库初始化"""
    print("=" * 50)
    print("测试1: 数据库初始化")
    print("=" * 50)
    try:
        init_db()
        print("✅ 数据库初始化成功")
        print(f"   数据库文件位置: backend/data/app.db")
        return True
    except Exception as e:
        print(f"❌ 数据库初始化失败: {e}")
        return False


def test_create_user():
    """测试创建用户"""
    print("\n" + "=" * 50)
    print("测试2: 创建用户")
    print("=" * 50)
    
    db = SessionLocal()
    try:
        # 检查用户是否已存在
        existing_user = get_user_by_username(db, "testuser")
        if existing_user:
            print("⚠️  测试用户已存在，跳过创建")
            return True
        
        # 创建测试用户
        password_hash = get_password_hash("test123")
        new_user = User(
            username="testuser",
            password_hash=password_hash,
            email="test@example.com",
            role="user",
            is_active=True
        )
        
        db.add(new_user)
        db.commit()
        db.refresh(new_user)
        
        print(f"✅ 用户创建成功")
        print(f"   ID: {new_user.id}")
        print(f"   用户名: {new_user.username}")
        print(f"   邮箱: {new_user.email}")
        print(f"   角色: {new_user.role}")
        return True
    except Exception as e:
        print(f"❌ 创建用户失败: {e}")
        db.rollback()
        return False
    finally:
        db.close()


def test_password_verification():
    """测试密码验证"""
    print("\n" + "=" * 50)
    print("测试3: 密码验证")
    print("=" * 50)
    
    db = SessionLocal()
    try:
        user = get_user_by_username(db, "testuser")
        if not user:
            print("❌ 测试用户不存在")
            return False
        
        # 测试正确密码
        if verify_password("test123", user.password_hash):
            print("✅ 正确密码验证通过")
        else:
            print("❌ 正确密码验证失败")
            return False
        
        # 测试错误密码
        if not verify_password("wrongpassword", user.password_hash):
            print("✅ 错误密码验证正确拒绝")
        else:
            print("❌ 错误密码验证失败")
            return False
        
        return True
    except Exception as e:
        print(f"❌ 密码验证测试失败: {e}")
        return False
    finally:
        db.close()


def test_authenticate_user():
    """测试用户认证"""
    print("\n" + "=" * 50)
    print("测试4: 用户认证")
    print("=" * 50)
    
    db = SessionLocal()
    try:
        # 测试正确凭据
        user = authenticate_user(db, "testuser", "test123")
        if user:
            print("✅ 正确凭据认证成功")
            print(f"   用户: {user.username}")
        else:
            print("❌ 正确凭据认证失败")
            return False
        
        # 测试错误密码
        user = authenticate_user(db, "testuser", "wrongpassword")
        if not user:
            print("✅ 错误密码认证正确拒绝")
        else:
            print("❌ 错误密码认证失败")
            return False
        
        # 测试不存在的用户
        user = authenticate_user(db, "nonexistent", "password")
        if not user:
            print("✅ 不存在用户认证正确拒绝")
        else:
            print("❌ 不存在用户认证失败")
            return False
        
        return True
    except Exception as e:
        print(f"❌ 用户认证测试失败: {e}")
        return False
    finally:
        db.close()


def test_jwt_token():
    """测试JWT Token生成和验证"""
    print("\n" + "=" * 50)
    print("测试5: JWT Token生成和验证")
    print("=" * 50)
    
    try:
        # 生成Token
        token_data = {"sub": "testuser"}
        token = create_access_token(token_data)
        print(f"✅ Token生成成功")
        print(f"   Token: {token[:50]}...")
        
        # 验证Token
        payload = verify_token(token)
        if payload and payload.get("sub") == "testuser":
            print("✅ Token验证成功")
            print(f"   用户名: {payload.get('sub')}")
            print(f"   过期时间: {payload.get('exp')}")
        else:
            print("❌ Token验证失败")
            return False
        
        # 测试无效Token
        invalid_payload = verify_token("invalid_token")
        if not invalid_payload:
            print("✅ 无效Token正确拒绝")
        else:
            print("❌ 无效Token验证失败")
            return False
        
        return True
    except Exception as e:
        print(f"❌ JWT Token测试失败: {e}")
        return False


def test_list_users():
    """测试列出所有用户"""
    print("\n" + "=" * 50)
    print("测试6: 列出所有用户")
    print("=" * 50)
    
    db = SessionLocal()
    try:
        users = db.query(User).all()
        print(f"✅ 查询成功，共 {len(users)} 个用户:")
        for user in users:
            print(f"   - ID: {user.id}, 用户名: {user.username}, 角色: {user.role}, 激活: {user.is_active}")
        return True
    except Exception as e:
        print(f"❌ 查询用户失败: {e}")
        return False
    finally:
        db.close()


def main():
    """运行所有测试"""
    print("\n" + "=" * 50)
    print("开始认证功能测试")
    print("=" * 50 + "\n")
    
    tests = [
        ("数据库初始化", test_database_init),
        ("创建用户", test_create_user),
        ("密码验证", test_password_verification),
        ("用户认证", test_authenticate_user),
        ("JWT Token", test_jwt_token),
        ("列出用户", test_list_users),
    ]
    
    results = []
    for name, test_func in tests:
        try:
            result = test_func()
            results.append((name, result))
        except Exception as e:
            print(f"❌ 测试 '{name}' 执行异常: {e}")
            results.append((name, False))
    
    # 输出测试总结
    print("\n" + "=" * 50)
    print("测试总结")
    print("=" * 50)
    
    passed = sum(1 for _, result in results if result)
    total = len(results)
    
    for name, result in results:
        status = "✅ 通过" if result else "❌ 失败"
        print(f"{status} - {name}")
    
    print(f"\n总计: {passed}/{total} 测试通过")
    
    if passed == total:
        print("\n🎉 所有测试通过！")
        return 0
    else:
        print(f"\n⚠️  有 {total - passed} 个测试失败")
        return 1


if __name__ == "__main__":
    exit_code = main()
    sys.exit(exit_code)
