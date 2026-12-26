"""Puts our own page inside the game.

The game's menus are web pages (HTML, CSS and JavaScript) and it loads mod files after its own. We add our page
to the end of one menu script, taken from a UI mod that is already installed, and pack it as a mod of our own.
The page asks the control panel for its numbers, so nothing in it goes out of date. Deleting the one file we
install undoes everything.

The game's scripts are never kept in this repository: they are read from the player's own files at install time.
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import struct
from pathlib import Path

from .. import development, projects, queries, rules, workshop
from ..edits import STAT_NAMES
from ..safety import GameRunningError, game_running

PAK_MAGIC, PAK_VERSION, FOOTER = 0x5A6F12E1, 3, 44
HOST_SCRIPT = "js/project/modules/staff/StaffPerformanceRow.js"  # loaded as soon as a career opens
MOD_FILE = "pakchunk99-F1Mod_9_P.pak"  # "_9_P" makes it win over other mods of the same file
MARK = "/* F1Mod page */"
GAME_FOLDER = "F1 Manager 2024"
START_PAGE = "FrontEnd.html"  # the start menu, which is a page of its own
RUNS_SHOWN = 5
# (key in queries.engines, (part type, stat), label, the shown values where the game's score is 0 and 1000)
STATS = [
    ("power", (0, 10), "Power", (80, 100)),
    ("fuel_efficiency", (0, 6), "Fuel efficiency", (50, 100)),
    ("operational_range", (0, 14), "Thermal resistance", (60, 80)),  # what the game's own screen calls it
    ("ers_durability", (1, 15), "ERS durability", None),  # Renault's is on another scale, so no bars to compare
    ("gearbox_durability", (2, 15), "Gearbox durability", None),
]


# ---- what the page shows ----

def engine_page(con: sqlite3.Connection) -> dict:
    """Every manufacturer's engine, who they supply, and their latest development."""
    data = queries.engines(con)
    runs = development.history(con, RUNS_SHOWN)
    names = queries.team_names(con)
    colours = {names[t]: c for t, c in queries.team_colours(con).items() if t in names}
    player = names.get(con.execute("SELECT TeamID FROM Player").fetchone()[0])
    labels = {STAT_NAMES[stat]: label for _, stat, label, _ in STATS}

    def changes(run: dict, maker: str) -> dict[str, float]:
        return {labels[r["label"]]: round(r["after"] - r["before"], 1) for r in run["rows"]
                if r["maker"] == maker and r["label"] in labels and round(r["after"] - r["before"], 1)}

    makers = []
    for m in data["manufacturers"]:
        latest = changes(runs[0], m["name"]) if runs else {}
        stats = []
        for key, _, label, scale in STATS:
            value = m[key]
            bar = None if scale is None or value is None else max(0, min(1, (value - scale[0]) / (scale[1] - scale[0])))
            stats.append({"label": label, "value": None if value is None else round(value, 1), "bar": bar,
                          "change": latest.get(label, 0)})
        stats = [{**s, "section": "Performance" if i < 3 else "Durability"} for i, s in enumerate(stats)]
        if data["season"] >= rules.FIRST_OVERHAUL:
            electric = projects.electric(con, m["id"])
            stats.insert(3, {"label": "Electric power", "value": round(electric / 10, 1), "bar": electric / 1000, "change": 0, "section": "Performance"})
        makers.append({"name": m["name"], "heritage": workshop.maker_heritage(con, m["id"]), "record": workshop.maker_record(con, m["id"]), "colour": colours.get(m["works_team"], "#888888"), "works": m["works_team"],
                       "supplies": [{"name": t, "colour": colours.get(t, "#888888")} for t in [m["works_team"], *m["customers"]]],
                       "yours": player in [m["works_team"], *m["customers"]], "stats": stats})
    return {"team": player, "season": data["season"], "era": rules.describe(*rules.rule(con, data["season"])),
            "makers": makers,
            "runs": [{"date": f"{queries.game_date(r['day']):%d %b %Y}".lstrip("0"),
                      "makers": [changes(r, m["name"]) for m in data["manufacturers"]]} for r in runs]}


# ---- mod files ----

def _text(value: str) -> bytes:
    raw = value.encode() + b"\0"
    return struct.pack("<i", len(raw)) + raw


def build_pak(mount: str, files: list[tuple[str, bytes]]) -> bytes:
    """A mod file, in the plain (not compressed, not encrypted) format that the game's UI mods use."""
    def record(offset: int, data: bytes) -> bytes:
        return struct.pack("<QQQI", offset, len(data), len(data), 0) + hashlib.sha1(data).digest() + bytes(5)

    body, index = b"", _text(mount) + struct.pack("<I", len(files))
    for name, data in files:
        index += _text(name) + record(len(body), data)
        body += record(0, data) + data
    return body + index + struct.pack("<IIQQ", PAK_MAGIC, PAK_VERSION, len(body), len(index)) + hashlib.sha1(index).digest()


