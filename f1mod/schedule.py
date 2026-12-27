"""The race calendar: the order of the races, and which are sprint weekends.

The dates never move. Votes, deadlines and testing are all planned around them, so the tracks swap places on the dates
instead. Everything that belongs to a track (its weather, and whether it's a sprint) goes with it. Races that are over stay.

The game only makes a season's races when the new year starts. An order for next season is kept in our own table until
then, and goes in the first time the save is brought up to date after that.
"""
from __future__ import annotations

import re
import sqlite3

from .queries import game_date
from .results import TRACKS
from .transfers import no_race_weekend

NORMAL, SPRINT = 0, 1  # Races_Enum_WeekendType
COMPLETE = 2  # Races_Enum_State
STAYS = ("RaceID", "SeasonID", "Day", "State")  # what belongs to the date; the rest belongs to the track


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _tables(con: sqlite3.Connection) -> None:
    for table in ("F1Mod_CalendarPlan", "F1Mod_CalendarBefore"):  # what the player wants, and what the game made
        con.execute(f"CREATE TABLE IF NOT EXISTS {table} (Season INTEGER, Round INTEGER, TrackID INTEGER, Sprint INTEGER, PRIMARY KEY (Season, Round))")


def _saved(con: sqlite3.Connection, table: str, season: int) -> list[tuple[int, bool]]:
    """[(track, sprint)] in order."""
    if not _has_table(con, table):
        return []
    return [(t, bool(s)) for t, s in con.execute(f"SELECT TrackID, Sprint FROM {table} WHERE Season = ? ORDER BY Round", (season,))]


def _keep(con: sqlite3.Connection, table: str, season: int, races: list[tuple[int, bool]]) -> None:
    con.execute(f"DELETE FROM {table} WHERE Season = ?", (season,))
    con.executemany(f"INSERT INTO {table} VALUES (?, ?, ?, ?)", [(season, i, t, int(s)) for i, (t, s) in enumerate(races, 1)])


def _current(con: sqlite3.Connection) -> int:
    return con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]


def _races(con: sqlite3.Connection, season: int) -> list[tuple[int, int, int, bool, bool]]:
    """[(race, day, track, sprint, over)] in order."""
    return [(r, d, t, w == SPRINT, s == COMPLETE) for r, d, t, w, s in con.execute(
        "SELECT RaceID, Day, TrackID, WeekendType, State FROM Races WHERE SeasonID = ? ORDER BY Day, RaceID", (season,))]


def names(con: sqlite3.Connection) -> dict[int, str]:
    return {t: TRACKS.get(n, (n,))[0] for t, n in con.execute("SELECT TrackID, Name FROM Races_Tracks")}


def _day(day: int) -> str:
    date = game_date(day)
    return f"{date.day} {date:%b}"


def _arrange(con: sqlite3.Connection, season: int, order: list[int], sprints: set[int]) -> list[str]:
    """Put the tracks still to come in this order, on the dates still to come. Tracks not in the order go last."""
    left = [r for r in _races(con, season) if not r[4]]
    rank = {t: i for i, t in enumerate(order)}
    wanted = sorted(left, key=lambda r: rank.get(r[2], len(rank)))
    sprint = {r[0]: r[2] in sprints if r[2] in rank else r[3] for r in left}
    if wanted == left and all(sprint[r[0]] == r[3] for r in left):
        return []
    _tables(con)
    if not _saved(con, "F1Mod_CalendarBefore", season):
        _keep(con, "F1Mod_CalendarBefore", season, [(r[2], r[3]) for r in _races(con, season)])
    columns = [r[1] for r in con.execute("PRAGMA table_info(Races)") if r[1] not in STAYS]
    kind = columns.index("WeekendType")
    rows = {r[0]: list(con.execute(f"SELECT {', '.join(columns)} FROM Races WHERE RaceID = ?", (r[0],)).fetchone()) for r in left}
    called, lines = names(con), []
    for here, there in zip(left, wanted):
        row = rows[there[0]]
        if sprint[there[0]] != there[3]:
            row[kind] = SPRINT if sprint[there[0]] else NORMAL
        con.execute(f"UPDATE Races SET {', '.join(f'{c} = ?' for c in columns)} WHERE RaceID = ?", (*row, here[0]))
        if here is not there:
            lines.append(f"{_day(here[1])}: {called[there[2]]} instead of {called[here[2]]}")
    for text, turned in (("Now a sprint weekend", True), ("No longer a sprint weekend", False)):
        found = [called[r[2]] for r in wanted if sprint[r[0]] == turned != r[3]]
        if found:
            lines.append(f"{text}: {', '.join(found)}")
    return lines


