import os
import sys
from typing import List

# 确保可以从 backend/scripts 运行时正确导入 backend 下的包
CURRENT_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(CURRENT_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from database.database import SessionLocal  # noqa: E402
from database.models.user import User  # noqa: E402


def print_table(headers: List[str], rows: List[List[str]]) -> None:
    widths = [len(h) for h in headers]
    for row in rows:
        for i, cell in enumerate(row):
            widths[i] = max(widths[i], len(cell))

    def fmt_row(cols: List[str]) -> str:
        return " | ".join(col.ljust(widths[i]) for i, col in enumerate(cols))

    print(fmt_row(headers))
    print("-+-".join("-" * w for w in widths))
    for row in rows:
        print(fmt_row(row))


def main() -> int:
    db = SessionLocal()
    try:
        users = db.query(User).order_by(User.id.asc()).all()
        rows: List[List[str]] = []
        for u in users:
            rows.append(
                [
                    str(u.id),
                    str(u.username),
                    str(u.email) if u.email is not None else "",
                    str(u.role),
                    "1" if u.is_active else "0",
                    str(u.created_at) if u.created_at is not None else "",
                    str(u.updated_at) if u.updated_at is not None else "",
                ]
            )

        print(f"users 表共 {len(rows)} 条记录")
        print_table(
            headers=["id", "username", "email", "role", "active", "created_at", "updated_at"],
            rows=rows,
        )
        return 0
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
