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

from .. import lineup, preseason, projects
from ..safety import GameRunningError, game_running
from ..savefile import Save
from ..transfers import no_race_weekend
from .livetest import LiveTests

MOST_WAITING = 50
TEST_FILE = "preseason-test.json"


class Choices:
    """The choices waiting for the game to close, kept in a file so a restart doesn't lose them."""

    def __init__(self, path: Path | str):
        self.path, self.lock = Path(path), threading.RLock()
        self.tests = LiveTests(self.path.with_name(TEST_FILE))
        self.not_yet: dict[str, int] = {}  # saves from before the end of a test that has been run already
        self.mid_weekend: dict[str, int] = {}  # saves made during a race weekend: left alone until the game writes them again

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            data = {}
        except ValueError:  # damaged: keep it to look at, and start again
            os.replace(self.path, self.path.with_suffix(".damaged"))
            data = {}
        return {"careers": {}, "problems": {}, "seen": {}, "met": [], "secret": {}, **data, "new": {"prices": {}, "name": "", "plan": None, "years": None, **data.get("new", {})}}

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
        about = {projects.START: ("target", "part"), projects.REDIRECT: ("part", "stat"), projects.RULE: ("season",), projects.ANNOUNCE: ("season",), projects.CANCEL: ("project",), projects.SUPPLY: ("team",), projects.MOVE: ("move",), projects.CARS: ("season",), projects.BALLOT: ("season",), projects.CALENDAR: ("season",), projects.TEST: ("season",)}.get(choice["kind"], ())
        same = lambda c: c["kind"] == choice["kind"] and all(c[k] == choice[k] for k in about)
        with self.lock:
            data = self._load()
            waiting = [c for c in data["careers"].get(career, []) if not same(c)]
            if len(waiting) >= MOST_WAITING:
                raise ValueError("too many choices are waiting already")
            data["careers"][career] = [*waiting, {**choice, "id": secrets.token_hex(4)}]
            data["problems"].pop(career, None)
            self._save(data)

    def discard(self, career: str, *kinds: str) -> None:
        """Forget every waiting choice of these kinds."""
        self.remove(career, {c["id"] for c in self.waiting(career) if c["kind"] in kinds})

    # ---- a career that hasn't started yet ----

    def new_career(self) -> dict:
        """The prices, engine name and engine plan for the next new career."""
        with self.lock:
            return self._load()["new"]

    def set_new_career(self, **parts) -> None:
        with self.lock:
            data = self._load()
            data["new"] = {**data["new"], **parts}
            self._save(data)

    def plan_engine(self, wanted: bool, partner: str | None, saves: list[dict]) -> None:
        """Note that the next new career builds its own engine, or that it doesn't. Careers that exist already aren't new."""
        self.set_new_career(plan={"partner": partner, "at": time.time(), "known": sorted({s["career"] for s in saves})} if wanted else None)

    def meet(self, saves: list[dict], save_dir: Path) -> None:
        """If the career being played has just started, what was chosen for a new career becomes its first choices."""
        if not saves:
            return
        career = saves[0]["career"]
        with self.lock:
            data = self._load()
            if career in data["met"]:
                return
            with Save.load(save_dir / f"{saves[0]['slot']}.sav").read() as con:
                new, day = projects.unseen(con), projects._today(con)
                first = []
                if new and data["new"]["prices"]:
                    first.append({"kind": projects.PRICES, "values": data["new"]["prices"]})
                plan = data["new"]["plan"]
                planned = bool(new and plan and career not in plan["known"] and saves[0]["mtime"] > plan["at"])
                if planned:
                    first.append({"kind": projects.PROGRAMME, "partner": plan["partner"], "name": data["new"]["name"]})
                if new and data["new"]["years"]:
                    first.append({"kind": projects.DEAL, "years": data["new"]["years"], "season": lineup.START})
                first = [{"day": day, **c, "id": secrets.token_hex(4), "label": projects.describe(con, c)} for c in first]
            data["met"].append(career)
            data["careers"][career] = first + data["careers"].get(career, [])
            if planned:
                data["new"] = {**data["new"], "plan": None, "name": ""}
            if new:
                data["new"]["years"] = None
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

    def secrecy(self, career: str) -> str:
        """How long the other cars stay secret in this career. It's only about what's shown, so it never goes in the save."""
        with self.lock:
            return self._load()["secret"].get(career, "race")

    def set_secrecy(self, career: str, mode: str) -> None:
        if mode not in preseason.SECRECY:
            raise ValueError("that isn't how long the other cars can stay secret")
        with self.lock:
            data = self._load()
            data["secret"][career] = mode
            self._save(data)

    def mark_seen(self, slot: str, mtime_ns: int) -> None:
        """This version of a save needs nothing more. Used after our own edits, so an undo isn't redone at once."""
        with self.lock:
            data = self._load()
            data["seen"][slot] = mtime_ns
            self._save(data)


