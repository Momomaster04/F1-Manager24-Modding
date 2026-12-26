"""What is on every team's two cars right now, part by part and stat by stat, and editing it.

Stats belong to a part's design, and every copy of the part shares them. Scores are the same summary as on
the R&D page: the plain average of a part's performance stats, out of 100, and not a number the game uses.
"""
from __future__ import annotations

import sqlite3

from .queries import DURABILITY, f1_teams, team_colours, team_names
from .rnd import CAR_PARTS, CAR_STATS
from .transfers import no_race_weekend

SHORT = {7: "Low speed", 8: "Med speed", 9: "High speed", 4: "Drag", 3: "DRS", 0: "Front air", 13: "Mid air",
         1: "Dirty air", 5: "Cooling", 2: "Tyres", DURABILITY: "Durability"}
# What the game shows (UnitValue) at a score of 0 and of 100, straight line in between. Worked out from every part in
# five of the game's own careers. Any stat not listed is shown as the score itself.
DOWNFORCE_G = {7: (3, 5), 8: (5, 7), 9: (7, 8)}
DURABILITY_RANGE = {3: (3800, 6500), 4: (1250, 4000), 5: (1650, 4600), 6: (2750, 5500), 7: (2100, 5000), 8: (1700, 4100)}  # by part
LIMITS = ((10, 100), (0, 100))  # performance stats, durability
CLOSER_STEPS = (0, 10, 25, 50, 75, 100)  # percent
BIGGEST_ADJUSTMENT = 10  # points out of 100, on every stat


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


def _scale(part: int, stat: int) -> tuple[int, int] | None:
    return DURABILITY_RANGE[part] if stat == DURABILITY else DOWNFORCE_G.get(stat)


def car(con: sqlite3.Connection, team_id: int) -> dict | None:
    """Every fitted design of one team, one column each, for the edit page. None if it isn't an F1 team with a car."""
    if team_id not in f1_teams(con):
        return None
    on_cars: dict[int, dict[int, list[int]]] = {}  # {part: {design: [cars]}}
    for loadout, part, design in con.execute("SELECT LoadoutID, PartType, DesignID FROM Parts_CarLoadout WHERE TeamID = ? "
                                             "AND PartType BETWEEN 3 AND 8 AND DesignID IS NOT NULL ORDER BY PartType, LoadoutID", (team_id,)):
        on_cars.setdefault(part, {}).setdefault(design, []).append(loadout)
    columns = []
    for part, designs in on_cars.items():
        for design, loadouts in designs.items():
            stats = {s: {"score": v / 10, "scale": _scale(part, s)} for s, v in con.execute(
                "SELECT PartStat, Value FROM Parts_Designs_StatValues WHERE DesignID = ?", (design,)) if s in CAR_STATS}
            if stats:
                cars = f"Car {loadouts[0]}" if len(designs) > 1 else ""
                columns.append({"design": design, "part": part, "name": CAR_PARTS[part], "cars": cars, "stats": stats,
                                "label": f"{CAR_PARTS[part]} ({cars.lower()})" if cars else CAR_PARTS[part]})
    if not columns:
        return None
    return {"view": "car", "team": {"id": team_id, "name": team_names(con)[team_id].strip()}, "columns": columns,
            "stats": {s: n for s, n in CAR_STATS.items() if any(s in c["stats"] for c in columns)},
            "split": any(c["cars"] for c in columns), "limits": LIMITS, "durability": DURABILITY}


def _write(con: sqlite3.Connection, design: int, stat: int, score: float, scale: tuple[int, int]) -> None:
    """Store a score (0-100) in both of the save's forms."""
    unit = round(scale[0] + (scale[1] - scale[0]) * score / 100, 2)
    con.execute("UPDATE Parts_Designs_StatValues SET Value = ?, UnitValue = ? WHERE DesignID = ? AND PartStat = ?",
                (score * 10, unit, design, stat))


def set_stats(con: sqlite3.Connection, team_id: int, scores: dict[tuple[int, int], float]) -> list[str]:
    """Change stats of the designs on a team's cars: {(design, stat): score out of 100}. Checks everything first."""
    data = car(con, team_id)
    if data is None:
        raise ValueError("this team has no car in the save")
    columns = {c["design"]: c for c in data["columns"]}
    changes = []
    for (design, stat), score in scores.items():
        column = columns.get(design)
        if column is None or stat not in column["stats"]:
            raise ValueError("that part isn't on this team's cars any more. Go back and open the page again")
        low, high = LIMITS[stat == DURABILITY]
        label, old = f"{column['label']} {CAR_STATS[stat].lower()}", column["stats"][stat]["score"]
        digits = 0 if stat == DURABILITY else 1
        if round(score, digits) == round(old, digits):
            continue  # unchanged on the page, so keep the exact value
        if not low <= score <= high:
            raise ValueError(f"{label} must be between {low} and {high} (got {score:g})")
        if stat == DURABILITY and score % 10:
            raise ValueError(f"{label} must be a multiple of 10 (got {score:g})")
        changes.append((design, stat, score, f"{label}: {old:.{digits}f} → {score:.{digits}f}", column["stats"][stat]["scale"] or (0, 100)))
    if changes:
        no_race_weekend(con)
    for design, stat, score, _, scale in changes:
        _write(con, design, stat, score, scale)
    return [line for *_, line, _ in changes]


