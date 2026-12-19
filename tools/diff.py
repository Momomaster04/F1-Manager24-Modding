"""Show what changed between two saves' live career databases.

Read-only. Usage: python diff.py <before.sav> <after.sav>
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from f1mod import Save, diff_databases, format_diff  # noqa: E402


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    before, after = Save.load(sys.argv[1]), Save.load(sys.argv[2])
    with before.read() as a, after.read() as b:
        print(format_diff(diff_databases(a, b)))
    for i in (2, 3):
        if before.dbs[i - 1] != after.dbs[i - 1]:
            print(f"Note: snapshot database {i} also differs.")


if __name__ == "__main__":
    main()