def read_pak(path: Path) -> tuple[str, list[tuple[str, bytes]]] | None:
    """A mod file's folder and files, or None if it isn't in the plain format."""
    with path.open("rb") as f:
        size = f.seek(0, 2)
        if size < FOOTER:
            return None
        f.seek(size - FOOTER)
        if struct.unpack("<II", f.read(8)) != (PAK_MAGIC, PAK_VERSION):
            return None
        f.seek(0)
        data = f.read()
    try:
        at = struct.unpack_from("<Q", data, len(data) - FOOTER + 8)[0]

        def text(at: int) -> tuple[str, int]:
            length = struct.unpack_from("<i", data, at)[0]
            return data[at + 4:at + 3 + length].decode(), at + 4 + length

        mount, at = text(at)
        count, at = struct.unpack_from("<I", data, at)[0], at + 4
        files = []
        for _ in range(count):
            name, at = text(at)
            offset, packed, full, method = struct.unpack_from("<QQQI", data, at)
            if method or packed != full:
                return None
            files.append((name, data[offset + 53:offset + 53 + full]))
            at += 53
        return mount, files
    except (struct.error, UnicodeDecodeError):
        return None


def find_host(paks: Path) -> tuple[str, str, bytes, Path]:
    """The menu script our page is added to: (folder, name, contents, the mod it came from)."""
    found = []
    for path in sorted(paks.rglob("*.pak")):
        if path.name == MOD_FILE:
            continue
        mount, files = read_pak(path) or ("", [])
        for name, data in files:
            full = mount + name
            if full.lower().endswith("uigameface/" + HOST_SCRIPT.lower()) and MARK.encode() not in data:
                cut = len(full) - len(HOST_SCRIPT)
                found.append((full[:cut], full[cut:], data, path))
    if not found:
        raise FileNotFoundError("No installed mod contains the driver ratings script (StaffPerformanceRow.js), which "
                                "this page is added to. The mentality mod's UI file has it.")
    return found[-1]


def recorded_start_page(folder: Path) -> str | None:
    """The game's start menu page, if the screen recorder has been given it. It stays on this PC: it isn't ours to share."""
    for path in sorted(folder.glob("*.json"), reverse=True):
        try:
            found = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        text = str(found.get("text")) if isinstance(found, dict) and found.get("file") == START_PAGE else ""
        if "</html>" in text and MARK not in text:  # once installed, the game gives back our version of the page
            return text
    return None


def add_to_page(page: str, script: str) -> str:
    """The page with our script as its last one."""
    before, end, after = page.rpartition("</html>")
    if "</script" in script:
        raise ValueError("the script would end its own tag early")
    return f"{before}<script>\n{MARK}\n{script}\n</script>\n{end}{after}"


def build_mod(paks: Path, record: bool = False, start_page: str | None = None) -> tuple[bytes, Path]:
    """Our mod file, and the installed mod whose script it builds on. The cards on the engine supplier screen go on the
    start menu too if we have its page. `record` adds the screen recorder to both."""
    mount, name, script, source = find_host(paks)
    both = ["cards.js", "recorder.js"] if record else ["cards.js"]
    page = b"\n".join((Path(__file__).parent / n).read_bytes() for n in ["page.js", *both])
    files = [(name, script + b"\n" + MARK.encode() + b"\n" + page)]
    if start_page:
        files.append((START_PAGE, add_to_page(start_page, "\n".join((Path(__file__).parent / n).read_text(encoding="utf-8") for n in both)).encode()))
    return build_pak(mount, files), source


def find_game() -> Path:
    """The game's folder, from Steam's list of libraries."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam = Path(winreg.QueryValueEx(key, "SteamPath")[0])
        libraries = re.findall(r'"path"\s+"([^"]+)"', (steam / "steamapps" / "libraryfolders.vdf").read_text(encoding="utf-8"))
    except (ImportError, OSError):
        libraries = []
    for library in libraries:
        game = Path(library.replace("\\\\", "\\")) / "steamapps" / "common" / GAME_FOLDER
        if game.is_dir():
            return game
    raise FileNotFoundError("Couldn't find the game. Say where it is with --game-dir.")


def mods_folder(game: Path) -> Path:
    return game / "F1Manager24" / "Content" / "Paks" / "~mods"


def install(game: Path, check_game: bool = True, record: bool = False, start_page: str | None = None) -> tuple[Path, Path]:
    """Add our page to the game, or update it. Returns (the file installed, the mod it builds on)."""
    if check_game and game_running():
        raise GameRunningError("F1 Manager 24 is running; close it first")
    data, source = build_mod(mods_folder(game).parent, record, start_page)
    target = mods_folder(game) / MOD_FILE
    target.parent.mkdir(exist_ok=True)
    part = target.with_suffix(".tmp")
    part.write_bytes(data)
    part.replace(target)
    return target, source


def remove(game: Path, check_game: bool = True) -> bool:
    """Take our page out of the game. Returns whether it was there."""
    if check_game and game_running():
        raise GameRunningError("F1 Manager 24 is running; close it first")
    target = mods_folder(game) / MOD_FILE
    if not target.exists():
        return False
    target.unlink()
    return True
