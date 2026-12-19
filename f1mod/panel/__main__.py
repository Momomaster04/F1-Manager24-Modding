"""Start the control panel: python -m f1mod.panel [--save-dir DIR] [--label save12="Test save"]"""
import argparse

from ..safety import DEFAULT_SAVE_DIR
from . import DEFAULT_BACKUP_DIR, create_app


def main() -> None:
    parser = argparse.ArgumentParser(description="F1 Manager 24 control panel")
    parser.add_argument("--save-dir", default=str(DEFAULT_SAVE_DIR), help="the game's SaveGames folder")
    parser.add_argument("--backup-dir", default=str(DEFAULT_BACKUP_DIR),
                        help="where a copy of each save is kept before it's changed")
    parser.add_argument("--label", action="append", default=[], metavar="SLOT=TEXT",
                        help='tag a save in the list, e.g. --label save12="Test save"')
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    labels = dict(item.split("=", 1) for item in args.label)
    print(f"Control panel: http://127.0.0.1:{args.port}")
    print(f"  saves:   {args.save_dir}")
    print(f"  backups: {args.backup_dir}")
    create_app(args.save_dir, labels, args.backup_dir).run(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
