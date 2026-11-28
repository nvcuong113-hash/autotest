from __future__ import annotations
import argparse
from pathlib import Path

MIGRATION = Path(__file__).resolve().parents[1] / "migrations" / "postgres" / "0001_multi_system_platform.sql"
LOCK_KEY = (20261128, 2)

def apply_migration(confirm_backup: bool = False) -> str:
    if not confirm_backup:
        raise RuntimeError("Refusing to modify Neon without explicit backup confirmation.")
    from core.pg_db import connect
    sql = MIGRATION.read_text(encoding="utf-8")
    with connect() as conn:
        conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", LOCK_KEY)
        exists = conn.execute(
            "SELECT to_regclass('public.platform_schema_migrations') AS table_name"
        ).fetchone()
        if exists and exists.get("table_name"):
            applied = conn.execute(
                "SELECT 1 FROM platform_schema_migrations WHERE version=%s",
                ("0001_multi_system_platform",),
            ).fetchone()
            if applied:
                return "Migration 0001_multi_system_platform already applied; no change made."
        # Execute statements individually so psycopg does not send a multi-command
        # string through the extended/prepared statement protocol.
        for statement in sql.split(";"):
            statement = statement.strip()
            if statement:
                conn.execute(statement, prepare=False)
    return "Migration 0001_multi_system_platform applied successfully."

def main() -> int:
    parser = argparse.ArgumentParser(description="Apply the additive AutoTest platform PostgreSQL migration.")
    parser.add_argument("--apply", action="store_true", help="Actually execute the migration.")
    parser.add_argument("--confirm-backup", action="store_true", help="Confirm a current Neon backup exists.")
    args = parser.parse_args()
    if not args.apply:
        print(f"DRY RUN: migration is ready at {MIGRATION}")
        print("No database connection was opened and no data was changed.")
        print("To apply after taking a Neon backup, pass --apply --confirm-backup.")
        return 0
    try:
        print(apply_migration(confirm_backup=args.confirm_backup))
        return 0
    except Exception as exc:
        print(f"Migration failed: {type(exc).__name__}: {exc}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
