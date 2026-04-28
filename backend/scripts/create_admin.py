import os
import sys
import getpass

# 确保可以从 backend/scripts 运行时正确导入 backend 下的包
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(CURRENT_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from database.database import init_db, SessionLocal  # noqa: E402
from database.models.user import User  # noqa: E402
from database.services.auth_service import get_password_hash, get_user_by_username  # noqa: E402


def main() -> int:
    init_db()

    username = os.getenv("ADMIN_USERNAME") or input("管理员用户名(默认 admin): ").strip() or "admin"
    email = os.getenv("ADMIN_EMAIL") or input("管理员邮箱(可选): ").strip() or None

    env_pwd = os.getenv("ADMIN_PASSWORD")
    if env_pwd:
        password = env_pwd
    else:
        password = getpass.getpass("管理员密码: ")
        password2 = getpass.getpass("再次输入密码: ")
        if password != password2:
            print("两次密码不一致")
            return 1

    db = SessionLocal()
    try:
        existing = get_user_by_username(db, username)
        if existing:
            # 幂等：已存在则更新为 admin 并重置密码（方便人工维护）
            existing.password_hash = get_password_hash(password)
            existing.role = "admin"
            existing.is_active = True
            if email is not None:
                existing.email = email
            db.add(existing)
            db.commit()
            print(f"管理员用户已存在，已更新: username={username}, id={existing.id}")
            return 0

        user = User(
            username=username,
            password_hash=get_password_hash(password),
            email=email,
            role="admin",
            is_active=True,
        )
        db.add(user)
        db.commit()
        db.refresh(user)
        print(f"管理员用户创建成功: username={user.username}, id={user.id}")
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
