"""Our own permanent copy of results, because the game deletes them.

The game drops practice, qualifying and car part designs when a season ends, and other results after five
seasons. It never keeps old engine stats at all, so those are recorded each time they are seen to change.
Each save slot is recorded from the season it was in when first seen. This only ever reads the saves;
the copies go in a separate SQLite file.

How careers are kept apart: the game gives every career a random seed, so a new career saved over an old slot
is noticed straight away and the old records are put aside. A weekend is stored under the race's ID plus a
fingerprint of its finishing order. Slots only list which weekends are theirs. So two saves of one career share
their weekends, and a race that is run again gets a new fingerprint and replaces the old one for that slot.
"""
from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
import time
from contextlib import contextmanager
from datetime import date
from pathlib import Path
from typing import Iterator

from .history import final_standings
from .queries import career_id, player_team
from .results import live_seasons, standings, weekends
from .rnd import car_snapshot, engine_steps
from .savefile import Save

SCHEMA = """
CREATE TABLE IF NOT EXISTS Slots (Slot TEXT PRIMARY KEY, StartSeason INTEGER, Career TEXT);
CREATE TABLE IF NOT EXISTS Weekends (RaceID INTEGER, Fingerprint TEXT, Data TEXT, PRIMARY KEY (RaceID, Fingerprint));
CREATE TABLE IF NOT EXISTS SlotWeekends (Slot TEXT, RaceID INTEGER, Fingerprint TEXT, Season INTEGER, Date TEXT,
    PRIMARY KEY (Slot, RaceID));
CREATE TABLE IF NOT EXISTS SlotSeasons (Slot TEXT, Season INTEGER, Final INTEGER, Data TEXT, PRIMARY KEY (Slot, Season));
CREATE TABLE IF NOT EXISTS SlotCars (Slot TEXT, Season INTEGER, Data TEXT, PRIMARY KEY (Slot, Season));
CREATE TABLE IF NOT EXISTS SlotEngines (StepID INTEGER PRIMARY KEY, Slot TEXT, Date TEXT, RunID INTEGER, Data TEXT,
    Season INTEGER);
"""
TABLES = ("Slots", "SlotWeekends", "SlotSeasons", "SlotCars", "SlotEngines")
SETTLE_SECONDS = 10  # leave a file alone until the game has clearly finished writing it


def fingerprint(con: sqlite3.Connection, race_id: int) -> str:
    """A short code for one race's finishing order. Two different runs of a race get different codes."""
    rows = con.execute("SELECT FinishingPos, DriverID, StartingPos FROM Races_Results WHERE RaceID = ? "
                       "ORDER BY FinishingPos", (race_id,)).fetchall()
    return hashlib.sha256(repr([tuple(map(int, r)) for r in rows]).encode()).hexdigest()[:16]


