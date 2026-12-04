
from pathlib import Path
import sqlite3

folder = Path(__file__).resolve().parent
db_path = folder / "guardian_import_tmp.db"

if not db_path.exists():
    db_path = folder / "guardian.db"

if not db_path.exists():
    print("No database file found.")
    raise SystemExit(1)

print("Checking:", db_path)

with sqlite3.connect(db_path, timeout=10) as conn:
    result = conn.execute("PRAGMA integrity_check").fetchone()
    print("Integrity:", result[0])

    for table in ("employees", "incidents", "medical_history"):
        count = conn.execute(
            f'SELECT COUNT(*) FROM "{table}"'
        ).fetchone()[0]
        print(f"{table}: {count} rows")
