"""Engine development: each manufacturer improves its engine on its own, driven by hidden traits.

The game ignores tables it doesn't know, and keeps them when it re-saves, so the traits and a
log of every development run live inside the save in two tables of our own (F1Mod_*).

A run works in two steps:
  1. Customer teams catch up to their supplier's engine as it was after the previous run.
  2. Each manufacturer's own engine, ERS and gearbox develop. The works team races with that
     straight away; customers get it at the next run.

Runs are seeded, so the preview you see is exactly what gets saved.
"""
from __future__ import annotations

import random
import sqlite3

from .edits import STAT_NAMES, STAT_SCALE, _check, _current_season
from .queries import team_names

TRAITS = ("RnD", "Budget", "Consistency", "Risk")
TRAIT_LABELS = {"RnD": "R&D strength", "Budget": "Budget", "Consistency": "Consistency", "Risk": "Risk-taking"}
TRAIT_HELP = {
    "RnD": "How big their gains are",
    "Budget": "How often they find gains",
    "Consistency": "Steady small steps (high) or up-and-down results (low)",
    "Risk": "Chance of a big jump, which can cost durability",
}
TRAIT_LIMIT = (1, 10)
# Starting traits for the game's four manufacturers, by manufacturer ID. Anything else gets 5s.
DEFAULT_TRAITS = {
    1: {"RnD": 7, "Budget": 8, "Consistency": 6, "Risk": 5},  # Ferrari
    2: {"RnD": 5, "Budget": 6, "Consistency": 6, "Risk": 5},  # Renault
    3: {"RnD": 7, "Budget": 7, "Consistency": 5, "Risk": 7},  # Honda
    4: {"RnD": 8, "Budget": 8, "Consistency": 8, "Risk": 3},  # Mercedes
}
DEV_STATS = [(0, 10), (0, 6), (0, 14), (1, 15), (2, 15)]
PERFORMANCE_STATS = [(0, 10), (0, 6), (0, 14)]
DURABILITY_STATS = [(1, 15), (2, 15)]

# Tuning. One run is meant to cover roughly 4-6 races.
MAX_GAIN_PER_RUN = 1.5      # points of a stat, for R&D 10 far from the ceiling
FULL_GAIN_BELOW = 60        # below this a stat gains in full; above it gains shrink towards 100
BIG_JUMP_MULTIPLIER = 2.5
BIG_JUMP_DURABILITY_LOSS = (1.0, 3.0)


def ensure_tables(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineTraits (ManufacturerID INTEGER PRIMARY KEY, "
                "RnD INTEGER, Budget INTEGER, Consistency INTEGER, Risk INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_DevelopmentLog (RunID INTEGER, Day INTEGER, Season INTEGER, "
                "ManufacturerID INTEGER, PartType INTEGER, PartStat INTEGER, Before REAL, After REAL, Note TEXT)")


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def makers(con: sqlite3.Connection) -> list[tuple[int, str, dict[int, int]]]:
    """(id, name, {part type: master design}) for every engine manufacturer."""
    return [(v, n, {0: e, 1: r, 2: g}) for v, n, e, r, g in con.execute(
        "SELECT Value, Name, EngineDesignID, ErsDesignID, GearboxDesignID "
        "FROM Parts_Enum_EngineManufacturers ORDER BY Value")]


def get_traits(con: sqlite3.Connection) -> dict[int, dict[str, int]]:
    """Each manufacturer's traits: the saved ones, or the defaults if none are saved yet."""
    saved = {}
    if _has_table(con, "F1Mod_EngineTraits"):
        saved = {r[0]: dict(zip(TRAITS, r[1:])) for r in con.execute(
            "SELECT ManufacturerID, RnD, Budget, Consistency, Risk FROM F1Mod_EngineTraits")}
    return {m: saved.get(m, DEFAULT_TRAITS.get(m, dict.fromkeys(TRAITS, 5))) for m, _, _ in makers(con)}


def set_traits(con: sqlite3.Connection, maker_id: int, values: dict[str, int]) -> list[str]:
    ensure_tables(con)
    current = get_traits(con)
    if maker_id not in current:
        raise ValueError(f"no engine manufacturer {maker_id}")
    new = {**current[maker_id], **values}
    for trait, value in new.items():
        if trait not in TRAITS:
            raise ValueError(f"no trait called {trait}")
        if value != int(value):
            raise ValueError(f"{TRAIT_LABELS[trait]} must be a whole number")
        _check(TRAIT_LABELS[trait], value, *TRAIT_LIMIT)
    changes = [f"{TRAIT_LABELS[t]}: {current[maker_id][t]} → {int(new[t])}" for t in TRAITS
               if int(new[t]) != current[maker_id][t]]
    if changes:
        con.execute("INSERT OR REPLACE INTO F1Mod_EngineTraits VALUES (?, ?, ?, ?, ?)",
                    (maker_id, *(int(new[t]) for t in TRAITS)))
    return changes


def _unit(con: sqlite3.Connection, design: int, stat: int) -> float | None:
    row = con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?",
                      (design, stat)).fetchone()
    return row[0] if row else None