class Archive:
    def __init__(self, path: Path | str):
        self.path = Path(path)
        self.lock = threading.RLock()  # the panel and the folder watcher both use this file
        self._seen: dict[str, int] = {}

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        """The results file, saved as a whole when the block ends, or not at all if something fails."""
        with self.lock:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = sqlite3.connect(self.path)
            try:
                db.executescript(SCHEMA)
                if "Career" not in [c[1] for c in db.execute("PRAGMA table_info(Slots)")]:  # filled in at the next capture
                    db.execute("ALTER TABLE Slots ADD COLUMN Career TEXT")
                if "Season" not in [c[1] for c in db.execute("PRAGMA table_info(SlotEngines)")]:  # files from 26 Dec 2026
                    db.execute("ALTER TABLE SlotEngines ADD COLUMN Season INTEGER")
                    db.execute("UPDATE SlotEngines SET Season = CAST(SUBSTR(Date, 1, 4) AS INTEGER)")
                    db.commit()
                with db:
                    yield db
            finally:
                db.close()

    def capture(self, slot: str, con: sqlite3.Connection) -> None:
        """Copy anything new in this save into the archive."""
        today, current = con.execute("SELECT DATE('1899-12-30', '+' || Day || ' days'), CurrentSeason "
                                     "FROM Player_State").fetchone()
        seasons = live_seasons(con)
        prints = {race: fingerprint(con, race) for (race,) in con.execute(
            "SELECT DISTINCT RaceID FROM Races_Results WHERE Season >= ?", (seasons[0],))}
        with self._open() as db:
            start = self._start(db, slot, career_id(con), current, today, prints)
            for season in seasons:
                if season < start:
                    continue
                for w in weekends(con, season):
                    if w["id"] in prints:
                        self._keep_weekend(db, slot, season, w, prints[w["id"]])
                done = db.execute("SELECT Final FROM SlotSeasons WHERE Slot = ? AND Season = ?", (slot, season)).fetchone()
                if season == current or not done or not done[0]:
                    data = {**standings(con, season), "player_team": player_team(con, season),
                            "history": final_standings(con, season)}
                    db.execute("INSERT OR REPLACE INTO SlotSeasons VALUES (?, ?, ?, ?)",
                               (slot, season, int(season < current), json.dumps(data)))
            self._keep_cars(db, slot, con)
            self._keep_engines(db, slot, con)

    @staticmethod
    def _keep_cars(db: sqlite3.Connection, slot: str, con: sqlite3.Connection) -> None:
        """This season's finished car parts. Once the season is over they are never touched again."""
        new = car_snapshot(con)
        row = db.execute("SELECT Data FROM SlotCars WHERE Slot = ? AND Season = ?", (slot, new["season"])).fetchone()
        old = json.loads(row[0]) if row else {"today": 0, "designs": []}
        have, had = ({d["design"] for d in s["designs"]} for s in (new, old))
        if not have or (have < had and new["today"] >= old["today"]):
            return  # the game has started clearing this season's designs: keep the fuller copy
        db.execute("INSERT OR REPLACE INTO SlotCars VALUES (?, ?, ?)", (slot, new["season"], json.dumps(new)))

    @staticmethod
    def _keep_engines(db: sqlite3.Connection, slot: str, con: sqlite3.Connection) -> None:
        """Add a step for every engine change since the last one recorded."""
        last = db.execute("SELECT Data, Season FROM SlotEngines WHERE Slot = ? ORDER BY StepID DESC LIMIT 1", (slot,)).fetchone()
        run = db.execute("SELECT MAX(RunID) FROM SlotEngines WHERE Slot = ?", (slot,)).fetchone()[0]
        db.executemany("INSERT INTO SlotEngines (Slot, Date, Season, RunID, Data) VALUES (?, ?, ?, ?, ?)",
                       [(slot, s["date"], s["season"], s["run"], json.dumps(s["makers"]))
                        for s in engine_steps(con, *((json.loads(last[0]), run or 0, last[1]) if last else ()))])

    def _start(self, db: sqlite3.Connection, slot: str, career: str, current: int, today: str,
               prints: dict[int, str]) -> int:
        """Match the slot's records to what the save now holds, and return the season recording began."""
        known = db.execute("SELECT StartSeason, Career FROM Slots WHERE Slot = ?", (slot,)).fetchone()
        if known and self._is_other(db, slot, known[1], career, current, prints):
            # Another career, or another version of this one, has been saved over the slot: put the old records aside
            code = db.execute("SELECT Fingerprint FROM SlotWeekends WHERE Slot = ? ORDER BY RaceID", (slot,)).fetchone()
            aside = f"{slot}#{known[1] or ''}#{code[0] if code else ''}"
            for table in TABLES:
                db.execute(f"DELETE FROM {table} WHERE Slot = ?", (aside,))
                db.execute(f"UPDATE {table} SET Slot = ? WHERE Slot = ?", (aside, slot))
            known = None
        if known:
            start = min(known[0], current)
            # The player may have loaded an earlier save: forget anything that hasn't happened yet
            db.execute("DELETE FROM SlotWeekends WHERE Slot = ? AND Date > ?", (slot, today))
            db.execute("DELETE FROM SlotSeasons WHERE Slot = ? AND Season > ?", (slot, current))
            db.execute("DELETE FROM SlotCars WHERE Slot = ? AND Season > ?", (slot, current))
            db.execute("DELETE FROM SlotEngines WHERE Slot = ? AND (Date > ? OR Season > ?)", (slot, today, current))
            for race, code in db.execute("SELECT RaceID, Fingerprint FROM SlotWeekends WHERE Slot = ?", (slot,)).fetchall():
                if prints.get(race, code) != code:  # run again with a different result
                    db.execute("DELETE FROM SlotWeekends WHERE Slot = ? AND RaceID = ?", (slot, race))
        else:
            start = self._adopt(db, slot, career, current, today, prints) or current
        db.execute("INSERT OR REPLACE INTO Slots (Slot, StartSeason, Career) VALUES (?, ?, ?)", (slot, start, career))
        return start

    @staticmethod
    def _is_other(db: sqlite3.Connection, slot: str, before: str | None, career: str, current: int,
                  prints: dict[int, str]) -> bool:
        """Whether the slot now holds something the records don't belong to."""
        if before and before != career:
            return True
        # The same career, but it may have gone another way: then none of its past races match. Races of the
        # season in progress don't count, because running one again is normal.
        same = [prints[race] == code for race, code, season in db.execute(
            "SELECT RaceID, Fingerprint, Season FROM SlotWeekends WHERE Slot = ?", (slot,))
            if race in prints and (season < current or not before)]
        return bool(same) and not any(same)

    @staticmethod
    def _adopt(db: sqlite3.Connection, slot: str, career: str, current: int, today: str,
               prints: dict[int, str]) -> int | None:
        """A career saved into a new slot carries on with the records of the slot it came from."""
        matches = {other: 0 for (other,) in db.execute(
            "SELECT Slot FROM Slots WHERE Slot != ? AND Career = ?", (slot, career))} if not prints else {}
        for other, race, code in db.execute(
                "SELECT w.Slot, w.RaceID, w.Fingerprint FROM SlotWeekends w JOIN Slots s ON s.Slot = w.Slot "
                "WHERE w.Slot != ? AND (s.Career = ? OR s.Career IS NULL)", (slot, career)):
            if prints.get(race) == code:
                matches[other] = matches.get(other, 0) + 1
        source = max(matches, key=matches.get, default=None)
        if source is None:
            return None
        for race, code, season, day in db.execute(
                "SELECT RaceID, Fingerprint, Season, Date FROM SlotWeekends WHERE Slot = ? AND Date <= ?",
                (source, today)).fetchall():
            if prints.get(race, code) == code:
                db.execute("INSERT OR REPLACE INTO SlotWeekends VALUES (?, ?, ?, ?, ?)", (slot, race, code, season, day))
        db.execute("INSERT OR REPLACE INTO SlotSeasons SELECT ?, Season, Final, Data FROM SlotSeasons "
                   "WHERE Slot = ? AND Season < ?", (slot, source, current))
        db.execute("INSERT OR REPLACE INTO SlotCars SELECT ?, Season, Data FROM SlotCars "
                   "WHERE Slot = ? AND Season < ?", (slot, source, current))
        db.execute("INSERT INTO SlotEngines (Slot, Date, Season, RunID, Data) SELECT ?, Date, Season, RunID, Data FROM SlotEngines "
                   "WHERE Slot = ? AND Date <= ? AND Season <= ? ORDER BY StepID", (slot, source, today, current))
        return min(db.execute("SELECT StartSeason FROM Slots WHERE Slot = ?", (source,)).fetchone()[0], current)

    @staticmethod
    def _keep_weekend(db: sqlite3.Connection, slot: str, season: int, weekend: dict, code: str) -> None:
        old = db.execute("SELECT Data FROM Weekends WHERE RaceID = ? AND Fingerprint = ?", (weekend["id"], code)).fetchone()
        weekend = {**weekend, "date": weekend["date"].isoformat()}
        if old:  # never lose a session the game has since deleted
            weekend["sessions"] = {**json.loads(old[0])["sessions"], **weekend["sessions"]}
        db.execute("INSERT OR REPLACE INTO Weekends VALUES (?, ?, ?)", (weekend["id"], code, json.dumps(weekend)))
        db.execute("INSERT OR REPLACE INTO SlotWeekends VALUES (?, ?, ?, ?, ?)",
                   (slot, weekend["id"], code, season, weekend["date"]))

    def capture_file(self, path: Path, settle: float = 0) -> bool:
        """Capture a save file if it has changed since last time. Returns whether anything was read."""
        with self.lock:
            stat = path.stat()
            if self._seen.get(path.stem) == stat.st_mtime_ns or time.time() - stat.st_mtime < settle:
                return False
            with Save.load(path).read() as con:
                self.capture(path.stem, con)
            self._seen[path.stem] = stat.st_mtime_ns
            return True

    def shelf(self, slot: str) -> Shelf:
        return Shelf(self, slot)


