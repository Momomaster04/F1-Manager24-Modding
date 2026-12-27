"""New engine makers: the real 2026 line-up, and what it takes to add a maker to the game.

In 2026 Red Bull start making their own engine with Ford, Honda move to Aston Martin and Audi arrive with Sauber. Careers
that start in 2024 get the same. Red Bull have been working on it since 2024. Honda and Audi start a year later, so they
have less time, but they work under the same rules as everyone and can make up for it.

A maker that isn't racing yet is a builder: a row in F1Mod_NewMakers with a negative number, so it can't be mixed up with
the game's own makers. It runs projects for the new engine like any rival. When the overhaul comes it gets a place in the
game's list, and its work goes with it.

The game rebuilds every customer's engine at a season change but keeps the makers' own designs. Those have no date and
are valid from 2022, so a new maker's designs are made to look the same. What a new maker needs is also written down in
our own tables, so it can be put back if the game ever drops it.
"""
from __future__ import annotations

import sqlite3

from . import development, workshop
from .development import DEV_STATS, _has_table, _setting, builders, ensure_tables, makers
from .edits import POWERTRAIN, _copy_stats, _current_season, match_editor, move_stat, set_supplier, shown_value
from .queries import career_start

START, SEASON = 2024, 2026
SETTING = "LineUp2026"  # nothing, "planned", "done", or "left alone" if the career had already gone its own way
RED_BULL, SAUBER, ASTON_MARTIN = 3, 9, 10
HONDA = 3  # its number in the game's list, until 2025 with Red Bull
RED_BULL_FORD = "Red Bull Ford"
LATE_START = 2025
TRAITS = {"Honda": {"RnD": 7, "Budget": 7, "Consistency": 6, "Risk": 5}, "Audi": {"RnD": 6, "Budget": 9, "Consistency": 5, "Risk": 5}}
EXPERTISE = {"Audi": 300}  # they've never built an F1 engine
SUPPLIERS = {2: "Mercedes", 6: "Mercedes", 7: "Ferrari", 8: RED_BULL_FORD}  # McLaren, Williams, Haas, Racing Bulls


def _set(con: sqlite3.Connection, value: str) -> None:
    ensure_tables(con)
    con.execute("INSERT OR REPLACE INTO F1Mod_Settings VALUES (?, ?)", (SETTING, value))


def _tables(con: sqlite3.Connection) -> None:
    ensure_tables(con)
    workshop.make_tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_NewMakers (MakerID INTEGER PRIMARY KEY, Name TEXT, TeamID INTEGER, StartSeason INTEGER, "
                "DebutSeason INTEGER, State TEXT, EngineDesignID INTEGER, ErsDesignID INTEGER, GearboxDesignID INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_NewMakerStats (MakerID INTEGER, PartType INTEGER, PartStat INTEGER, Value REAL, UnitValue REAL, "
                "PRIMARY KEY (MakerID, PartType, PartStat))")


# ---- before 2026 ----

def to_plan(con: sqlite3.Connection) -> bool:
    """Whether a career that's seen for the first time should get the real 2026 line-up: only if it's new, in its 2024 season."""
    if _setting(con, SETTING) is not None or not _current_season(con) == START == career_start(con):
        return False
    return con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (HONDA,)).fetchone() == (RED_BULL,)


def plan(con: sqlite3.Connection) -> None:
    """Mark a career for the real 2026 line-up, with Honda and Audi to start on their engines next season."""
    if not to_plan(con):
        return
    _tables(con)
    for number, (name, team_id) in enumerate((("Honda", ASTON_MARTIN), ("Audi", SAUBER)), start=1):
        con.execute("INSERT INTO F1Mod_NewMakers (MakerID, Name, TeamID, StartSeason, DebutSeason, State) VALUES (?, ?, ?, ?, ?, 'building')",
                    (-number, name, team_id, LATE_START, SEASON))
        development.set_traits(con, -number, TRAITS[name])
        for part, stat in DEV_STATS:
            known = EXPERTISE.get(name)
            if known is None:  # Honda take what they learned with Red Bull along
                score = _score(con, HONDA, part, stat)
                known = workshop.expertise(con, HONDA, (part, stat), score or 0)
            workshop.set_expertise(con, -number, (part, stat), known)
    _set(con, "planned")


# ---- the makers themselves ----

