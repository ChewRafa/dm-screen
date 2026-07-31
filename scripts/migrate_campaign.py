"""
Migrate the DM Screen campaign tables from campaign.db into data/5etools.db.

Copies the 6 user-data tables (users, campaigns, npcs, sessions_tbl, maps,
map_tokens) using their exact DDL, preserves row IDs so foreign keys stay
intact, carries over sqlite_sequence + user_version, then verifies the result.

The source campaign.db is left untouched (acts as a backup).
Idempotent: re-running drops and re-copies the 6 tables cleanly.
"""
import sqlite3
from pathlib import Path

BASE_DIR = Path(__file__).parent.parent
CAMPAIGN_DB = BASE_DIR / "campaign.db"
TARGET_DB = BASE_DIR / "data" / "5etools.db"

# FK-safe copy order (parents before children)
CAMPAIGN_TABLES = ["users", "campaigns", "npcs", "sessions_tbl", "maps", "map_tokens"]


def main():
    if not CAMPAIGN_DB.exists():
        raise SystemExit(f"Source DB not found: {CAMPAIGN_DB}")
    if not TARGET_DB.exists():
        raise SystemExit(f"Target DB not found: {TARGET_DB}")

    src = sqlite3.connect(str(CAMPAIGN_DB))
    dst = sqlite3.connect(str(TARGET_DB))
    dst.execute("PRAGMA foreign_keys=OFF")

    ddl = {
        name: sql
        for name, sql in src.execute(
            "SELECT name, sql FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        )
    }
    missing = [t for t in CAMPAIGN_TABLES if t not in ddl]
    if missing:
        raise SystemExit(f"Tables missing from campaign.db: {missing}")

    try:
        print(f"Migrating {len(CAMPAIGN_TABLES)} tables from {CAMPAIGN_DB} -> {TARGET_DB}")
        for table in CAMPAIGN_TABLES:
            print(f"  recreating {table}")
            dst.execute(f'DROP TABLE IF EXISTS "{table}"')
            dst.execute(ddl[table])

        for table in CAMPAIGN_TABLES:
            cols = [r[1] for r in src.execute(f'PRAGMA table_info("{table}")')]
            col_list = ", ".join(f'"{c}"' for c in cols)
            placeholders = ", ".join("?" for _ in cols)
            rows = src.execute(f'SELECT * FROM "{table}"').fetchall()
            if rows:
                dst.executemany(
                    f'INSERT INTO "{table}" ({col_list}) VALUES ({placeholders})', rows
                )
            print(f"  copied {table}: {len(rows)} rows")

        for name, seq in src.execute(
            "SELECT name, seq FROM sqlite_sequence "
            f"WHERE name IN ({','.join('?' for _ in CAMPAIGN_TABLES)})",
            CAMPAIGN_TABLES,
        ):
            dst.execute(
                "INSERT OR REPLACE INTO sqlite_sequence (name, seq) VALUES (?, ?)", (name, seq)
            )
            print(f"  sqlite_sequence {name} = {seq}")

        user_version = src.execute("PRAGMA user_version").fetchone()[0]
        dst.execute(f"PRAGMA user_version = {user_version}")
        print(f"  user_version = {user_version}")

        dst.commit()
        print("Migration committed.")
    except Exception:
        dst.rollback()
        raise
    finally:
        src.close()

    print("Verifying...")
    # Only flag FKs that involve the campaign tables. The reference tables have
    # pre-existing FK quirks (item_type id 0 / source id 0) written by the ETL
    # with foreign_keys=OFF, so a global check would fail regardless of this script.
    fk = [
        r
        for r in dst.execute("PRAGMA foreign_key_check").fetchall()
        if r[1] in CAMPAIGN_TABLES or r[2] in CAMPAIGN_TABLES
    ]
    if fk:
        raise SystemExit(f"FOREIGN KEY VIOLATIONS: {fk}")
    integrity = dst.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        raise SystemExit(f"INTEGRITY CHECK FAILED: {integrity}")
    print("  foreign_key_check (campaign tables): ok")
    print("  integrity_check: ok")

    for table in CAMPAIGN_TABLES:
        cnt = dst.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        print(f"  {table}: {cnt} rows")
    dst.close()
    print("Done.")


if __name__ == "__main__":
    main()
