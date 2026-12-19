"""Unpack an F1 Manager 24 .sav into its SQLite databases.

Read-only: the .sav is never modified.
Usage: python unpack.py <file.sav> [out_dir]
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from f1mod import Save  # noqa: E402


def main() -> None:
    sav = Path(sys.argv[1])
    out_dir = Path(sys.argv[2]) if len(sys.argv) > 2 else sav.parent
    for path in Save.load(sav).export_dbs(out_dir, sav.stem):
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        tables = con.execute("SELECT count(*) FROM sqlite_master WHERE type='table'").fetchone()[0]
        con.close()
        print(f"{path.name}: {path.stat().st_size:,} bytes, {tables} tables")


if __name__ == "__main__":
    main()