def note_test(choices: Choices, path: Path, career: str) -> dict | None:
    """The preseason test of the career being played, if it has been run and isn't in the save yet.

    The player can run it until the first race is over. After that the team has to have done it, with the player's plan or
    from wherever the player had got to. A test that's in the save, or from another season, is forgotten."""
    tests = choices.tests
    with choices.lock, tests.lock:
        when = path.stat().st_mtime_ns
        if tests.looked.get(career) == when:
            return tests.result(career)
        save = Save.load(path)
        with save.read() as con:
            season, now, late = projects._season(con), preseason.state(con), preseason.too_late(con)
        entry = tests.entry(career)
        if entry and (entry["season"] != season or now in ("done", "none")):
            tests.forget(career)
        if late and not tests.result(career):
            if tests.going(career):
                tests.finish(career)
            else:
                with Save(save.header, list(save.dbs)).edit() as con:
                    waiting = [c for c in choices.waiting(career) if c["kind"] == projects.TEST]
                    if waiting:
                        projects.apply_choices(con, waiting)
                    result = preseason.run(con)
                tests.keep(career, result)
        tests.looked[career] = when
        return tests.result(career)


def preview(save: Save, waiting: list[dict], also: Callable | None = None) -> dict:
    """The engine projects as they'll be once the waiting choices are in. Works on a copy. `also` can look at that copy too."""
    also = also or (lambda con: None)
    if not waiting:
        with save.read() as con:
            return {**projects.view(con), "waiting": [], "problems": [], "also": also(con)}
    copy = Save(save.header, list(save.dbs))
    with copy.edit() as con:
        before = {p["ProjectID"] for p in projects._rows(con)}
        _, problems = projects.apply_choices(con, waiting)
        data = {**projects.view(con), "also": also(con)}
    for target in data["targets"]:
        for part in target["parts"]:
            if part["project"] and part["project"]["id"] not in before:
                part["project"]["waiting"] = next((c["id"] for c in waiting if c["kind"] == projects.START and (c["target"], c["part"]) == (target["key"], part["part"])), True)
    return {**data, "waiting": [{"id": c["id"], "label": c["label"], "kind": c["kind"]} for c in waiting], "problems": problems}


def run_once(choices: Choices, save_dir: Path, backup_dir: Path, saves: list[dict], apply_changes: Callable, archive=None,
             check_game: bool = True, settle: float = 10) -> list[str]:
    """Bring saves up to date if the game is closed. `saves` is newest first. Returns the slots that changed."""
    choices.meet(saves, save_dir)
    test = note_test(choices, save_dir / f"{saves[0]['slot']}.sav", saves[0]["career"]) if saves and time.time() - saves[0]["mtime"] >= settle else None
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
        mine = test if slot == saves[0]["slot"] else None  # a test the player ran, maybe long after the save was last looked at
        if (not waiting and choices.seen(slot) == stat.st_mtime_ns and (not mine or choices.not_yet.get(slot) == stat.st_mtime_ns)) or time.time() - stat.st_mtime < settle:
            continue
        if check_game and game_running():
            break
        if choices.mid_weekend.get(slot) == stat.st_mtime_ns:
            continue
        with Save.load(path).read() as con:
            storing = preseason.due(con) and (mine is not None or preseason.too_late(con))
            if mine and not storing:
                choices.not_yet[slot] = stat.st_mtime_ns
            if not waiting and not projects.due(con) and not storing:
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
                    groups.append({"heading": "Your choices", "changes": done})
            if storing:
                groups += preseason.carry_out(con, mine)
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