def _gain(rng: random.Random, traits: dict[str, int], current: float) -> float:
    """One stat's gain this run, before any big jump."""
    if rng.random() > 0.35 + 0.05 * traits["Budget"]:
        return 0.0
    room = max(0.0, min(1.0, (100 - current) / (100 - FULL_GAIN_BELOW)))
    spread = (11 - traits["Consistency"]) * 0.06
    luck = max(0.0, rng.gauss(1.0, spread))
    return MAX_GAIN_PER_RUN * traits["RnD"] / 10 * room * luck


def plan_run(con: sqlite3.Connection, seed: int) -> list[dict]:
    """What a development run with this seed would change. Reads only."""
    rng = random.Random(seed)
    traits = get_traits(con)
    plan = []
    for maker_id, name, masters in makers(con):
        t = traits[maker_id]
        changes = {}
        for part_type, stat in DEV_STATS:
            before = _unit(con, masters[part_type], stat)
            if before is None:
                continue
            changes[(part_type, stat)] = {"before": before, "after": before + _gain(rng, t, before), "note": ""}
        if rng.random() < t["Risk"] * 0.04:
            jump = rng.choice([k for k in PERFORMANCE_STATS if k in changes])
            c = changes[jump]
            extra = _gain(random.Random(rng.random()), {**t, "Budget": 13}, c["before"]) * (BIG_JUMP_MULTIPLIER - 1)
            c["after"] += extra
            c["note"] = "big jump"
            hit = rng.choice([k for k in DURABILITY_STATS if k in changes])
            changes[hit]["after"] -= rng.uniform(*BIG_JUMP_DURABILITY_LOSS)
            changes[hit]["note"] = "cost of the big jump"
        rows = []
        for (part_type, stat), c in changes.items():
            after = round(max(0.0, min(100.0, c["after"])), 1)
            if after != round(c["before"], 1) or c["note"]:
                rows.append({"part_type": part_type, "stat": stat, "label": STAT_NAMES[(part_type, stat)],
                             "before": c["before"], "after": after, "note": c["note"]})
        plan.append({"maker_id": maker_id, "name": name, "traits": t, "changes": rows})
    return plan


def _customers(con: sqlite3.Connection, maker_id: int) -> list[tuple[int, str]]:
    season = _current_season(con)
    works = {r[0] for r in con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers")}
    names = team_names(con)
    return [(t, names.get(t, str(t))) for (t,) in con.execute(
        "SELECT TeamID FROM Parts_TeamHistory WHERE SeasonID = ? AND EngineManufacturer = ? ORDER BY TeamID",
        (season, maker_id)) if t not in works]


def _team_design(con: sqlite3.Connection, team_id: int, part_type: int) -> int | None:
    return con.execute("SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = ?",
                       (team_id, part_type)).fetchone()[0]


def _write(con: sqlite3.Connection, design: int, part_type: int, stat: int, new: float) -> None:
    """Set a stat, moving the internal score by the matching amount.

    Moving the score by a difference (rather than recalculating it) keeps parts whose score uses
    a different baseline, like Renault's original ERS and gearbox, on their own baseline.
    """
    old_unit, old_value = con.execute("SELECT UnitValue, Value FROM Parts_Designs_StatValues "
                                      "WHERE DesignID = ? AND PartStat = ?", (design, stat)).fetchone()
    at_zero, at_thousand = STAT_SCALE[(part_type, stat)]
    slope = 1000 / (at_thousand - at_zero)
    con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = ?, Value = ? WHERE DesignID = ? AND PartStat = ?",
                (new, old_value + slope * (new - old_unit), design, stat))


def customers_behind(con: sqlite3.Connection) -> list[dict]:
    """Customer teams whose engine stats are behind their supplier's (waiting for the last upgrade)."""
    behind = []
    for maker_id, name, masters in makers(con):
        for team_id, team in _customers(con, maker_id):
            for part_type, stat in DEV_STATS:
                design = _team_design(con, team_id, part_type)
                if design is None:
                    continue
                mine, theirs = _unit(con, design, stat), _unit(con, masters[part_type], stat)
                if mine is not None and theirs is not None and abs(mine - theirs) > 1e-9:
                    behind.append({"team": team, "maker": name})
                    break
    return behind