def choose(con: sqlite3.Connection, season: int, order: list[int] | None, sprints: list[int] | None = None) -> list[str]:
    """Set the order of this season's races still to come, or plan next season's. None leaves next season to the game."""
    now, sprints = _current(con), set(sprints or ())
    if season not in (now, now + 1):
        raise ValueError(f"the {season} season is over" if season < now else "only this season and the next can be planned")
    if order is None:
        if season == now:
            raise ValueError("this season's races are set already")
        had = _saved(con, "F1Mod_CalendarPlan", season)
        if had:
            con.execute("DELETE FROM F1Mod_CalendarPlan WHERE Season = ?", (season,))
        return [f"{season} calendar: left to the game"] if had else []
    known = {r[2] for r in _races(con, now)}
    if len(set(order)) != len(order):
        raise ValueError("each track can only be on the calendar once")
    if set(order) - known or not sprints <= set(order):
        raise ValueError("that track isn't on the calendar")
    if season == now:
        no_race_weekend(con)
        if {r[2] for r in _races(con, now) if not r[4]} - set(order):
            raise ValueError("some of the races still to come are missing")
        return _arrange(con, now, order, sprints)
    if known - set(order):
        raise ValueError("some of the tracks are missing")
    plan = [(t, t in sprints) for t in order]
    if plan == _saved(con, "F1Mod_CalendarPlan", season):
        return []
    _tables(con)
    _keep(con, "F1Mod_CalendarPlan", season, plan)
    called = names(con)
    return [f"{season} calendar planned: {called[order[0]]} first, {called[order[-1]]} last, {len(sprints)} sprint{'s' if len(sprints) != 1 else ''}. It goes in when the season starts"]


def due(con: sqlite3.Connection) -> bool:
    """Whether a planned season has started."""
    return bool(_saved(con, "F1Mod_CalendarPlan", _current(con))) and bool(_races(con, _current(con)))


def carry_out(con: sqlite3.Connection) -> list[dict]:
    if not due(con):
        return []
    season = _current(con)
    plan = _saved(con, "F1Mod_CalendarPlan", season)
    lines = _arrange(con, season, [t for t, _ in plan], {t for t, sprint in plan if sprint})
    con.execute("DELETE FROM F1Mod_CalendarPlan WHERE Season <= ?", (season,))
    return [{"heading": f"{season} calendar", "changes": lines}] if lines else []


def view(con: sqlite3.Connection) -> dict:
    """This season's calendar, what it was before the player changed it, and the plan for next season."""
    season, called = _current(con), names(con)
    circuits = {t: re.sub(r"(?<=[a-z])(?=[A-Z])", " ", n) for t, n in con.execute("SELECT TrackID, Name FROM Races_Tracks")}
    races = _races(con, season)
    show = lambda t, s: {"track": t, "name": called[t], "circuit": circuits[t] if circuits[t] != called[t] else "", "sprint": s}
    now = [{**show(t, s), "date": _day(d), "over": over} for _, d, t, s, over in races]
    plan = _saved(con, "F1Mod_CalendarPlan", season + 1)
    try:
        no_race_weekend(con)
        busy = False
    except ValueError:
        busy = True
    return {"season": season, "races": now, "left": sum(not r["over"] for r in now), "busy": busy,
            "before": [show(t, s) for t, s in _saved(con, "F1Mod_CalendarBefore", season)] or [show(r["track"], r["sprint"]) for r in now],
            "next": {"season": season + 1, "planned": bool(plan), "races": [show(t, s) for t, s in plan] or [show(r["track"], r["sprint"]) for r in now]}}
