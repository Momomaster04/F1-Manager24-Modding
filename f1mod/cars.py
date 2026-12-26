"""What is on every team's two cars right now, part by part and stat by stat. View only.

Stats belong to a part's design, and every copy of the part shares them. Scores are the same summary as on
the R&D page: the plain average of a part's performance stats, out of 100, and not a number the game uses.
"""
from __future__ import annotations

import sqlite3

from .queries import DURABILITY, f1_teams, team_colours, team_names
from .rnd import CAR_PARTS, CAR_STATS

SHORT = {7: "Low speed", 8: "Med speed", 9: "High speed", 4: "Drag", 3: "DRS", 0: "Front air", 13: "Mid air",
         1: "Dirty air", 5: "Cooling", 2: "Tyres", DURABILITY: "Durability"}


def _mean(values: list[float]) -> float | None:
    return sum(values) / len(values) if values else None


def _shade(rows: list[dict], columns: list) -> None:
    """Mark every cell from 1 (the lowest in its column) to 5 (the highest)."""
    for key in columns:
        cells = [r["cells"][key] for r in rows if key in r["cells"]]
        low, high = min((c["value"] for c in cells), default=0), max((c["value"] for c in cells), default=0)
        for c in cells:
            c["level"] = 1 + min(4, int(5 * (c["value"] - low) / (high - low))) if high > low else 3


def overview(con: sqlite3.Connection, part: int | None = None) -> dict:
    """Scores per part, and every stat for the whole car or for one part."""
    part = part if part in CAR_PARTS else None
    stats: dict[int, dict[int, float]] = {}  # {design: {stat: value}}
    fitted: dict[int, dict[int, list[int]]] = {}  # {team: {part: [design on each car]}}
    for team, kind, design in con.execute("SELECT TeamID, PartType, DesignID FROM Parts_CarLoadout "
                                          "WHERE PartType BETWEEN 3 AND 8 AND DesignID IS NOT NULL ORDER BY TeamID, LoadoutID"):
        fitted.setdefault(team, {}).setdefault(kind, []).append(design)
    for design, stat, value in con.execute(
            "SELECT DesignID, PartStat, Value FROM Parts_Designs_StatValues "
            "WHERE DesignID IN (SELECT DesignID FROM Parts_CarLoadout WHERE PartType BETWEEN 3 AND 8)"):
        stats.setdefault(design, {})[stat] = value / 10

    def cell(designs: list[int], score) -> dict | None:
        """The two cars' average, with both numbers if they carry different designs."""
        each = [v for v in (score(d) for d in designs) if v is not None]
        return {"value": _mean(each), "each": each if len(set(designs)) > 1 else None} if each else None

    names, colours = team_names(con), team_colours(con)
    by_part, by_stat = [], []
    for t in f1_teams(con):
        mine = {k: d for k, d in fitted.get(t, {}).items() if any(design in stats for design in d)}
        if not mine:
            continue
        team = {"id": t, "name": names[t].strip(), "colour": colours.get(t, "#888888")}
        parts = {k: cell(d, lambda x: _mean([v for s, v in stats.get(x, {}).items() if s != DURABILITY])) for k, d in mine.items()}
        parts = {k: c for k, c in parts.items() if c}
        by_part.append({**team, "cells": {**parts, "all": {"value": _mean([c["value"] for c in parts.values()]), "each": None}}})
        cells = {}
        for stat in CAR_STATS:
            found = [c for k, d in mine.items() if part in (None, k) and (c := cell(d, lambda x: stats.get(x, {}).get(stat)))]
            if found:
                cells[stat] = {"value": _mean([c["value"] for c in found]), "each": found[0]["each"] if part else None}
        by_stat.append({**team, "cells": cells, "score": parts[part]["value"] if part in parts else _mean([c["value"] for c in parts.values()])})
    present = [s for s in CAR_STATS if any(s in r["cells"] for r in by_stat)]
    _shade(by_part, ["all", *CAR_PARTS])
    _shade(by_stat, present)
    by_part.sort(key=lambda r: (-r["cells"]["all"]["value"], r["name"]))
    by_stat.sort(key=lambda r: (-r["score"], r["name"]))
    return {"view": "cars", "part": part, "part_name": CAR_PARTS.get(part, "Whole car"), "parts": CAR_PARTS,
            "stats": {s: (SHORT[s], CAR_STATS[s]) for s in present}, "by_part": by_part, "by_stat": by_stat,
            "player_team": con.execute("SELECT TeamID FROM Player").fetchone()[0]}