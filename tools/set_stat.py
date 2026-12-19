"""Set one part-design stat in an unpacked save database.

Edits the database in place, so run it on a copy.
Stat numbers are from Parts_Enum_Stats (10 = Power, see docs/db-map.md).

Usage: python set_stat.py <db.sqlite> <design_id> <stat> <unit_value> <value>
"""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from f1mod.edits import set_part_stat  # noqa: E402


def main() -> None:
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    db, design_id, stat, unit_value, value = sys.argv[1:]
    con = sqlite3.connect(db)
    with con:
        before = set_part_stat(con, int(design_id), int(stat), float(unit_value), float(value))
    con.close()
    print(f"design {design_id} stat {stat}: UnitValue {before[0]} -> {unit_value}, Value {before[1]} -> {value}")


if __name__ == "__main__":
    main()
