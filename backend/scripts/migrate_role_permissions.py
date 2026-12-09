#!/usr/bin/env python3
"""Materialise current role permissions into ``role_permissions``.

Run after ``alembic upgrade head`` on an existing database (local, staging,
production). The script audits ``users.group`` and writes the default matrix
for the four fixed roles. A second run only inserts missing ``(role,
permission)`` pairs and does not overwrite edits made on ``/permissions``.

From ``backend/``:

    uv run python scripts/migrate_role_permissions.py --dry-run
    uv run python scripts/migrate_role_permissions.py

In a container:

    docker compose exec backend uv run python scripts/migrate_role_permissions.py
"""

from __future__ import annotations

import argparse
import sys

from sqlmodel import Session, select

from app.core.db import engine
from app.models import User
from app.services.permissions import sync_default_role_permissions


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Перенести права текущих ролей в таблицу role_permissions",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Показать план изменений, ничего не записывая",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Перезаписать все строки дефолтной матрицей из кода",
    )
    parser.add_argument(
        "--actor-email",
        default="",
        help="Email пользователя, чей id записать в updated_by",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    with Session(engine) as session:
        actor: User | None = None
        email = args.actor_email.strip()
        if email:
            actor = session.exec(select(User).where(User.email == email)).first()
            if actor is None:
                print(f"Пользователь {email} не найден", file=sys.stderr)
                return 1
        result = sync_default_role_permissions(
            session,
            force=args.force,
            updated_by=actor,
            dry_run=args.dry_run,
        )
    if result.unknown_groups:
        print(
            "Неизвестные значения users.group: " + ", ".join(result.unknown_groups),
            file=sys.stderr,
        )
        return 1
    mode = "dry-run" if args.dry_run else "записано"
    print(
        f"{mode}: inserted={result.inserted} updated={result.updated} "
        f"skipped={result.skipped}"
    )
    print(f"суперпользователей: {result.superuser_count}")
    for group, count in sorted(result.role_user_counts.items()):
        print(f"  {group}: {count}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
