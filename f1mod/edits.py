"""Small, named edits to a save database. Each returns a plain-English summary of what it did."""
from __future__ import annotations

import sqlite3

POWERTRAIN = ((0, "EngineDesignID", "engine"), (1, "ErsDesignID", "ERS"), (2, "GearboxDesignID", "gearbox"))


def set_part_stat(con: sqlite3.Connection, design_id: int, stat: int,
                  unit_value: float, value: float) -> tuple[float, float]:
    """Set one stat of a part design. Returns the old (UnitValue, Value).

    Stat numbers are from Parts_Enum_Stats (10 = Power, see docs/db-map.md).
    """
    before = con.execute(
        "SELECT UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?",
        (design_id, stat)).fetchone()
    if before is None:
        raise ValueError(f"design {design_id} has no stat {stat}")
    con.execute(
        "UPDATE Parts_Designs_StatValues SET UnitValue = ?, Value = ? WHERE DesignID = ? AND PartStat = ?",
        (unit_value, value, design_id, stat))
    return before


# Limits for money values the game doesn't limit itself. Generous, but they stop typos like an extra zero.
MONEY_LIMITS = {
    "prize_pool": (0, 5_000_000_000),
    "entry_fee": (0, 100_000_000),
    "board_payment": (0, 1_000_000_000),
    "balance": (-1_000_000_000, 10_000_000_000),
}
RESOURCE_LIMIT = (0, 1000)  # wind tunnel or CFD blocks for one position


def _money(value: int) -> str:
    sign = "-" if value < 0 else ""
    value = abs(value)
    return f"{sign}${value / 1_000_000:,.1f}M" if value >= 1_000_000 else f"{sign}${value:,}"


def _check(name: str, value: float, low: float, high: float) -> None:
    if not low <= value <= high:
        raise ValueError(f"{name} must be between {low:,} and {high:,} (got {value:,})")


def _current_season(con: sqlite3.Connection) -> int:
    return con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]


def set_rule(con: sqlite3.Connection, name: str, value: int) -> list[str]:
    """Set a rule in Regulations_Enum_Changes, within the game's own Min/Max."""
    row = con.execute("SELECT CurrentValue, MinValue, MaxValue FROM Regulations_Enum_Changes WHERE Name = ?",
                      (name,)).fetchone()
    if row is None:
        raise ValueError(f"no rule called {name}")
    current, low, high = row
    if value != int(value):
        raise ValueError(f"{name} must be a whole number")
    _check(name, value, low, high)
    if int(value) == current:
        return []
    con.execute("UPDATE Regulations_Enum_Changes SET CurrentValue = ? WHERE Name = ?", (int(value), name))
    from .queries import RULE_LABELS
    show = _money if name == "SpendingCap" else (lambda v: f"{v:,}")
    return [f"{RULE_LABELS.get(name, name)}: {show(current)} → {show(int(value))}"]


def set_season_money(con: sqlite3.Connection, prize_pool: int | None = None, entry_base: int | None = None,
                     entry_per_point_first: int | None = None, entry_per_point_other: int | None = None) -> list[str]:
    """Change the current season's prize pot and entry fees (None leaves a value alone)."""
    season = _current_season(con)
    fields = (("PrizePool", "Prize pot", prize_pool, "prize_pool"),
              ("EntryBaseFee", "Entry fee (base)", entry_base, "entry_fee"),
              ("EntryPerPointFirst", "Entry fee per point (champions)", entry_per_point_first, "entry_fee"),
              ("EntryPerPointOther", "Entry fee per point (others)", entry_per_point_other, "entry_fee"))
    summary = []
    for column, label, value, limit in fields:
        if value is None:
            continue
        _check(label, value, *MONEY_LIMITS[limit])
        old = con.execute(f"SELECT {column} FROM Seasons WHERE SeasonID = ?", (season,)).fetchone()[0]
        if int(value) != old:
            con.execute(f"UPDATE Seasons SET {column} = ? WHERE SeasonID = ?", (int(value), season))
            summary.append(f"{label} {season}: {_money(old)} → {_money(int(value))}")
    return summary


