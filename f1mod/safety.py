"""Guard rails for anything that touches the game's save folder."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

GAME_PROCESS = "F1Manager24.exe"
DEFAULT_SAVE_DIR = Path(os.environ.get("LOCALAPPDATA", "")) / "F1Manager24" / "Saved" / "SaveGames"


class GameRunningError(RuntimeError):
    pass


def game_running() -> bool:
    """True if F1 Manager 24 is running. Always False off Windows."""
    if sys.platform != "win32":
        return False
    out = subprocess.run(
        ["tasklist", "/FI", f"IMAGENAME eq {GAME_PROCESS}", "/NH"],
        capture_output=True, text=True, check=False,
    ).stdout
    return GAME_PROCESS.lower() in out.lower()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backup_saves(save_dir: Path | str, backup_root: Path | str) -> Path:
    """Copy every file in the save folder into a new timestamped folder, and verify each copy."""
    save_dir, backup_root = Path(save_dir), Path(backup_root)
    dest = backup_root / f"SaveGames-{datetime.now():%Y%m%d-%H%M%S}"
    if dest.exists():
        raise FileExistsError(f"{dest} already exists")
    dest.mkdir(parents=True)
    for f in save_dir.iterdir():
        if f.is_file():
            shutil.copy2(f, dest / f.name)
            if _sha256(f) != _sha256(dest / f.name):
                raise OSError(f"backup of {f.name} doesn't match the original")
    return dest


def install_save(new_save: Path | str, slot: str, save_dir: Path | str, backup_root: Path | str,
                 check_game: bool = True) -> Path:
    """Put a .sav into a slot in the save folder (for example slot="save12").

    Refuses while the game is running, backs up the whole folder first,
    and verifies the installed file. Returns the backup folder.
    """
    new_save, save_dir = Path(new_save), Path(save_dir)
    if check_game and game_running():
        raise GameRunningError("F1 Manager 24 is running; close it first")
    backup = backup_saves(save_dir, backup_root)
    target = save_dir / f"{slot}.sav"
    tmp = target.with_suffix(".sav.f1mod-tmp")
    shutil.copy2(new_save, tmp)
    os.replace(tmp, target)
    if _sha256(target) != _sha256(new_save):
        raise OSError(f"{target.name} doesn't match {new_save.name} after copying")
    return backup
