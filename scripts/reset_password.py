"""Reset a local Kotaemon account password when the administrator is locked out."""

import argparse
from hashlib import sha256
import getpass
import os
from pathlib import Path
import sys

from decouple import config

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "libs" / "ktem"), str(ROOT / "libs" / "kotaemon")]
os.chdir(ROOT)
os.environ.setdefault(
    "KH_APP_DATA_PATH",
    config("KH_API_APP_DATA_PATH", default=str(ROOT / "ktem_app_data" / "react")),
)


def main():
    parser = argparse.ArgumentParser(description="重置新版或旧版共享数据目录中的本地账号密码。")
    parser.add_argument("--username", required=True, help="账号用户名")
    args = parser.parse_args()
    password = getpass.getpass("输入新密码（至少 8 位）：")
    confirmation = getpass.getpass("再次输入新密码：")
    if len(password) < 8:
        parser.error("密码至少需要 8 个字符。")
    if password != confirmation:
        parser.error("两次输入的密码不一致。")

    from sqlmodel import Session, select
    from ktem.db.engine import engine
    from ktem.db.models import User

    with Session(engine) as session:
        user = session.execute(
            select(User).where(User.username_lower == args.username.strip().lower())
        ).scalars().one_or_none()
        if user is None:
            parser.error(
                "找不到账号。确认 KH_API_APP_DATA_PATH 指向该账号所在的数据目录后再运行。"
            )
        user.password = sha256(password.encode("utf-8")).hexdigest()
        session.add(user)
        session.commit()
    print(f"账号 {args.username} 的密码已重置。")


if __name__ == "__main__":
    main()
