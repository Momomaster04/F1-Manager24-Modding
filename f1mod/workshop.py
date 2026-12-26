"""What stands behind an engine: the works team's facilities and technical chief, and what the manufacturer knows.

The game lists facilities and staff against engine parts, but always with an effect of zero, and its car only gets
acceleration from engine power. Both are filled in here:
  - `ability` turns the real buildings (level and condition), the technical chief's skills and our own expertise into
    how well a manufacturer works on one stat, from 0 to 1.
  - `match_top_speed` gives cars with a strong engine a little drag reduction, the stat behind top speed, and takes a
    little from cars with a weak one. What was added to each part is written down, so it can always be taken off again.
"""
from __future__ import annotations

import sqlite3

from .development import _has_table, get_traits
from .edits import SCORE_LIMIT, _current_season
from .queries import f1_teams

DESIGN, FACTORY, TEST = 2, 3, 8  # Building_Enum_Types
NAMES = {DESIGN: "Design centre", FACTORY: "Factory", TEST: "Test centre"}
CONDITION = ((1.0, 1.0), (0.75, 0.8), (0.5, 0.6), (0.0, 0.4))  # (condition at least, share of its effect): the game's Building_Furbishment
TOP_LEVEL = 5
CHIEF = 1  # Staff_Enum_StaffType: TechnicalChief
CHIEF_RANGE = (50, 100)
UNKNOWN = 0.5  # for a save where something can't be found
# What counts for performance and for reliability: facilities, the chief, expertise and the manufacturer's own R&D
PERFORMANCE_MIX = (DESIGN, 0.30, 0.25, 0.30, 0.15)
RELIABILITY_MIX = (FACTORY, 0.30, 0.25, 0.30, 0.15)

EXPERTISE_LIMIT = 1000
EXPERTISE_START = (300, 0.3)  # to begin with: this, and this share of how good the part already is
EXPERTISE_KEPT = {True: 0.4, False: 0.75}  # through an overhaul, in and out of its focus

DRAG = 4  # Parts_Enum_Stats: DragReduction
POWER_TO_DRAG = 0.06  # score of drag reduction for each point of power score above the field's average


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
    return con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id,)).fetchone()[0]


# ---- expertise ----

def make_tables(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineExpertise (ManufacturerID INTEGER, PartType INTEGER, PartStat INTEGER, Points REAL, "
                "PRIMARY KEY (ManufacturerID, PartType, PartStat))")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_TopSpeed (DesignID INTEGER PRIMARY KEY, Added REAL)")


def expertise(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], score: float) -> float:
    """What a manufacturer knows about a stat, 0 to 1000. Until it's worked on, that follows how good the part is."""
    row = con.execute("SELECT Points FROM F1Mod_EngineExpertise WHERE ManufacturerID = ? AND PartType = ? AND PartStat = ?", (maker_id, *key)).fetchone() \
        if _has_table(con, "F1Mod_EngineExpertise") else None
    start, share = EXPERTISE_START
    return row[0] if row else max(0.0, min(EXPERTISE_LIMIT, start + share * max(0.0, score)))


def set_expertise(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], points: float) -> None:
    con.execute("INSERT OR REPLACE INTO F1Mod_EngineExpertise VALUES (?, ?, ?, ?)", (maker_id, *key, max(0.0, min(EXPERTISE_LIMIT, points))))


# ---- how good a manufacturer is ----

def ability(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], score: float, performance: bool) -> float:
    """How well a manufacturer works on a stat, from 0 to 1."""
    team_id = works_team(con, maker_id)
    building, w_building, w_chief, w_expertise, w_own = PERFORMANCE_MIX if performance else RELIABILITY_MIX
    return (w_building * facilities(con, team_id)[building]["strength"] + w_chief * _chief_strength(con, team_id)
            + w_expertise * expertise(con, maker_id, key, score) / EXPERTISE_LIMIT + w_own * get_traits(con)[maker_id]["RnD"] / 10)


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
    return rows


# ---- top speed ----

def _wanted(con: sqlite3.Connection) -> dict[int, float]:
    """{team: drag reduction its engine is worth}, around zero for the field."""
    powers = {}
    for team_id in f1_teams(con):
        row = con.execute("SELECT s.Value FROM Parts_Designs_StatValues s WHERE s.PartStat = 10 AND s.DesignID = "
                          "(SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = 0)", (team_id,)).fetchone()
        if row:
            powers[team_id] = row[0]
    average = sum(powers.values()) / len(powers) if powers else 0
    return {t: (p - average) * POWER_TO_DRAG for t, p in powers.items()}


def _top_speed_changes(con: sqlite3.Connection, wanted: dict[int, float]) -> list[tuple[int, float, float, float]]:
    """(design, score now, already added, to be added) for every finished part of this season that's out of step."""
    added = dict(con.execute("SELECT DesignID, Added FROM F1Mod_TopSpeed")) if _has_table(con, "F1Mod_TopSpeed") else {}
    rows = con.execute("SELECT d.DesignID, d.TeamID, s.Value FROM Parts_Designs d JOIN Parts_Designs_StatValues s ON s.DesignID = d.DesignID AND s.PartStat = ? "
                       "WHERE d.PartType BETWEEN 3 AND 8 AND d.ValidFrom = ? AND d.DayCompleted > 0", (DRAG, _current_season(con))).fetchall()
    changes = []
    for design, team_id, score in rows:
        if team_id in wanted:
            own = score - added.get(design, 0)
            new = max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], own + wanted[team_id])) - own
            if abs(new - added.get(design, 0)) > 0.5:
                changes.append((design, score, added.get(design, 0), new))
    return changes


def _set_added(con: sqlite3.Connection, changes: list[tuple[int, float, float, float]]) -> None:
    for design, score, old, new in changes:
        con.execute("UPDATE Parts_Designs_StatValues SET Value = Value + ?, UnitValue = UnitValue + ? WHERE DesignID = ? AND PartStat = ?",
                    (new - old, (new - old) / 10, design, DRAG))
        con.execute("INSERT OR REPLACE INTO F1Mod_TopSpeed VALUES (?, ?)", (design, new))


def top_speed_due(con: sqlite3.Connection) -> bool:
    return bool(_top_speed_changes(con, _wanted(con)))


def match_top_speed(con: sqlite3.Connection) -> int:
    """Bring every car's top speed in line with its engine. Returns how many parts changed."""
    make_tables(con)
    changes = _top_speed_changes(con, _wanted(con))
    _set_added(con, changes)
    con.execute("DELETE FROM F1Mod_TopSpeed WHERE DesignID NOT IN (SELECT DesignID FROM Parts_Designs)")
    return len(changes)


def undo_top_speed(con: sqlite3.Connection) -> None:
    """Take off everything that was added to the cars."""
    if _has_table(con, "F1Mod_TopSpeed"):
        _set_added(con, [(d, s, a, 0.0) for d, s, a in con.execute("SELECT t.DesignID, s.Value, t.Added FROM F1Mod_TopSpeed t JOIN Parts_Designs_StatValues s "
                                                                  "ON s.DesignID = t.DesignID AND s.PartStat = ?", (DRAG,)).fetchall()])
        con.execute("DELETE FROM F1Mod_TopSpeed")


def top_speed(con: sqlite3.Connection) -> dict[int, float]:
    """{team: drag reduction its engine gives or costs it}, in the points the game shows."""
    return {t: round(v / 10, 1) for t, v in _wanted(con).items()}
