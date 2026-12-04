
from pathlib import Path
import sqlite3
import pandas as pd

DB_DIR = Path(__file__).resolve().parent
DB_PATH = DB_DIR / "guardian.db"
TEMP_DB = DB_DIR / "guardian_import_tmp.db"

FILES = {
    "employees": DB_DIR / "employees.xlsx",
    "incidents": DB_DIR / "incidents.xlsx",
    "medical_history": DB_DIR / "medical_history.xlsx",
}


def normalize_column(name):
    return (
        str(name).strip().lower()
        .replace(" ", "_")
        .replace("-", "_")
    )


def make_sqlite_compatible(df):
    # Normalize column names.
    df.columns = [normalize_column(c) for c in df.columns]

    # Convert Excel dates and other values into SQLite-compatible values.
    df = df.astype(object).where(pd.notna(df), None)

    for column in df.columns:
        df[column] = df[column].map(
            lambda value: (
                value.isoformat(sep=" ")
                if isinstance(value, pd.Timestamp)
                else value.item()
                if hasattr(value, "item")
                and callable(value.item)
                else value
            )
        )

    return df


def main():
    for name, path in FILES.items():
        if not path.exists():
            raise FileNotFoundError(
                f"Missing {name} Excel file: {path}"
            )

    # Remove only an old temporary database, if present.
    if TEMP_DB.exists():
        TEMP_DB.unlink()

    try:
        # The connection closes before cleanup or replacement.
        with sqlite3.connect(TEMP_DB) as connection:
            for table_name, excel_path in FILES.items():
                df = pd.read_excel(excel_path)
                df = make_sqlite_compatible(df)

                df.to_sql(
                    table_name,
                    connection,
                    if_exists="fail",
                    index=False,
                )

                print(
                    f"Imported {len(df)} rows into "
                    f"'{table_name}'"
                )
                print("Columns:", list(df.columns))

        # Publish the completed database only after all imports succeed.
        if DB_PATH.exists():
            DB_PATH.unlink()

        TEMP_DB.replace(DB_PATH)

        print("\nDatabase created successfully!")
        print(f"Location: {DB_PATH}")

    except Exception:
        # The connection has closed before this cleanup runs.
        if TEMP_DB.exists():
            try:
                TEMP_DB.unlink()
            except PermissionError:
                print(
                    "Could not remove temporary database. "
                    "Close any program using it and remove "
                    "guardian_import_tmp.db manually."
                )
        raise


if __name__ == "__main__":
    main()
