"""Bootstrap the first administrator:  python -m app.seed

Idempotent. If SEED_ADMIN_PASSWORD is not set, a strong password is generated and
printed once — it is never written to disk or logs.
"""

from __future__ import annotations

import asyncio
import sys

from sqlalchemy import func, select

from app.core.config import settings
from app.core.db import dispose_engine, session_scope
from app.core.enums import Role
from app.core.logging import configure_logging
from app.core.security import generate_password, hash_password
from app.models import User


async def _seed() -> int:
    email = settings.seed_admin_email.strip().lower()
    if not email:
        print("SEED_ADMIN_EMAIL is not set.", file=sys.stderr)
        return 1

    async with session_scope() as db:
        existing = await db.scalar(select(User).where(User.email == email))
        if existing is not None:
            if existing.role != Role.ADMIN:
                existing.role = Role.ADMIN
                print(f"Promoted existing user {email} to ADMIN.")
            else:
                print(f"Admin {email} already exists — nothing to do.")
            return 0

        total_users = await db.scalar(select(func.count(User.id))) or 0
        password = settings.seed_admin_password or generate_password(24)
        generated = not settings.seed_admin_password

        db.add(
            User(
                name=settings.seed_admin_name or "Administrator",
                email=email,
                password_hash=hash_password(password),
                role=Role.ADMIN,
                is_active=True,
            )
        )

    print("\n  Tesseract Social Intelligence — administrator created")
    print(f"  email:    {email}")
    if generated:
        print(f"  password: {password}")
        print("  ^ shown once. Store it in your password manager now.")
    else:
        print("  password: (from SEED_ADMIN_PASSWORD)")
    if total_users:
        print(f"  note:     {total_users} other user(s) already exist.")
    print()
    return 0


async def seed() -> int:
    """Seed and dispose in a single event loop.

    Connections are bound to the loop that opened them; tearing the engine down from a
    second `asyncio.run` fails on Windows' proactor transport.
    """
    try:
        return await _seed()
    finally:
        await dispose_engine()


def main() -> None:
    configure_logging()
    raise SystemExit(asyncio.run(seed()))


if __name__ == "__main__":
    main()