def set_prize_split(con: sqlite3.Connection, shares: dict[int, float]) -> list[str]:
    """Set the share of the prize pot for each finishing position, in the split table in use.

    Shares are fractions (0.13 = 13%). The full table must add up to 100%.
    """
    system = con.execute("SELECT CurrentValue FROM Regulations_Enum_Changes WHERE Name = 'PrizeShare'").fetchone()[0]
    table = dict(con.execute("SELECT FinishPosition, PrizeShare FROM Regulations_NonTechnical_PrizeShare "
                             "WHERE DistributionSystem = ?", (system,)))
    unknown = set(shares) - set(table)
    if unknown:
        raise ValueError(f"no finishing position {sorted(unknown)} in the prize table")
    for pos, share in shares.items():
        _check(f"P{pos} share", share, 0, 1)
    new_table = {**table, **{p: s for p, s in shares.items() if abs(s - table[p]) > 1e-6}}
    total = sum(new_table.values())
    if abs(total - 1) > 0.0005:
        raise ValueError(f"the prize split must add up to 100% (it adds up to {total * 100:.1f}%)")
    summary = []
    for pos in sorted(new_table):
        if new_table[pos] != table[pos]:
            con.execute("UPDATE Regulations_NonTechnical_PrizeShare SET PrizeShare = ? "
                        "WHERE DistributionSystem = ? AND FinishPosition = ?", (new_table[pos], system, pos))
            summary.append(f"Prize share P{pos}: {table[pos] * 100:.1f}% → {new_table[pos] * 100:.1f}%")
    return summary


def set_board_payment(con: sqlite3.Connection, target_pos: int, amount: int) -> list[str]:
    """The yearly budget the board pays when it expects `target_pos`."""
    _check(f"Board payment for P{target_pos}", amount, *MONEY_LIMITS["board_payment"])
    row = con.execute("SELECT Budget FROM Board_Payments WHERE SeasonExpectation = ?", (target_pos,)).fetchone()
    if row is None:
        raise ValueError(f"no board payment for P{target_pos}")
    if int(amount) == row[0]:
        return []
    con.execute("UPDATE Board_Payments SET Budget = ? WHERE SeasonExpectation = ?", (int(amount), target_pos))
    return [f"Board payment for P{target_pos}: {_money(row[0])} → {_money(int(amount))}"]


def set_balance(con: sqlite3.Connection, team_id: int, amount: int) -> list[str]:
    """Set a team's bank balance."""
    _check("Balance", amount, *MONEY_LIMITS["balance"])
    row = con.execute("SELECT b.Balance, t.TeamName FROM Finance_TeamBalance b JOIN Teams t ON t.TeamID = b.TeamID "
                      "WHERE b.TeamID = ?", (team_id,)).fetchone()
    if row is None:
        raise ValueError(f"no balance for team {team_id}")
    if int(amount) == row[0]:
        return []
    con.execute("UPDATE Finance_TeamBalance SET Balance = ? WHERE TeamID = ?", (int(amount), team_id))
    return [f"Balance: {_money(row[0])} → {_money(int(amount))}"]


def set_part_resources(con: sqlite3.Connection, package: int, position: int,
                       wind_tunnel: int, cfd: int) -> list[str]:
    """Wind tunnel and CFD blocks for one championship position in one allowance table."""
    for label, value in (("Wind tunnel", wind_tunnel), ("CFD", cfd)):
        if value != int(value):
            raise ValueError(f"{label} must be a whole number")
        _check(f"{label} for P{position}", value, *RESOURCE_LIMIT)
    row = con.execute("SELECT WindTunnelBlocks, CfdBlocks FROM Regulations_NonTechnical_PartResources "
                      "WHERE ResourcePackage = ? AND StandingPos = ?", (package, position)).fetchone()
    if row is None:
        raise ValueError(f"no allowance table {package} row for P{position}")
    if (int(wind_tunnel), int(cfd)) == tuple(row):
        return []
    con.execute("UPDATE Regulations_NonTechnical_PartResources SET WindTunnelBlocks = ?, CfdBlocks = ? "
                "WHERE ResourcePackage = ? AND StandingPos = ?", (int(wind_tunnel), int(cfd), package, position))
    return [f"Table {package} P{position}: wind tunnel {row[0]} → {int(wind_tunnel)}, CFD {row[1]} → {int(cfd)}"]


# How a shown stat (UnitValue) maps to the game's internal score (Value): (shown value at score 0,
# shown value at score 1000), straight line in between. Worked out from the game's own parts in
# several careers; every engine stat fits exactly. The game's own screens go by the score, so UnitValue
# can be wrong without showing: f1dbeditor.com writes 75 and 100 for Renault's ERS and gearbox durability
# where the game shows 60 and 70. That's why shown values are always worked out from the score here.
STAT_SCALE = {
    (0, 10): (80, 100),   # engine power
    (0, 6): (50, 100),    # engine fuel efficiency
    (0, 14): (60, 80),    # engine operational range
    (1, 15): (50, 70),    # ERS durability
    (2, 15): (50, 70),    # gearbox durability
}
STAT_NAMES = {(0, 10): "Power", (0, 6): "Fuel efficiency", (0, 14): "Operational range",
              (1, 15): "ERS durability", (2, 15): "Gearbox durability"}
