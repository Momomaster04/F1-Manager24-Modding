"""Carries out what the player chose inside the game, once the game is closed.

The game keeps its save in memory while it runs, so a change made then would be lost. Choices wait in a small file
instead. When the game has closed, they go into that career's newest save, along with everything the races since then
have earned: projects that finish, upgrades for customers and what the rivals do.

A save is only touched if it's the newest of a career with choices waiting, or the newest save of all in a career that
uses engine projects (every career that hasn't reached 2026 does). Each save is backed up first and the change is listed on the Changes page, like any edit.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
from contextlib import nullcontext
from pathlib import Path
from typing import Callable

from .. import projects
from ..safety import GameRunningError, game_running
from ..savefile import Save
from ..transfers import no_race_weekend

MOST_WAITING = 50


class Choices:
    """The choices waiting for the game to close, kept in a file so a restart doesn't lose them."""

    def __init__(self, path: Path | str):
        self.path, self.lock = Path(path), threading.RLock()
        self.mid_weekend: dict[str, int] = {}  # saves made during a race weekend: left alone until the game writes them again

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except ValueError:  # damaged: keep it to look at, and start again
            os.replace(self.path, self.path.with_suffix(".damaged"))
            data = {}
        return {"careers": {}, "problems": {}, "seen": {}, **data}

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def waiting(self, career: str) -> list[dict]:
        with self.lock:
            return self._load()["careers"].get(career, [])

    def problems(self, career: str) -> list[str]:
        with self.lock:
            return self._load()["problems"].get(career, [])

    def careers(self) -> list[str]:
        with self.lock:
            return [c for c, waiting in self._load()["careers"].items() if waiting]

    def add(self, career: str, choice: dict) -> None:
        """Add a choice. A new one about the same thing replaces the old one."""
        about = {projects.START: ("target", "part"), projects.REDIRECT: ("part", "stat"), projects.RULE: ("season",), projects.ANNOUNCE: ("season",), projects.CANCEL: ("project",)}.get(choice["kind"], ())
        same = lambda c: c["kind"] == choice["kind"] and all(c[k] == choice[k] for k in about)
        with self.lock:
            data = self._load()
            waiting = [c for c in data["careers"].get(career, []) if not same(c)]
            if len(waiting) >= MOST_WAITING:
                raise ValueError("too many choices are waiting already")
            data["careers"][career] = [*waiting, {**choice, "id": secrets.token_hex(4)}]
            data["problems"].pop(career, None)
            self._save(data)

    def restore(self, career: str, waiting: list[dict]) -> None:
        with self.lock:
            data = self._load()
            data["careers"][career] = waiting
            self._save(data)

    def remove(self, career: str, ids: set[str], problems: list[str] | None = None) -> None:
        with self.lock:
            data = self._load()
            data["careers"][career] = [c for c in data["careers"].get(career, []) if c["id"] not in ids]
            if problems is not None:
                data["problems"][career] = problems
            self._save(data)

    def seen(self, slot: str) -> int | None:
        with self.lock:
            return self._load()["seen"].get(slot)

    def mark_seen(self, slot: str, mtime_ns: int) -> None:
        """This version of a save needs nothing more. Used after our own edits, so an undo isn't redone at once."""
        with self.lock:
            data = self._load()
            data["seen"][slot] = mtime_ns
            self._save(data)


def preview(save: Save, waiting: list[dict]) -> dict:
    """The engine projects as they'll be once the waiting choices are in. Works on a copy."""
    if not waiting:
        with save.read() as con:
            return {**projects.view(con), "waiting": [], "problems": []}
    copy = Save(save.header, list(save.dbs))
    with copy.edit() as con:
        before = {p["ProjectID"] for p in projects._rows(con)}
        _, problems = projects.apply_choices(con, waiting)
        data = projects.view(con)
    for target in data["targets"]:
        for part in target["parts"]:
            if part["project"] and part["project"]["id"] not in before:
                part["project"]["waiting"] = next((c["id"] for c in waiting if c["kind"] == projects.START and (c["target"], c["part"]) == (target["key"], part["part"])), True)
    return {**data, "waiting": [{"id": c["id"], "label": c["label"]} for c in waiting], "problems": problems}


def run_once(choices: Choices, save_dir: Path, backup_dir: Path, saves: list[dict], apply_changes: Callable, archive=None,
             check_game: bool = True, settle: float = 10) -> list[str]:
    """Bring saves up to date if the game is closed. `saves` is newest first. Returns the slots that changed."""
    targets = {}
    for career in choices.careers():
        newest = next((s for s in saves if s["career"] == career), None)
        if newest:
            targets[newest["slot"]] = newest
    if saves:
        targets.setdefault(saves[0]["slot"], saves[0])
    changed = []
    for slot, info in targets.items():
        path, waiting = save_dir / f"{slot}.sav", choices.waiting(info["career"])
        stat = path.stat()
        if (not waiting and choices.seen(slot) == stat.st_mtime_ns) or time.time() - stat.st_mtime < settle:
            continue
        if check_game and game_running():
            break
        if choices.mid_weekend.get(slot) == stat.st_mtime_ns:
            continue
        with Save.load(path).read() as con:
            if not waiting and not projects.due(con):
                choices.mark_seen(slot, stat.st_mtime_ns)
                continue
            try:
                no_race_weekend(con)
            except ValueError:
                choices.mid_weekend[slot] = stat.st_mtime_ns
                continue
        problems: list[str] = []

        def change(con):
            groups = []
            if waiting:
                done, failed = projects.apply_choices(con, waiting)
                problems.extend(failed)
                if done:
                    groups.append({"heading": "Your choices in the game", "changes": done})
            return groups + projects.advance(con, secrets.randbelow(2**31))

        try:
            with archive.lock if archive else nullcontext():
                result = apply_changes(save_dir, slot, backup_dir, change, check_game)
                if archive and result["diffs"]:
                    archive.record_edit(slot, result["game_date"], result["summary"] or [{"heading": "Engine projects", "changes": ["Moved on to the latest race"]}],
                                        result["changes"])
        except GameRunningError:
            break
        choices.remove(info["career"], {c["id"] for c in waiting}, problems)
        choices.mark_seen(slot, path.stat().st_mtime_ns)
        if result["diffs"]:
            changed.append(slot)
            print(f"Engine projects: {slot} brought up to date")
    return changed


def watch(run: Callable[[], object], stop: threading.Event, every: float = 10) -> None:
    last = None
    while not stop.is_set():
        try:
            run()
            last = None
        except Exception as e:  # try again next time round, but say it only once
            if str(e) != last:
                last = str(e)
                print(f"Couldn't bring the engine projects up to date yet: {e}")
        stop.wait(every)
