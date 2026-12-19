"""Small, named edits to a save database."""
from __future__ import annotations

import sqlite3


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