class Shelf:
    """One save slot's part of the archive, for the pages to read."""

    def __init__(self, archive: Archive, slot: str):
        self.archive, self.slot = archive, slot

    def start(self) -> int | None:
        with self.archive._open() as db:
            row = db.execute("SELECT StartSeason FROM Slots WHERE Slot = ?", (self.slot,)).fetchone()
        return row[0] if row else None

    def seasons(self) -> dict[int, dict]:
        with self.archive._open() as db:
            return {s: json.loads(d) for s, d in db.execute(
                "SELECT Season, Data FROM SlotSeasons WHERE Slot = ?", (self.slot,))}

    def cars(self) -> dict[int, dict]:
        """{season: every team's finished car parts}, see rnd.car_snapshot."""
        with self.archive._open() as db:
            return {s: json.loads(d) for s, d in db.execute(
                "SELECT Season, Data FROM SlotCars WHERE Slot = ?", (self.slot,))}

    def engines(self) -> list[dict]:
        """Every engine change seen, oldest first, see rnd.engine_steps."""
        with self.archive._open() as db:
            return [{"date": day, "season": season, "run": run, "makers": json.loads(d)} for day, season, run, d in db.execute(
                "SELECT Date, Season, RunID, Data FROM SlotEngines WHERE Slot = ? ORDER BY StepID", (self.slot,))]

    def weekends(self, season: int) -> list[dict]:
        with self.archive._open() as db:
            found = [json.loads(d) for (d,) in db.execute(
                "SELECT w.Data FROM SlotWeekends s JOIN Weekends w ON w.RaceID = s.RaceID AND w.Fingerprint = s.Fingerprint "
                "WHERE s.Slot = ? AND s.Season = ? ORDER BY s.Date", (self.slot, season))]
        return [{**w, "date": date.fromisoformat(w["date"])} for w in found]

    def sessions(self, con: sqlite3.Connection, race_id: int) -> dict[str, list[dict]]:
        """The kept sessions of a race that is still in the save, or nothing if this run of it wasn't kept."""
        with self.archive._open() as db:
            row = db.execute("SELECT Data FROM Weekends WHERE RaceID = ? AND Fingerprint = ?",
                             (race_id, fingerprint(con, race_id))).fetchone()
        return json.loads(row[0])["sessions"] if row else {}


def watch(archive: Archive, save_dir: Path, skip: set[str], stop: threading.Event, every: float = 15) -> None:
    """While the panel is open, record every save in the folder soon after the game writes it."""
    while not stop.is_set():
        for path in save_dir.glob("*.sav"):
            if path.stem in skip:
                continue
            try:
                archive.capture_file(path, settle=SETTLE_SECONDS)
            except Exception as e:  # half-written or unreadable: try again next time round
                print(f"Couldn't record results from {path.name} yet: {e}")
        stop.wait(every)
