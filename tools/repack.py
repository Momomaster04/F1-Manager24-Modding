"""Repack SQLite databases into an F1 Manager 24 .sav.

Takes the original .sav (for its GVAS header) and the three databases,
and writes a new .sav. The original .sav is never modified, and an
existing output file is never overwritten.

Usage: python repack.py <original.sav> <db1> <db2> <db3> <out.sav>
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from f1mod import Save  # noqa: E402


def main() -> None:
    original, *dbs, out = map(Path, sys.argv[1:])
    if len(dbs) != 3:
        sys.exit(__doc__)
    Save(Save.load(original).header, [db.read_bytes() for db in dbs]).write(out)
    print(f"wrote {out} ({out.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
