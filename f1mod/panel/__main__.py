"""Start the control panel: python -m f1mod.panel [--save-dir DIR] [--label save12="Test save"]"""
import argparse
import threading
from pathlib import Path

from ..safety import DEFAULT_SAVE_DIR
from ..archive import Archive, watch
from . import (CHOICES_FILE, DEFAULT_ARCHIVE, DEFAULT_ARCHIVE_BACKUPS, DEFAULT_BACKUP_DIR, NOT_CAREERS, apply_changes, autopilot, create_app,
               list_saves)


def main() -> None:
    parser = argparse.ArgumentParser(description="F1 Manager 24 control panel")
    parser.add_argument("--save-dir", default=str(DEFAULT_SAVE_DIR), help="the game's SaveGames folder")
    parser.add_argument("--backup-dir", default=str(DEFAULT_BACKUP_DIR),
                        help="where a copy of each save is kept before it's changed")
    parser.add_argument("--results-file", default=str(DEFAULT_ARCHIVE),
                        help="where results are kept for good, since the game deletes old ones")
    parser.add_argument("--results-backup-dir",
                        help="where the results file is backed up every day, for example on another drive "
                             "(default: a results-backups folder next to it)")
    parser.add_argument("--label", action="append", default=[], metavar="SLOT=TEXT",
                        help='tag a save in the list, e.g. --label save12="Test save"')
    parser.add_argument("--port", type=int, default=5000)
    args = parser.parse_args()
    labels = dict(item.split("=", 1) for item in args.label)
    print(f"Control panel: http://127.0.0.1:{args.port}")
    print(f"  saves:   {args.save_dir}")
    print(f"  backups: {args.backup_dir}")
    print(f"  results: {args.results_file}")
    default = DEFAULT_ARCHIVE_BACKUPS if args.results_file == str(DEFAULT_ARCHIVE) else \
        Path(args.results_file).with_name(Path(args.results_file).stem + "-backups")
    archive = Archive(args.results_file, args.results_backup_dir or default)
    print(f"  results backups: {archive.backup_dir}")
    restored = archive.restore_if_needed()
    if restored:
        print(f"  {restored}")
    threading.Thread(target=watch, args=(archive, Path(args.save_dir), NOT_CAREERS, threading.Event()), daemon=True).start()
    save_dir, backup_dir, summaries = Path(args.save_dir), Path(args.backup_dir), {}
    choices = autopilot.Choices(backup_dir.parent / CHOICES_FILE)
    threading.Thread(target=autopilot.watch, daemon=True, args=(
        lambda: autopilot.run_once(choices, save_dir, backup_dir, list_saves(save_dir, summaries)[0], apply_changes, archive), threading.Event())).start()
    create_app(args.save_dir, labels, args.backup_dir, archive=archive, notice=restored, choices=choices).run(host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
