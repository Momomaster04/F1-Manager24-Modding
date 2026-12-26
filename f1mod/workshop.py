"""What stands behind an engine: the works team's facilities and technical chief, and what the manufacturer knows.

The game lists facilities and staff against engine parts, but always with an effect of zero, and its car only gets
acceleration from engine power. Both are filled in here:
  - `ability` turns the real buildings (level and condition), the technical chief's skills and our own expertise into
    how well a manufacturer works on one stat, from 0 to 1.
  - `match_car` gives cars with a strong engine drag reduction, the stat behind top speed, and takes some from cars with a
    weak one. Engines that cope badly with heat cost cooling and drag on the body and sidepods. What was added to each
    part is written down, so it can always be taken off again.
"""
from __future__ import annotations

import sqlite3

from . import heritage
from .development import _has_table, builders, get_traits
from .edits import SCORE_LIMIT, _current_season
from .queries import f1_teams

DESIGN, FACTORY, TEST = 2, 3, 8  # Building_Enum_Types
NAMES = {DESIGN: "Design centre", FACTORY: "Factory", TEST: "Test centre"}
CONDITION = ((1.0, 1.0), (0.75, 0.8), (0.5, 0.6), (0.0, 0.4))  # (condition at least, share of its effect): the game's Building_Furbishment
TOP_LEVEL = 5
CHIEF = 1  # Staff_Enum_StaffType: TechnicalChief
CHIEF_RANGE = (50, 100)
UNKNOWN = 0.5  # for a save where something can't be found
# What counts for performance and for reliability. The team brings a facility and the chief; the engine maker is somewhere
# else, and brings expertise, heritage and its own R&D
PERFORMANCE_MIX = (DESIGN, 0.20, 0.15, 0.30, 0.20, 0.15)
RELIABILITY_MIX = (FACTORY, 0.20, 0.15, 0.30, 0.20, 0.15)

EXPERTISE_LIMIT = 1000
EXPERTISE_START = (300, 0.3)  # to begin with: this, and this share of how good the part already is
EXPERTISE_KEPT = {True: 0.4, False: 0.75}  # through an overhaul, in and out of its focus

POWER, THERMAL, DRAG, COOLING = 10, 14, 4, 5  # Parts_Enum_Stats: Power, OperationalRange, DragReduction, EngineCooling
BODY, SIDEPODS = 3, 6
# What an engine does to the car: (engine stat, car stat, on these parts, score for each point of score above the field's average).
# Power: Renault's real deficit was put at 15 to 30 hp, 2 to 3%, and it's 750 behind the others' average here, so 1000 is
# about 3%. Top speed goes with the cube root of power, so that's 1%, or 3.24 kph at the grid's 324 kph.
# Heat: an engine that copes badly with it needs bigger openings, which cool less well for their size and add drag.
# Measured on the game's own car analysis screen: 3.1 points off the drag reduction of every part cost 0.43 kph and
# 0.002 G of acceleration.
KPH_PER_POINT = 0.139
EFFECTS = ((POWER, DRAG, (3, 5, 6, 7, 8), 0.233), (THERMAL, COOLING, (BODY, SIDEPODS), 0.06), (THERMAL, DRAG, (BODY, SIDEPODS), 0.1))


def facilities(con: sqlite3.Connection, team_id: int) -> dict[int, dict]:
    """{building type: {level, condition, strength}} for the three buildings that matter to an engine."""
    found = {}
    if _has_table(con, "Buildings_HQ") and _has_table(con, "Buildings"):
        for kind, level, condition in con.execute("SELECT h.BuildingType, b.UpgradeLevel, h.DegradationValue FROM Buildings_HQ h "
                                                  "JOIN Buildings b ON b.BuildingID = h.BuildingID WHERE h.TeamID = ? AND h.BuildingType IN (?, ?, ?)",
                                                  (team_id, DESIGN, FACTORY, TEST)):
            share = next(s for at_least, s in CONDITION if (condition or 0) >= at_least or at_least == 0)
            # the steps are the game's own, but a building just under brand new shouldn't lose a fifth of its effect
            share = max(share, min(1.0, 0.4 + 0.6 * (condition or 0)))
            found[kind] = {"level": level, "condition": round((condition or 0) * 100), "strength": level / TOP_LEVEL * share}
    return {k: found.get(k, {"level": None, "condition": None, "strength": UNKNOWN}) for k in NAMES}


def chief(con: sqlite3.Connection, team_id: int) -> tuple[str | None, float | None]:
    """(name, average skill) of the team's technical chief."""
    if not _has_table(con, "Staff_PerformanceStats"):
        return None, None
    row = con.execute("SELECT c.StaffID, AVG(p.Val) FROM Staff_GameData g JOIN Staff_Contracts c ON c.StaffID = g.StaffID JOIN Staff_PerformanceStats p "
                      "ON p.StaffID = g.StaffID WHERE g.StaffType = ? AND c.ContractType = 0 AND c.TeamID = ? GROUP BY c.StaffID LIMIT 1", (CHIEF, team_id)).fetchone()
    return (str(row[0]), row[1]) if row else (None, None)