def apply_run(con: sqlite3.Connection, seed: int) -> list[dict]:
    """Run development: customers catch up, then every manufacturer develops. Returns summary groups."""
    ensure_tables(con)
    plan = plan_run(con, seed)  # before anything changes, so it matches the preview
    day, season = con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()
    run_id = (con.execute("SELECT MAX(RunID) FROM F1Mod_DevelopmentLog").fetchone()[0] or 0) + 1
    groups = []

    caught_up = []
    for maker_id, name, masters in makers(con):
        for team_id, team in _customers(con, maker_id):
            moved = False
            for part_type, stat in DEV_STATS:
                design = _team_design(con, team_id, part_type)
                target = con.execute("SELECT UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ? "
                                     "AND PartStat = ?", (masters[part_type], stat)).fetchone()
                if design is None or target is None or _unit(con, design, stat) is None:
                    continue
                if abs(_unit(con, design, stat) - target[0]) > 1e-9:
                    # an exact copy of the supplier's part, like the game's own customer parts
                    con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = ?, Value = ? "
                                "WHERE DesignID = ? AND PartStat = ?", (*target, design, stat))
                    moved = True
            if moved:
                caught_up.append(f"{team} now has {name}'s upgrade from the last run")
    if caught_up:
        groups.append({"heading": "Customer teams", "changes": caught_up})

    masters_of = {m: masters for m, _, masters in makers(con)}
    for maker in plan:
        masters = masters_of[maker["maker_id"]]
        lines = []
        for c in maker["changes"]:
            if round(c["after"], 6) != round(c["before"], 6):
                _write(con, masters[c["part_type"]], c["part_type"], c["stat"], c["after"])
            con.execute("INSERT INTO F1Mod_DevelopmentLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (run_id, day, season, maker["maker_id"], c["part_type"], c["stat"],
                         c["before"], c["after"], c["note"]))
            note = f" ({c['note']})" if c["note"] else ""
            lines.append(f"{c['label']}: {c['before']:g} → {c['after']:g}{note}")
        if not maker["changes"]:
            con.execute("INSERT INTO F1Mod_DevelopmentLog VALUES (?, ?, ?, ?, NULL, NULL, NULL, NULL, ?)",
                        (run_id, day, season, maker["maker_id"], "no gains this run"))
        groups.append({"heading": maker["name"], "changes": lines or ["No gains this run"]})
    for maker_id, traits in get_traits(con).items():  # keep the traits that produced this run
        con.execute("INSERT OR IGNORE INTO F1Mod_EngineTraits VALUES (?, ?, ?, ?, ?)",
                    (maker_id, *(traits[t] for t in TRAITS)))
    return groups


def races_since_last_run(con: sqlite3.Connection) -> tuple[int, int | None]:
    """(completed races this season since the last run, day of the last run or None)."""
    season = _current_season(con)
    last = None
    if _has_table(con, "F1Mod_DevelopmentLog"):
        last = con.execute("SELECT MAX(Day) FROM F1Mod_DevelopmentLog").fetchone()[0]
    count = con.execute("SELECT COUNT(*) FROM Races WHERE SeasonID = ? AND State = 2 AND Day > ?",
                        (season, last if last is not None else -1)).fetchone()[0]
    return count, last


def history(con: sqlite3.Connection, limit_runs: int = 10) -> list[dict]:
    """The most recent development runs, newest first."""
    if not _has_table(con, "F1Mod_DevelopmentLog"):
        return []
    names = {m: n for m, n, _ in makers(con)}
    runs = []
    for run_id, day, season in con.execute("SELECT DISTINCT RunID, Day, Season FROM F1Mod_DevelopmentLog "
                                           "ORDER BY RunID DESC LIMIT ?", (limit_runs,)).fetchall():
        rows = con.execute("SELECT ManufacturerID, PartType, PartStat, Before, After, Note FROM F1Mod_DevelopmentLog "
                           "WHERE RunID = ? ORDER BY ManufacturerID, PartType, PartStat", (run_id,)).fetchall()
        runs.append({"run": run_id, "day": day, "season": season, "rows": [
            {"maker": names.get(m, m), "label": STAT_NAMES.get((p, s), "—"), "before": b, "after": a, "note": n}
            for m, p, s, b, a, n in rows]})
    return runs
