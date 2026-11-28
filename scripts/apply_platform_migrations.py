from __future__ import annotations
import argparse
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations" / "postgres"
LOCK_KEY = (20261128, 2)

def list_migrations() -> list[Path]:
    return sorted(MIGRATIONS_DIR.glob("[0-9][0-9][0-9][0-9]_*.sql"))

def apply_migrations(confirm_backup: bool = False) -> list[str]:
    if not confirm_backup:
        raise RuntimeError("Refusing to modify Neon without explicit backup confirmation.")
    from core.pg_db import connect
    outcomes: list[str] = []
    for migration in list_migrations():
        version = migration.stem
        sql = migration.read_text(encoding="utf-8")
        with connect() as conn:
            conn.execute("SELECT pg_advisory_xact_lock(%s, %s)", LOCK_KEY)
            exists = conn.execute(
                "SELECT to_regclass('public.platform_schema_migrations') AS table_name"
            ).fetchone()
            is_initialized = bool(exists and exists.get("table_name"))
            if is_initialized:
                applied = conn.execute(
                    "SELECT 1 FROM platform_schema_migrations WHERE version=%s",
                    (version,),
                ).fetchone()
                if applied:
                    outcomes.append(f"{version}: already applied")
                    continue
            # Each migration is its own transaction. This avoids partial release
            # state if a later migration fails and keeps reruns idempotent.
            for statement in sql.split(";"):
                statement = statement.strip()
                if statement:
                    conn.execute(statement, prepare=False)
        outcomes.append(f"{version}: applied")
    return outcomes

def main() -> int:
    parser = argparse.ArgumentParser(description="Apply additive AutoTest PostgreSQL platform migrations.")
    parser.add_argument("--apply", action="store_true", help="Actually execute migrations.")
    parser.add_argument("--confirm-backup", action="store_true", help="Confirm a current Neon backup exists.")
    args = parser.parse_args()
    migrations = list_migrations()
    if not migrations:
        print(f"No SQL migrations found in {MIGRATIONS_DIR}")
        return 1
    if not args.apply:
        print("DRY RUN — no database connection opened and no data changed.")
        for migration in migrations:
            print(f"Would inspect/apply: {migration.name}")
        print("After taking and verifying a Neon backup, pass --apply --confirm-backup.")
        return 0
    try:
        for outcome in apply_migrations(confirm_backup=args.confirm_backup):
            print(outcome)
        return 0
    except Exception as exc:
        print(f"Migration failed: {type(exc).__name__}: {exc}")
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