def _chief_strength(con: sqlite3.Connection, team_id: int) -> float:
    skill = chief(con, team_id)[1]
    low, high = CHIEF_RANGE
    return UNKNOWN if skill is None else max(0.0, min(1.0, (skill - low) / (high - low)))


def works_team(con: sqlite3.Connection, maker_id: int) -> int:
    return _maker(con, maker_id)[1]


def _maker(con: sqlite3.Connection, maker_id: int) -> tuple[str, int]:
    """(name, works team), also for a maker that's still building its first engine."""
    row = con.execute("SELECT Name, TeamID FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id,)).fetchone()
    return row or next((name, team_id) for number, name, team_id, _ in builders(con) if number == maker_id)


# ---- expertise ----

def make_tables(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineExpertise (ManufacturerID INTEGER, PartType INTEGER, PartStat INTEGER, Points REAL, "
                "PRIMARY KEY (ManufacturerID, PartType, PartStat))")
    if not _has_table(con, "F1Mod_EngineEffects"):
        earlier = added_to_parts(con)
        con.execute("CREATE TABLE F1Mod_EngineEffects (DesignID INTEGER, PartStat INTEGER, Added REAL, PRIMARY KEY (DesignID, PartStat))")
        con.executemany("INSERT INTO F1Mod_EngineEffects VALUES (?, ?, ?)", [(d, s, a) for (d, s), a in earlier.items()])
        con.execute("DROP TABLE IF EXISTS F1Mod_TopSpeed")


def expertise(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], score: float) -> float:
    """What a manufacturer knows about a stat, 0 to 1000. Until it's worked on, that follows how good the part is."""
    row = con.execute("SELECT Points FROM F1Mod_EngineExpertise WHERE ManufacturerID = ? AND PartType = ? AND PartStat = ?", (maker_id, *key)).fetchone() \
        if _has_table(con, "F1Mod_EngineExpertise") else None
    start, share = EXPERTISE_START
    return row[0] if row else max(0.0, min(EXPERTISE_LIMIT, start + share * max(0.0, score)))


def set_expertise(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], points: float) -> None:
    con.execute("INSERT OR REPLACE INTO F1Mod_EngineExpertise VALUES (?, ?, ?, ?)", (maker_id, *key, max(0.0, min(EXPERTISE_LIMIT, points))))


# ---- how good a manufacturer is ----

def _known_as(con: sqlite3.Connection, maker_id: int) -> str:
    """Whose racing history counts: the maker's own, or for the player's engine, its partner's."""
    row = con.execute("SELECT Partner FROM F1Mod_Programme WHERE MakerID = ?", (maker_id,)).fetchone() if _has_table(con, "F1Mod_Programme") else None
    return (row[0] or "") if row else _maker(con, maker_id)[0]


def maker_heritage(con: sqlite3.Connection, maker_id: int) -> int:
    return heritage.rating(_known_as(con, maker_id))


def maker_record(con: sqlite3.Connection, maker_id: int) -> str:
    name = _known_as(con, maker_id)
    return heritage.record(name) if name == _maker(con, maker_id)[0] or not name else f"{name}: {heritage.record(name)}"


def ability(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], score: float, performance: bool) -> float:
    """How well a manufacturer works on a stat, from 0 to 1."""
    team_id = works_team(con, maker_id)
    building, w_building, w_chief, w_expertise, w_heritage, w_own = PERFORMANCE_MIX if performance else RELIABILITY_MIX
    return (w_building * facilities(con, team_id)[building]["strength"] + w_chief * _chief_strength(con, team_id)
            + w_expertise * expertise(con, maker_id, key, score) / EXPERTISE_LIMIT + w_heritage * maker_heritage(con, maker_id) / 100
            + w_own * get_traits(con)[maker_id]["RnD"] / 10)


def testing(con: sqlite3.Connection, maker_id: int) -> float:
    """How good a manufacturer is at finding out what works before it reaches the car, from 0 to 1."""
    return facilities(con, works_team(con, maker_id))[TEST]["strength"]


def steadiness(con: sqlite3.Connection, maker_id: int) -> float:
    """How little luck there is in a manufacturer's results, on the 1 to 10 scale of its traits."""
    return get_traits(con)[maker_id]["Consistency"] * 0.5 + _chief_strength(con, works_team(con, maker_id)) * 5


