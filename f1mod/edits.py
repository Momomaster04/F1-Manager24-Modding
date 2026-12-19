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