SCORE_LIMIT = (0, 1000)  # every engine, ERS and gearbox stat in the game's own careers stays in this range


def stat_score(part_type: int, stat: int, shown: float) -> float:
    """The internal score for a shown stat value."""
    at_zero, at_thousand = STAT_SCALE[(part_type, stat)]
    return (shown - at_zero) / (at_thousand - at_zero) * 1000


def shown_value(stat: int, score: float) -> float:
    """What the game shows for a powertrain stat with this score."""
    low, high = next(ends for (_, s), ends in STAT_SCALE.items() if s == stat)  # ERS and gearbox durability share one
    return round(low + score * (high - low) / 1000, 4)


def score_per_point(part_type: int, stat: int) -> float:
    """How much the internal score moves for one point of the shown value."""
    at_zero, at_thousand = STAT_SCALE[(part_type, stat)]
    return 1000 / (at_thousand - at_zero)


def shown_limits(part_type: int, stat: int) -> tuple[float, float]:
    """The lowest and highest shown values this part can have while its score stays within 0-1000."""
    return STAT_SCALE[(part_type, stat)]


def move_stat(con: sqlite3.Connection, design: int, part_type: int, stat: int, new: float) -> None:
    """Set a stat's shown value and the score that goes with it."""
    con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = ?, Value = ? WHERE DesignID = ? AND PartStat = ?",
                (new, stat_score(part_type, stat, new), design, stat))


def match_editor(con: sqlite3.Connection, team_id: int | None = None) -> None:
    """Keep f1dbeditor.com's own copy of the engines the same as the real ones.

    A save made with that editor holds a trigger that, on the first day of every season, overwrites every car's engine
    with the copy in Custom_Engines_Stats. Left alone, it would undo a season of development. It reads the ERS from the
    design after the gearbox's, so the two are stored the other way round. Engines added with the editor are left alone,
    and makers the editor doesn't know get their own copy.
    Pass a team to also move it to its current supplier in the editor's list.
    """
    tables = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE name IN ('Custom_Engines_Stats', 'Custom_Engine_Allocations')")}
    if "Custom_Engines_Stats" in tables:
        for engine, ers, gearbox in con.execute("SELECT EngineDesignID, ErsDesignID, GearboxDesignID FROM Parts_Enum_EngineManufacturers").fetchall():
            known = con.execute("SELECT 1 FROM Custom_Engines_Stats WHERE engineId = ?", (engine,)).fetchone()
            for master, copy in ((engine, engine), (ers, engine + 2), (gearbox, engine + 1)):
                if not known:
                    con.execute("INSERT INTO Custom_Engines_Stats (engineId, designId, partStat, unitValue, Value) "
                                "SELECT ?, ?, PartStat, UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ?", (engine, copy, master))
                con.execute("UPDATE Custom_Engines_Stats SET unitValue = s.UnitValue, Value = s.Value FROM Parts_Designs_StatValues s "
                            "WHERE Custom_Engines_Stats.engineId = ? AND Custom_Engines_Stats.designId = ? AND s.DesignID = ? AND s.PartStat = Custom_Engines_Stats.partStat", (engine, copy, master))
    if team_id is not None and "Custom_Engine_Allocations" in tables:
        con.execute("UPDATE Custom_Engine_Allocations SET engineId = m.EngineDesignID FROM Parts_TeamHistory h JOIN Parts_Enum_EngineManufacturers m "
                    "ON m.Value = h.EngineManufacturer WHERE h.TeamID = ? AND h.SeasonID = ? AND Custom_Engine_Allocations.teamId = h.TeamID",
                    (team_id, _current_season(con)))