def summary(con: sqlite3.Connection, maker_id: int) -> list[dict]:
    """What's behind an engine, for the pages."""
    team_id, rows = works_team(con, maker_id), []
    helps = {DESIGN: "bigger performance gains", FACTORY: "bigger reliability gains", TEST: "fewer failures"}
    for kind, b in facilities(con, team_id).items():
        rows.append({"label": NAMES[kind], "value": "?" if b["level"] is None else f"level {b['level']}", "strength": round(b["strength"], 2), "helps": helps[kind]})
    skill = chief(con, team_id)[1]
    rows.append({"label": "Technical chief", "value": "?" if skill is None else f"{skill:.0f}", "strength": round(_chief_strength(con, team_id), 2), "helps": "bigger, steadier gains"})
    mine = maker_heritage(con, maker_id)
    rows.append({"label": "Heritage", "value": str(mine), "strength": mine / 100, "helps": "bigger gains, from the engine maker's racing history"})
    return rows


# ---- what the engine does to the car's parts ----

def _wanted(con: sqlite3.Connection) -> dict[int, dict[tuple[int, int], float]]:
    """{team: {(part type, stat): score its engine is worth there}}, around zero for the field."""
    engines = {}
    for team_id in f1_teams(con):
        stats = dict(con.execute("SELECT PartStat, Value FROM Parts_Designs_StatValues WHERE DesignID = "
                                 "(SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = 0)", (team_id,)))
        if POWER in stats and THERMAL in stats:
            engines[team_id] = stats
    average = {k: sum(e[k] for e in engines.values()) / len(engines) for k in (POWER, THERMAL)} if engines else {}
    wanted = {}
    for team_id, engine in engines.items():
        wanted[team_id] = {}
        for source, stat, parts, share in EFFECTS:
            for part in parts:
                wanted[team_id][(part, stat)] = wanted[team_id].get((part, stat), 0) + (engine[source] - average[source]) * share
    return wanted


def added_to_parts(con: sqlite3.Connection) -> dict[tuple[int, int], float]:
    """{(design, stat): score that came from the engine, not from the team's own work}."""
    if _has_table(con, "F1Mod_EngineEffects"):
        return {(d, s): a for d, s, a in con.execute("SELECT DesignID, PartStat, Added FROM F1Mod_EngineEffects")}
    if _has_table(con, "F1Mod_TopSpeed"):  # the first version only knew about drag
        return {(d, DRAG): a for d, a in con.execute("SELECT DesignID, Added FROM F1Mod_TopSpeed")}
    return {}


def _changes(con: sqlite3.Connection) -> list[tuple[int, int, float, float]]:
    """(design, stat, already added, to be added) for every finished part of this season that's out of step."""
    wanted, added, changes = _wanted(con), added_to_parts(con), []
    for design, team_id, part, stat, score in con.execute(
            "SELECT d.DesignID, d.TeamID, d.PartType, s.PartStat, s.Value FROM Parts_Designs d JOIN Parts_Designs_StatValues s ON s.DesignID = d.DesignID "
            "WHERE s.PartStat IN (?, ?) AND d.PartType BETWEEN 3 AND 8 AND d.ValidFrom = ? AND d.DayCompleted > 0", (DRAG, COOLING, _current_season(con))):
        effect = wanted.get(team_id, {}).get((part, stat))
        if effect is not None:
            old = added.get((design, stat), 0)
            new = max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], score - old + effect)) - (score - old)
            if abs(new - old) > 0.5:
                changes.append((design, stat, old, new))
    return changes


def _write(con: sqlite3.Connection, changes: list[tuple[int, int, float, float]]) -> None:
    for design, stat, old, new in changes:
        con.execute("UPDATE Parts_Designs_StatValues SET Value = Value + ?, UnitValue = UnitValue + ? WHERE DesignID = ? AND PartStat = ?",
                    (new - old, (new - old) / 10, design, stat))
        con.execute("INSERT OR REPLACE INTO F1Mod_EngineEffects VALUES (?, ?, ?)", (design, stat, new))


def car_due(con: sqlite3.Connection) -> bool:
    return bool(_changes(con))


def match_car(con: sqlite3.Connection) -> int:
    """Bring every car's parts in line with its engine. Returns how many numbers changed."""
    make_tables(con)
    changes = _changes(con)
    _write(con, changes)
    con.execute("DELETE FROM F1Mod_EngineEffects WHERE DesignID NOT IN (SELECT DesignID FROM Parts_Designs)")
    return len(changes)


def undo_car(con: sqlite3.Connection) -> None:
    """Take off everything the engines added to the cars."""
    if added_to_parts(con):
        make_tables(con)
        _write(con, [(d, s, a, 0.0) for (d, s), a in added_to_parts(con).items()])
        con.execute("DELETE FROM F1Mod_EngineEffects")


def on_the_car(con: sqlite3.Connection) -> dict[int, dict[str, float]]:
    """{team: {top_speed, cooling}}: what its engine gives or costs the car, in kph and in points of cooling."""
    result = {}
    for team_id, effects in _wanted(con).items():
        mean = lambda stat: sum(v for (_, s), v in effects.items() if s == stat) / sum(s == stat for _, s in effects) / 10
        result[team_id] = {"top_speed": round(mean(DRAG) * KPH_PER_POINT, 1) + 0.0, "cooling": round(mean(COOLING), 1) + 0.0}
    return result
