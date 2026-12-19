"""Put a .sav into a slot in the game's save folder, safely.

Refuses while the game is running, backs up the whole save folder first,
and verifies the copy.

Usage: python install.py <file.sav> <slot> <backup_dir> [save_dir]
Example: python install.py work/test.sav save12 work/backups
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from f1mod import install_save  # noqa: E402
from f1mod.safety import DEFAULT_SAVE_DIR  # noqa: E402


def main() -> None:
    if len(sys.argv) not in (4, 5):
        sys.exit(__doc__)
    sav, slot, backup_dir = sys.argv[1:4]
    save_dir = Path(sys.argv[4]) if len(sys.argv) == 5 else DEFAULT_SAVE_DIR
    backup = install_save(sav, slot, save_dir, backup_dir)
    print(f"installed {sav} as {slot}.sav (backup in {backup})")


if __name__ == "__main__":
    main()