def set_engine_stats(con: sqlite3.Connection, maker_id: int, stats: dict[tuple[int, int], float]) -> list[str]:
    """Change an engine manufacturer's stats, for the works team and every customer team.

    `stats` maps (part type, stat) to the shown value, e.g. {(0, 10): 92} for power 92.
    Stats that already have that value are left alone.
    """
    maker = con.execute("SELECT Name, EngineDesignID, ErsDesignID, GearboxDesignID "
                        "FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id,)).fetchone()
    if maker is None:
        raise ValueError(f"no engine manufacturer {maker_id}")
    name, *masters = maker
    master_for = dict(zip((0, 1, 2), masters))
    season = _current_season(con)
    works = {r[0] for r in con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers")}
    customers = [t for (t,) in con.execute("SELECT TeamID FROM Parts_TeamHistory WHERE SeasonID = ? "
                                           "AND EngineManufacturer = ?", (season, maker_id)) if t not in works]
    summary = []
    for (part_type, stat), shown in sorted(stats.items()):
        if (part_type, stat) not in STAT_SCALE:
            raise ValueError(f"stat {stat} of part type {part_type} can't be edited")
        label = STAT_NAMES[(part_type, stat)]
        master = master_for[part_type]
        old = con.execute("SELECT UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?",
                          (master, stat)).fetchone()
        if old is None:
            raise ValueError(f"{name} has no {label} stat")
        old = (shown_value(stat, old[1]), old[1])
        if abs(old[0] - shown) < 1e-9:
            continue
        low, high = shown_limits(part_type, stat)
        if not low - 1e-6 <= shown <= high + 1e-6:
            raise ValueError(f"{name} {label} must be between {low:g} and {high:g} (the game's own range)")
        move_stat(con, master, part_type, stat, shown)
        new_value = con.execute("SELECT UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ? "
                                "AND PartStat = ?", (master, stat)).fetchone()
        copies = 0
        for team_id in customers:
            row = con.execute("SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = ?",
                              (team_id, part_type)).fetchone()
            if row[0] is not None:  # customers get an exact copy, like the game's own customer parts
                con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = ?, Value = ? WHERE DesignID = ? "
                            "AND PartStat = ?", (*new_value, row[0], stat))
                copies += 1
        summary.append(f"{label}: {old[0]:g} → {shown:g} ({copies} customer team{'s' if copies != 1 else ''} too)")
    if summary:
        match_editor(con)
    return summary


def _copy_stats(con: sqlite3.Connection, source: int, target: int) -> None:
    """Make design `target` carry exactly the stats of design `source`."""
    cols = [r[1] for r in con.execute("PRAGMA table_info(Parts_Designs_StatValues)") if r[1] != "DesignID"]
    col_list = ", ".join(f'"{c}"' for c in cols)
    con.execute("DELETE FROM Parts_Designs_StatValues WHERE DesignID = ?", (target,))
    con.execute(f'INSERT INTO Parts_Designs_StatValues ("DesignID", {col_list}) '
                f"SELECT ?, {col_list} FROM Parts_Designs_StatValues WHERE DesignID = ?", (target, source))


def set_supplier(con: sqlite3.Connection, team_id: int, maker_id: int) -> list[str]:
    """Make `maker_id` a customer team's engine supplier for the current season.

    Changes, together, so they always agree:
      - the season's supplier record (the name shown in game),
      - who the team's remaining engine payments go to,
      - the stats of the team's engine, ERS and gearbox (copied from the supplier's own designs).
    """
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    team = con.execute("SELECT TeamName FROM Teams WHERE TeamID = ?", (team_id,)).fetchone()
    maker = con.execute("SELECT Name, TeamID, EngineDesignID, ErsDesignID, GearboxDesignID "
                        "FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (maker_id,)).fetchone()
    if team is None:
        raise ValueError(f"no team {team_id}")
    if maker is None:
        raise ValueError(f"no engine manufacturer {maker_id}")
    works_teams = {r[0] for r in con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers")}
    if team_id in works_teams:
        raise ValueError("works teams always use their own engine")
    maker_name, _, *masters = maker

    old = con.execute("SELECT m.Name FROM Parts_TeamHistory h JOIN Parts_Enum_EngineManufacturers m "
                      "ON m.Value = h.EngineManufacturer WHERE h.SeasonID = ? AND h.TeamID = ?",
                      (season, team_id)).fetchone()
    if old:
        con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = ? WHERE SeasonID = ? AND TeamID = ?",
                    (maker_id, season, team_id))
    else:
        con.execute("INSERT INTO Parts_TeamHistory (SeasonID, TeamID, EngineManufacturer) VALUES (?, ?, ?)",
                    (season, team_id, maker_id))
    if old and old[0] == maker_name:
        summary = [f"{season} supplier stays {maker_name}"]
    else:
        summary = [f"{season} supplier: {old[0] if old else 'none'} → {maker_name}"]
    match_editor(con, team_id)

    paid = con.execute("UPDATE Parts_EnginePurchase_MonthlyPayments SET EngineManufacturerID = ? WHERE TeamID = ?",
                       (maker_id, team_id)).rowcount
    if paid:
        summary.append(f"Remaining engine payments now go to {maker_name}")

    for (part_type, _, label), master in zip(POWERTRAIN, masters):
        row = con.execute("SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = ?",
                          (team_id, part_type)).fetchone()
        if row[0] is None:
            raise ValueError(f"team {team_id} has no {label} design")
        _copy_stats(con, master, row[0])
    summary.append(f"Engine, ERS and gearbox stats match the {maker_name} engine")
    return summary