def _car_scores(con: sqlite3.Connection) -> dict[int, float]:
    return {t["id"]: t["cells"]["all"]["value"] for t in overview(con)["by_part"]}


def balance_view(con: sqlite3.Connection) -> dict:
    data = overview(con)
    return {"view": "balance", "steps": CLOSER_STEPS, "limit": BIGGEST_ADJUSTMENT, "player_team": data["player_team"],
            "teams": [{**{k: t[k] for k in ("id", "name", "colour")}, "score": t["cells"]["all"]["value"]} for t in data["by_part"]]}


def balance(con: sqlite3.Connection, closer: int = 0, adjust: dict[int, float] | None = None, lasting: bool = True) -> list[str]:
    """Pull every stat `closer` percent towards the grid's average for that part, then add each team's adjustment.

    A new design's stats start from Parts_TeamExpertise (checked on every design in the game's own careers), and a
    design still being worked on already has them. `lasting` moves both by the same amount as the fitted part.
    """
    adjust = {t: a for t, a in (adjust or {}).items() if a}
    before = _car_scores(con)
    if closer not in CLOSER_STEPS:
        raise ValueError("no such step for bringing the grid closer")
    names = team_names(con)
    for team, points in adjust.items():
        if team not in before:
            raise ValueError("that team has no car in the save")
        if not -BIGGEST_ADJUSTMENT <= points <= BIGGEST_ADJUSTMENT:
            raise ValueError(f"{names[team].strip()}'s boost or penalty must be between -{BIGGEST_ADJUSTMENT} and {BIGGEST_ADJUSTMENT} (got {points:g})")
    if not closer and not adjust:
        return []
    no_race_weekend(con)

    fitted: dict[tuple[int, int], dict[int, list[tuple[int, float]]]] = {}  # {(part, stat): {team: [(design, score) per car]}}
    for team, part, design, stat, value in con.execute(
            "SELECT l.TeamID, l.PartType, l.DesignID, s.PartStat, s.Value FROM Parts_CarLoadout l "
            "JOIN Parts_Designs_StatValues s ON s.DesignID = l.DesignID WHERE l.PartType BETWEEN 3 AND 8 AND s.PartStat != ?", (DURABILITY,)):
        if team in before:
            fitted.setdefault((part, stat), {}).setdefault(team, []).append((design, value / 10))
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    low, high = LIMITS[0]
    for (part, stat), teams in fitted.items():
        scale = _scale(part, stat) or (0, 100)
        means = {team: _mean([score for _, score in cars]) for team, cars in teams.items()}
        average = _mean(list(means.values()))
        for team, cars in teams.items():
            move = closer / 100 * (average - means[team]) + adjust.get(team, 0)
            if not move:
                continue
            designs = dict(cars)
            if lasting:
                con.execute("UPDATE Parts_TeamExpertise SET Expertise = MAX(0, MIN(1000, Expertise + ?)) "
                            "WHERE TeamID = ? AND PartType = ? AND PartStat = ?", (move * 10, team, part, stat))
                unfinished = con.execute(
                    "SELECT d.DesignID, s.Value / 10 FROM Parts_Designs d JOIN Parts_Designs_StatValues s ON s.DesignID = d.DesignID "
                    "WHERE d.TeamID = ? AND d.PartType = ? AND d.ValidFrom = ? AND d.DayCompleted <= 0 AND s.PartStat = ?",
                    (team, part, season, stat)).fetchall()
                for design, score in unfinished:
                    designs[design] = score
                    con.execute("UPDATE Parts_Designs_StatValues SET ExpertiseEffect = MAX(0, MIN(1, ExpertiseEffect + ?)) "
                                "WHERE DesignID = ? AND PartStat = ?", (move / 100, design, stat))
            for design, score in designs.items():
                _write(con, design, stat, max(low, min(high, score + move)), scale)
    after = _car_scores(con)
    return [f"{names[t].strip()} car: {before[t]:.1f} → {after[t]:.1f}" for t in sorted(after, key=lambda t: -after[t])
            if abs(after[t] - before[t]) > 1e-9]
