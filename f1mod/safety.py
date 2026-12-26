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
        capture_output=True, text=True, check=False, creationflags=subprocess.CREATE_NO_WINDOW,  # or a window flashes up each time
    ).stdout
    return GAME_PROCESS.lower() in out.lower()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def backup_saves(save_dir: Path | str, backup_root: Path | str, only: list[str] | None = None) -> Path:
    """Copy the save folder's files (or just the names in `only`) into a new timestamped folder,
    and verify each copy."""
    save_dir, backup_root = Path(save_dir), Path(backup_root)
    dest = backup_root / f"SaveGames-{datetime.now():%Y%m%d-%H%M%S-%f}"
    if dest.exists():
        raise FileExistsError(f"{dest} already exists")
    dest.mkdir(parents=True)
    for f in save_dir.iterdir():
        if f.is_file() and (only is None or f.name in only):
            shutil.copy2(f, dest / f.name)
            if _sha256(f) != _sha256(dest / f.name):
                raise OSError(f"backup of {f.name} doesn't match the original")
    return dest


def _move(source: Path, target: Path) -> None:
    """Move a file, checking the copy before the original goes. Never replaces anything."""
    if target.exists():
        raise FileExistsError(f"{target.name} already exists")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, target)
    if _sha256(source) != _sha256(target):
        target.unlink()
        raise OSError(f"the copy of {source.name} doesn't match the original, so nothing was moved")
    source.unlink()


def bin_save(slot: str, save_dir: Path | str, bin_dir: Path | str, check_game: bool = True) -> Path:
    """Take a save out of the game's folder and keep it in our bin, so it can be put back."""
    if check_game and game_running():
        raise GameRunningError("F1 Manager 24 is running. Close the game, then delete the save again.")
    target = Path(bin_dir) / f"{slot}_{datetime.now():%Y%m%d-%H%M%S-%f}.sav"
    _move(Path(save_dir) / f"{slot}.sav", target)
    return target


def binned_saves(bin_dir: Path | str) -> list[dict]:
    """What's in the bin, last deleted first."""
    found = []
    for path in Path(bin_dir).glob("*.sav"):
        slot, _, stamp = path.stem.rpartition("_")
        try:
            found.append({"name": path.name, "slot": slot, "deleted": datetime.strptime(stamp, "%Y%m%d-%H%M%S-%f")})
        except ValueError:
            continue  # not one of ours
    return sorted(found, key=lambda s: s["deleted"], reverse=True)


def restore_save(name: str, save_dir: Path | str, bin_dir: Path | str, check_game: bool = True) -> str:
    """Put a save from the bin back in its slot, unless another save is there now. Returns the slot."""
    if check_game and game_running():
        raise GameRunningError("F1 Manager 24 is running. Close the game, then restore the save again.")
    slot = next((s["slot"] for s in binned_saves(bin_dir) if s["name"] == name), None)
    if slot is None:
        raise ValueError("That save isn't in the bin any more.")
    target = Path(save_dir) / f"{slot}.sav"
    if target.exists():
        raise ValueError(f"There's another {slot} in the game now. Delete that one first, then restore this one.")
    _move(Path(bin_dir) / name, target)
    return slot


def install_save(new_save: Path | str, slot: str, save_dir: Path | str, backup_root: Path | str,
                 check_game: bool = True, whole_folder: bool = True) -> Path:
    """Put a .sav into a slot in the save folder (for example slot="save12").

    Refuses while the game is running, backs up first (the whole folder, or
    just the slot being replaced), and verifies the installed file.
    Returns the backup folder.
    """
    new_save, save_dir = Path(new_save), Path(save_dir)
    if check_game and game_running():
        raise GameRunningError("F1 Manager 24 is running; close it first")
    backup = backup_saves(save_dir, backup_root, None if whole_folder else [f"{slot}.sav"])
    target = save_dir / f"{slot}.sav"
    tmp = target.with_suffix(".sav.f1mod-tmp")
    shutil.copy2(new_save, tmp)
    os.replace(tmp, target)
    if _sha256(target) != _sha256(new_save):
        raise OSError(f"{target.name} doesn't match {new_save.name} after copying")
    return backup
