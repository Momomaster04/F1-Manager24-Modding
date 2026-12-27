"""The engine rules calendar: which rules each season has, and when they can be changed.

It works like the real thing. Engines are frozen in 2024 and 2025, and 2026 brings new engines built around the ERS.
After that an overhaul needs at least four years since the last one and two years' notice, so teams can prepare. In
every other season the rules stay the same, change a little, or freeze the engines. Next season's rules are settled by
the end of April, when the game holds its own technical votes.

Choices live in the save (F1Mod_EngineRules). Seasons with nothing chosen follow the defaults here.
"""
from __future__ import annotations

import sqlite3
from datetime import date

from .queries import game_date

LOCKED, FREEZE, SAME, MINOR, OVERHAUL = "locked", "freeze", "same", "minor", "overhaul"
RULES = {
    SAME: ("No change", "Engines carry over and develop as normal"),
    MINOR: ("Minor changes", "Small tweaks to one area: work there gains more, and everyone gets one more upgrade"),
    FREEZE: ("Freeze", "Reliability fixes only"),
    OVERHAUL: ("Overhaul", "Everyone builds a new engine. Reliability changes most, then the area you choose"),
    LOCKED: ("Frozen", "Engines can't change at all"),
}
FOCUS = {"power": "Power", "ers": "ERS", "fuel": "Fuel efficiency", "reliability": "Reliability"}
FIRST_OVERHAUL, FIRST_FOCUS = 2026, "ers"
YEARS_BETWEEN, NOTICE = 4, 2
SHOWN = 6  # seasons on the calendar


def _rows(con: sqlite3.Connection) -> dict[int, tuple[str, str | None]]:
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'F1Mod_EngineRules'").fetchone():
        return {}
    return {s: (r, f) for s, r, f in con.execute("SELECT Season, Rule, Focus FROM F1Mod_EngineRules")}


def rule(con: sqlite3.Connection, season: int) -> tuple[str, str | None]:
    """(rule, focus) for a season."""
    if season < FIRST_OVERHAUL:
        return LOCKED, None
    if season == FIRST_OVERHAUL:
        return OVERHAUL, FIRST_FOCUS
    return _rows(con).get(season, (SAME, None))


def next_overhaul(con: sqlite3.Connection, season: int) -> int | None:
    """The overhaul that's been announced and is still to come, if there is one."""
    ahead = [s for s, (r, _) in _rows(con).items() if r == OVERHAUL and s > season]
    return min([*ahead, *([FIRST_OVERHAUL] if season < FIRST_OVERHAUL else [])], default=None)


def _latest_overhaul(con: sqlite3.Connection) -> int:
    return max([FIRST_OVERHAUL, *(s for s, (r, _) in _rows(con).items() if r == OVERHAUL)])


def in_time(day: int, season: int | None = None) -> bool:
    """Whether a day is early enough in its season to settle rules: up to 30 April."""
    return game_date(day) <= date(season or game_date(day).year, 4, 30)


def earliest_overhaul(con: sqlite3.Connection, day: int) -> int:
    """The first season another overhaul could happen in, as things stand on a day."""
    year = game_date(day).year
    return max(_latest_overhaul(con) + YEARS_BETWEEN, year + NOTICE + (0 if in_time(day) else 1))


def _save(con: sqlite3.Connection, season: int, value: tuple[str, str | None] | None) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineRules (Season INTEGER PRIMARY KEY, Rule TEXT, Focus TEXT)")
    con.execute("DELETE FROM F1Mod_EngineRules WHERE Season = ?", (season,))
    if value:
        con.execute("INSERT INTO F1Mod_EngineRules VALUES (?, ?, ?)", (season, *value))


def describe(name: str, focus: str | None) -> str:
    return RULES[name][0] + (f" ({FOCUS[focus]})" if focus else "")


def set_rule(con: sqlite3.Connection, season: int, name: str, focus: str | None, day: int) -> list[str]:
    """Choose next season's rules, before the end of April."""
    year = game_date(day).year
    if name not in (SAME, MINOR, FREEZE) or (focus not in FOCUS if name == MINOR else focus is not None):
        raise ValueError("those aren't rules you can choose")
    if season != year + 1:
        raise ValueError(f"only {year + 1}'s rules can be chosen now")
    old = rule(con, season)
    if old[0] in (LOCKED, OVERHAUL):
        raise ValueError(f"{season} is already settled: {describe(*old).lower()}")
    if not in_time(day):
        raise ValueError(f"{season}'s rules were settled at the end of April")
    if old == (name, focus):
        return []
    _save(con, season, None if name == SAME else (name, focus))
    return [f"{season} engine rules: {describe(*old)} → {describe(name, focus)}"]


def announce(con: sqlite3.Connection, season: int, focus: str | None, day: int) -> list[str]:
    """Announce an overhaul two years ahead, change its focus, or with no focus, take it back. Up to the end of April."""
    year, old = game_date(day).year, _rows(con).get(season)
    if focus is not None and focus not in FOCUS:
        raise ValueError("that isn't something an overhaul can focus on")
    if season != year + NOTICE or not in_time(day):
        raise ValueError(f"an overhaul needs {NOTICE} years' notice, given by the end of April")
    others = [FIRST_OVERHAUL, *(s for s, (r, _) in _rows(con).items() if r == OVERHAUL and s != season)]
    if season - max(others) < YEARS_BETWEEN:
        raise ValueError(f"there have to be {YEARS_BETWEEN} years between overhauls, so the next can be in {max(others) + YEARS_BETWEEN}")
    if (old[1] if old else None) == focus:
        return []
    _save(con, season, (OVERHAUL, focus) if focus else None)
    return [f"{season} overhaul announced: {FOCUS[focus]}" if focus else f"{season} overhaul called off"]


def calendar(con: sqlite3.Connection, day: int) -> list[dict]:
    """The seasons ahead, with what's decided and what can be decided now."""
    year, open_now = game_date(day).year, in_time(day)
    earliest, rows = earliest_overhaul(con, day), []
    for season in range(year, year + SHOWN):
        name, focus = rule(con, season)
        choose = announce_now = False
        if season == year:
            state = "This season"
        elif season == FIRST_OVERHAUL or name == LOCKED:
            state = "Fixed"
        elif name == OVERHAUL:
            announce_now = open_now and season == year + NOTICE
            state = "Announced" + (". You can change it until 30 April" if announce_now else "")
        elif season == year + 1:
            choose = open_now
            state = "Choose by 30 April" if open_now else "Settled in April"
        else:
            announce_now = open_now and season == year + NOTICE and season >= earliest
            state = "Overhaul possible: announce it by 30 April" if announce_now else \
                f"Overhaul possible, if announced by April {season - NOTICE}" if season >= earliest else f"You choose in April {season - 1}"
        rows.append({"season": season, "rule": name, "label": RULES[name][0] if season <= year + 1 or name == OVERHAUL else "Not decided", "focus": focus,
                     "focus_label": FOCUS.get(focus), "state": state, "choose": choose, "announce": announce_now})
    return rows