def _designs(con: sqlite3.Connection, maker_id: int) -> tuple[int, int, int]:
    return con.execute("SELECT EngineDesignID, ErsDesignID, GearboxDesignID FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id,)).fetchone()


def _score(con: sqlite3.Connection, maker_id: int, part: int, stat: int) -> float | None:
    row = con.execute("SELECT Value FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?", (_designs(con, maker_id)[part], stat)).fetchone()
    return row[0] if row else None


def _team_designs(con: sqlite3.Connection, team_id: int) -> list[int]:
    """The engine, ERS and gearbox a team has now. They keep their numbers, so the parts already built stay on the car."""
    found = [con.execute("SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = ?", (team_id, part)).fetchone()[0] for part, _, _ in POWERTRAIN]
    if None in found:
        raise ValueError(f"team {team_id} has no engine to take over")
    return found


def _make_masters(con: sqlite3.Connection, designs: list[int], like: tuple[int, int, int]) -> None:
    """Make a team's own designs look like a maker's, which the game keeps from season to season."""
    have = {r[1] for r in con.execute("PRAGMA table_info(Parts_Designs)")}
    copy = [c for c in ("DayCreated", "DayCompleted", "ValidFrom", "PartKnowledge") if c in have]
    for design, model in zip(designs, like):
        con.execute(f"UPDATE Parts_Designs SET {', '.join(f'{c} = m.{c}' for c in copy)} FROM (SELECT * FROM Parts_Designs WHERE DesignID = ?) m "
                    "WHERE Parts_Designs.DesignID = ?", (model, design))
        for table in ("Parts_Designs_StaffEffects", "Parts_Designs_BuildingEffects"):
            if _has_table(con, table):
                others = ", ".join(r[1] for r in con.execute(f"PRAGMA table_info({table})") if r[1] != "DesignID")
                con.execute(f"DELETE FROM {table} WHERE DesignID = ?", (design,))
                con.execute(f"INSERT INTO {table} (DesignID, {others}) SELECT ?, {others} FROM {table} WHERE DesignID = ?", (design, model))


def _enter(con: sqlite3.Connection, name: str, team_id: int, designs: list[int] | tuple[int, ...], costs_like: int, maker_id: int | None = None) -> int:
    """Put a maker in the game's list. Returns its number."""
    maker_id = maker_id or con.execute("SELECT MAX(Value) + 1 FROM Parts_Enum_EngineManufacturers").fetchone()[0]
    con.execute("INSERT INTO Parts_Enum_EngineManufacturers (Value, Name, TeamID, EngineDesignID, ErsDesignID, GearboxDesignID, Cost, StartOfSeasonUpfrontCost, "
                "StartOfSeasonMonthlyCost, StartOfSeasonMonthlyCostNumMonths) SELECT ?, ?, ?, ?, ?, ?, Cost, StartOfSeasonUpfrontCost, StartOfSeasonMonthlyCost, "
                "StartOfSeasonMonthlyCostNumMonths FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id, name, team_id, *designs, costs_like))
    return maker_id


def _own_engine(con: sqlite3.Connection, maker_id: int, team_id: int) -> None:
    """Record a works team as using its own maker this season."""
    season = _current_season(con)
    con.execute("DELETE FROM Parts_TeamHistory WHERE SeasonID = ? AND TeamID = ?", (season, team_id))
    con.execute("INSERT INTO Parts_TeamHistory (SeasonID, TeamID, EngineManufacturer) VALUES (?, ?, ?)", (season, team_id, maker_id))
    con.execute("UPDATE Parts_EnginePurchase_MonthlyPayments SET EngineManufacturerID = ? WHERE TeamID = ?", (maker_id, team_id))


def _renumber(con: sqlite3.Connection, old: int, new: int) -> None:
    """Give one maker's work on engines to another number."""
    for table in ("F1Mod_EngineProjects", "F1Mod_EngineResearch", "F1Mod_EngineDirections", "F1Mod_EngineExpertise", "F1Mod_EngineTraits", "F1Mod_EngineUpgrades"):
        if _has_table(con, table):
            con.execute(f"DELETE FROM {table} WHERE ManufacturerID = ?", (new,))
            con.execute(f"UPDATE {table} SET ManufacturerID = ? WHERE ManufacturerID = ?", (new, old))


def _remember(con: sqlite3.Connection, maker_id: int, name: str, team_id: int, start: int, season: int = SEASON) -> None:
    con.execute("DELETE FROM F1Mod_NewMakers WHERE Name = ?", (name,))
    con.execute("INSERT OR REPLACE INTO F1Mod_NewMakers VALUES (?, ?, ?, ?, ?, 'racing', ?, ?, ?)", (maker_id, name, team_id, start, season, *_designs(con, maker_id)))


# ---- 2026 ----

def debut(con: sqlite3.Connection, season: int) -> list[dict]:
    """The 2026 line-up takes its place, just before everyone's new engine is worked out. Returns what to report."""
    if season != SEASON or _setting(con, SETTING) != "planned":
        return []
    waiting = {name: number for number, name, _, _ in builders(con) if name in TRAITS}
    works = dict(con.execute("SELECT Value, TeamID FROM Parts_Enum_EngineManufacturers"))
    if works.get(HONDA) != RED_BULL or set(waiting) != {"Honda", "Audi"} or {SAUBER, ASTON_MARTIN} & set(works.values()):
        _set(con, "left alone")
        con.executemany("DELETE FROM F1Mod_NewMakers WHERE MakerID = ?", [(number,) for number in waiting.values()])
        return [{"heading": f"{SEASON} engine makers", "changes": ["This career already has different engine makers, so they stay as they are"]}]
    before = makers(con)
    average = {key: sum(_score(con, m, *key) or 0 for m, _, _ in before) / len(before) for key in DEV_STATS}
    traits, red_bull_designs = development.get_traits(con)[HONDA], _designs(con, HONDA)

    # Red Bull keep the car's parts and everything learned since 2024, under their own name
    ford = _enter(con, RED_BULL_FORD, RED_BULL, red_bull_designs, HONDA)
    _renumber(con, HONDA, ford)
    development.set_traits(con, ford, traits)
    # Honda take their engine to Aston Martin
    honda_designs = _team_designs(con, ASTON_MARTIN)
    for source, target in zip(red_bull_designs, honda_designs):
        _copy_stats(con, source, target)
    _make_masters(con, honda_designs, red_bull_designs)
    con.execute("UPDATE Parts_Enum_EngineManufacturers SET TeamID = ?, EngineDesignID = ?, ErsDesignID = ?, GearboxDesignID = ? WHERE Value = ?",
                (ASTON_MARTIN, *honda_designs, HONDA))
    _renumber(con, waiting["Honda"], HONDA)
    # Audi arrive
    audi_designs = _team_designs(con, SAUBER)
    for source, target in zip(red_bull_designs, audi_designs):
        _copy_stats(con, source, target)
    _make_masters(con, audi_designs, red_bull_designs)
    audi = _enter(con, "Audi", SAUBER, audi_designs, HONDA)
    _renumber(con, waiting["Audi"], audi)

    for maker_id in (ford, audi):  # neither has an old engine of its own to build on, so they start from the middle
        for (part, stat), score in average.items():
            move_stat(con, _designs(con, maker_id)[part], part, stat, shown_value(stat, score))
        if _has_table(con, "F1Mod_ElectricPower"):
            con.execute("DELETE FROM F1Mod_ElectricPower WHERE ManufacturerID = ?", (maker_id,))
    for maker_id, name, team_id, start in ((ford, RED_BULL_FORD, RED_BULL, START), (HONDA, "Honda", ASTON_MARTIN, LATE_START), (audi, "Audi", SAUBER, LATE_START)):
        _own_engine(con, maker_id, team_id)
        _remember(con, maker_id, name, team_id, start)

    from . import contracts  # it needs this file too
    changes = ["Red Bull now make their own engine with Ford", "Honda move to Aston Martin", "Audi arrive with Sauber"]
    if _current_season(con) == SEASON:  # later on, the teams have moved on by themselves
        player = con.execute("SELECT TeamID FROM Player").fetchone()[0]
        numbers = {name: number for number, name, _ in makers(con)}
        for team_id, name in SUPPLIERS.items():
            if team_id != player and name in numbers:
                set_supplier(con, team_id, numbers[name])
                contracts.real_deal(con, team_id, numbers[name])
        changes.append("Mercedes supply McLaren and Williams, Ferrari supply Haas and Red Bull Ford supply Racing Bulls"
                       + (", except for your team, which keeps the engine you chose" if player in SUPPLIERS else ""))
    _set(con, "done")
    keep(con)
    for team_id in (RED_BULL, SAUBER, ASTON_MARTIN):
        match_editor(con, team_id)
    return [{"heading": f"{SEASON} engine makers", "changes": changes}]


def arrive(con: sqlite3.Connection, number: int, name: str, team_id: int, started: int, season: int) -> int:
    """A builder's engine is ready: its team becomes a works team. It starts from the middle, because there's no old engine to build on. Returns its new number."""
    others = makers(con)
    average = {key: sum(_score(con, m, *key) or 0 for m, _, _ in others) / len(others) for key in DEV_STATS}
    cheapest = con.execute("SELECT Value FROM Parts_Enum_EngineManufacturers ORDER BY Cost, Value LIMIT 1").fetchone()[0]
    designs = _team_designs(con, team_id)
    _make_masters(con, designs, _designs(con, cheapest))
    new = _enter(con, name, team_id, designs, cheapest)
    _renumber(con, number, new)
    for (part, stat), score in average.items():
        move_stat(con, designs[part], part, stat, shown_value(stat, score))
    con.execute("DELETE FROM F1Mod_NewMakers WHERE MakerID = ?", (number,))
    _own_engine(con, new, team_id)
    _remember(con, new, name, team_id, started, season)
    match_editor(con, team_id)
    return new


# ---- afterwards ----

def engines_then(con: sqlite3.Connection) -> dict[tuple[int, int], str]:
    """{(season, team): the engine it had} where the game's own record has another name now: a maker taken over since, or an engine on hold."""
    found = {}
    if _has_table(con, "F1Mod_MakerNames"):
        for maker_id, name, last in con.execute("SELECT MakerID, Name, LastSeason FROM F1Mod_MakerNames ORDER BY LastSeason DESC").fetchall():
            found |= {(s, t): name for s, t in con.execute("SELECT SeasonID, TeamID FROM Parts_TeamHistory WHERE EngineManufacturer = ? AND SeasonID <= ?", (maker_id, last))}
    if _has_table(con, "F1Mod_OnHoldHistory"):
        found |= {(s, t): name for s, t, name in con.execute("SELECT h.SeasonID, h.TeamID, n.Name FROM F1Mod_OnHoldHistory h JOIN F1Mod_NewMakers n ON n.MakerID = h.MakerID")}
    return found


def _racing(con: sqlite3.Connection) -> list[tuple]:
    if not _has_table(con, "F1Mod_NewMakers"):
        return []
    return con.execute("SELECT MakerID, Name, TeamID, EngineDesignID, ErsDesignID, GearboxDesignID FROM F1Mod_NewMakers WHERE State = 'racing' ORDER BY MakerID").fetchall()


def first_engines(con: sqlite3.Connection, season: int) -> set[int]:
    """Makers whose very first engine races this season. Honda have built plenty."""
    if not _has_table(con, "F1Mod_NewMakers"):
        return set()
    return {m for m, in con.execute("SELECT MakerID FROM F1Mod_NewMakers WHERE State = 'racing' AND DebutSeason = ? AND Name != 'Honda'", (season,))}


def keep(con: sqlite3.Connection) -> None:
    """Write down the new makers' engines as they are now, in case they have to be put back."""
    for maker_id, _, _, *designs in _racing(con):
        con.execute("DELETE FROM F1Mod_NewMakerStats WHERE MakerID = ?", (maker_id,))
        for part, design in enumerate(designs):
            con.execute("INSERT INTO F1Mod_NewMakerStats SELECT ?, ?, PartStat, Value, UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ?", (maker_id, part, design))


def lost(con: sqlite3.Connection) -> list[str]:
    """New makers the game has dropped or changed, by name."""
    names = []
    for maker_id, name, team_id, *designs in _racing(con):
        row = con.execute("SELECT Name, TeamID, EngineDesignID, ErsDesignID, GearboxDesignID FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id,)).fetchone()
        there = con.execute(f"SELECT COUNT(DISTINCT DesignID) FROM Parts_Designs_StatValues WHERE DesignID IN ({', '.join('?' * len(designs))})", designs).fetchone()[0]
        supplier = con.execute("SELECT EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ? AND TeamID = ?", (_current_season(con), team_id)).fetchone()
        newest = _team_designs(con, team_id)
        if row != (name, team_id, *designs) or there < len(designs) or supplier != (maker_id,) or newest != designs:
            names.append(name)
    return names


def repair(con: sqlite3.Connection) -> list[dict]:
    """Put back whatever the game dropped, with the engine it had. Returns what to report."""
    missing = lost(con)
    if not missing:
        return []
    model = next(d for m, _, d in makers(con) if m not in {r[0] for r in _racing(con)})  # one of the game's own
    for maker_id, name, team_id, *old in _racing(con):
        if name not in missing:
            continue
        designs = _team_designs(con, team_id)  # what's on the car now, whether that's the old design or a new one
        for part, design in enumerate(designs):
            if design == old[part]:
                continue  # still its own, with whatever has been changed since
            for stat, value, unit in con.execute("SELECT PartStat, Value, UnitValue FROM F1Mod_NewMakerStats WHERE MakerID = ? AND PartType = ?", (maker_id, part)).fetchall():
                con.execute("UPDATE Parts_Designs_StatValues SET Value = ?, UnitValue = ? WHERE DesignID = ? AND PartStat = ?", (value, unit, design, stat))
        _make_masters(con, designs, (model[0], model[1], model[2]))
        if con.execute("SELECT 1 FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id,)).fetchone():
            con.execute("UPDATE Parts_Enum_EngineManufacturers SET Name = ?, TeamID = ?, EngineDesignID = ?, ErsDesignID = ?, GearboxDesignID = ? WHERE Value = ?",
                        (name, team_id, *designs, maker_id))
        else:
            _enter(con, name, team_id, designs, next(m for m, _, _ in makers(con)), maker_id)
        con.execute("UPDATE F1Mod_NewMakers SET EngineDesignID = ?, ErsDesignID = ?, GearboxDesignID = ? WHERE MakerID = ?", (*designs, maker_id))
        _own_engine(con, maker_id, team_id)
        match_editor(con, team_id)
    return [{"heading": "Engine makers", "changes": [f"{name} put back in place after the season change" for name in missing]}]
