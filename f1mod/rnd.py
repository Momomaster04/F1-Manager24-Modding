"""Read-only research and development: how each team's car, and each engine, has improved.

The game saves every part design with the day it was finished and a 0-1000 score per stat.
A part's score here is the plain average of its performance stats, and a car's score is the
average of its six parts, both shown out of 100. That is our own summary, not a number the game uses.
Old designs are cleared at the end of each season, so only the current season can be shown.
"""
from __future__ import annotations

import sqlite3

from .development import STAT_NAMES, _has_table, makers
from .queries import DURABILITY, ENGINE, POWER, f1_teams, game_date, team_colours, team_names

CAR_PARTS = {3: "Body", 4: "Front wing", 5: "Rear wing", 6: "Sidepods", 7: "Floor", 8: "Suspension"}


CARD = (0x18, 0x1B, 0x24)  # the panel's card background (--panel in style.css)


def _luminance(rgb: tuple[int, ...]) -> float:
    parts = [c / 255 for c in rgb]
    r, g, b = (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in parts)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def line_colour(colour: str) -> str:
    """A team colour, lightened only if it's too dark to see on the card (contrast below 3:1)."""
    rgb = tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))
    while (_luminance(rgb) + 0.05) / (_luminance(CARD) + 0.05) < 3:
        rgb = tuple(min(255, c + max(1, (255 - c) // 12)) for c in rgb)
    return "#%02X%02X%02X" % rgb


def _finished_designs(con: sqlite3.Connection, season: int) -> dict[int, list[dict]]:
    """Each team's finished car part designs for this season's car, oldest first."""
    designs: dict[int, list[dict]] = {}
    for team, part, design, day, score in con.execute(
            "SELECT d.TeamID, d.PartType, d.DesignID, d.DayCompleted, AVG(s.Value) / 10 FROM Parts_Designs d "
            "JOIN Parts_Designs_StatValues s ON s.DesignID = d.DesignID "
            "WHERE d.ValidFrom = ? AND d.DayCompleted > 0 AND d.PartType BETWEEN 3 AND 8 AND s.PartStat != ? "
            "GROUP BY d.DesignID ORDER BY d.DayCompleted, d.DesignID", (season, DURABILITY)):
        designs.setdefault(team, []).append({"part": part, "design": design, "day": day, "score": score})
    return designs


def _progress(designs: list[dict], parts: list[int]) -> list[tuple[int, float]]:
    """[(day, score)] each time the average of the newest design of every listed part changes."""
    newest: dict[int, float] = {}
    points: dict[int, float] = {}
    for d in designs:
        if d["part"] in parts:
            newest[d["part"]] = d["score"]
            if len(newest) == len(parts):
                points[d["day"]] = sum(newest.values()) / len(newest)  # the last change of a day wins
    return list(points.items())


def car_development(con: sqlite3.Connection, team: int | None = None, part: int | None = None) -> dict:
    """Every team's progress this season, for the whole car or one part, plus upgrade lists for two teams."""
    today, season = con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()
    player = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    names, colours = team_names(con), team_colours(con)
    part = part if part in CAR_PARTS else None
    parts = [part] if part else list(CAR_PARTS)
    designs = _finished_designs(con, season)

    fitted: dict[tuple[int, int], set] = {}
    for t, p, design in con.execute("SELECT TeamID, PartType, DesignID FROM Parts_CarLoadout"):
        fitted.setdefault((t, p), set()).add(design)
    in_work: dict[int, dict[str, int]] = {}
    for t, p, valid_from in con.execute("SELECT TeamID, PartType, ValidFrom FROM Parts_Designs "
                                        "WHERE DayCompleted <= 0 AND ValidFrom >= ?", (season,)):
        if p in parts:
            row = in_work.setdefault(t, {"now": 0, "next": 0})
            row["now" if valid_from == season else "next"] += 1

    teams = []
    for t in f1_teams(con):
        mine = [d for d in designs.get(t, []) if d["part"] in parts]
        points = _progress(mine, parts)
        if not points:
            continue
        newest = {d["part"]: d["design"] for d in mine}
        teams.append({
            "team_id": t, "team": names[t].strip(), "colour": colours.get(t, "#888888"), "player": t == player,
            "points": points, "start": points[0][1], "now": points[-1][1], "gain": points[-1][1] - points[0][1],
            "upgrades": len(mine) - len(newest),
            # finished on paper, but at least one of the two cars still runs an older one
            "not_fitted": sum(fitted.get((t, p), {design}) != {design} for p, design in newest.items()),
            "designing": in_work.get(t, {"now": 0, "next": 0})})
    teams.sort(key=lambda r: (-r["now"], r["team"]))

    rivals = [r for r in teams if not r["player"]]
    compare = next((r for r in rivals if r["team_id"] == team), rivals[0] if rivals else None)
    you = next((r for r in teams if r["player"]), None)
    return {"season": season, "today": today, "part": part, "part_name": CAR_PARTS.get(part, "Whole car"),
            "parts": CAR_PARTS, "teams": teams, "you": you, "compare": compare,
            "upgrades": [{"team": r, "rows": _upgrades(designs[r["team_id"]], parts)} for r in (you, compare) if r]}


def gaps_to_leader(teams: list[dict]) -> dict[int, list[tuple[int, float]]]:
    """{team: [(day, gap)]} each time a team's gap to the best score of that day changes.

    0 is the leader and everyone else is below it, so a rival's upgrade widens a gap too.
    """
    steps = {t["team_id"]: dict(t["points"]) for t in teams}
    score: dict[int, float] = {}
    gaps: dict[int, list[tuple[int, float]]] = {team: [] for team in steps}
    for day in sorted({day for points in steps.values() for day in points}):
        score.update({team: points[day] for team, points in steps.items() if day in points})
        best = max(score.values())
        for team, value in score.items():
            if not gaps[team] or gaps[team][-1][1] != value - best:
                gaps[team].append((day, value - best))
    return gaps


def _upgrades(designs: list[dict], parts: list[int]) -> list[dict]:
    """A team's upgrades, newest first, with the score gained over the design each one replaced."""
    before: dict[int, float] = {}
    rows = []
    for d in designs:
        if d["part"] not in parts:
            continue
        if d["part"] in before:
            rows.append({"date": game_date(d["day"]), "part": CAR_PARTS[d["part"]], "score": d["score"],
                         "gain": d["score"] - before[d["part"]]})
        before[d["part"]] = d["score"]
    return rows[::-1]


def engine_development(con: sqlite3.Connection) -> dict | None:
    """Each manufacturer's engine through the logged development runs, or None before the first run."""
    if not _has_table(con, "F1Mod_DevelopmentLog"):
        return None
    runs = con.execute("SELECT RunID, MIN(Day) FROM F1Mod_DevelopmentLog GROUP BY RunID ORDER BY RunID").fetchall()
    if not runs:
        return None
    log = {(run, m, p, s): (before, after) for run, m, p, s, before, after in con.execute(
        "SELECT RunID, ManufacturerID, PartType, PartStat, Before, After FROM F1Mod_DevelopmentLog "
        "WHERE PartType IS NOT NULL")}
    colours = team_colours(con)
    works = dict(con.execute("SELECT Value, TeamID FROM Parts_Enum_EngineManufacturers"))
    rows = []
    for maker, name, masters in makers(con):
        stats = []
        for (part, stat), label in STAT_NAMES.items():
            current = con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?",
                                  (masters[part], stat)).fetchone()
            if current is None:
                continue
            changes = {i: log[run, maker, part, stat] for i, (run, _) in enumerate(runs) if (run, maker, part, stat) in log}
            value = changes[min(changes)][0] if changes else current[0]
            values = [value]
            for i in range(len(runs)):
                value = changes[i][1] if i in changes else value
                values.append(value)
            values.append(current[0])  # differs from the last run if it was edited by hand since
            stats.append({"part": part, "stat": stat, "label": label, "values": values,
                          "gain": current[0] - values[0]})
        rows.append({"id": maker, "name": name, "colour": colours.get(works[maker], "#888888"), "stats": stats,
                     "power": next((s["values"] for s in stats if (s["part"], s["stat"]) == (ENGINE, POWER)), None)})
    labels = ["Start"] + [f"{game_date(day):%d %b %Y}" for _, day in runs] + ["Now"]
    if all(abs(s["values"][-1] - s["values"][-2]) < 0.05 for r in rows for s in r["stats"]):
        labels.pop()  # nothing has changed since the last run
        for r in rows:
            for s in r["stats"]:
                s["values"].pop()
    return {"labels": labels, "runs": len(runs), "makers": rows, "stats": [s["label"] for s in rows[0]["stats"]]}


def overview(con: sqlite3.Connection, team: int | None = None, part: int | None = None, gap: bool = False) -> dict:
    """Everything on the R&D page, with the chart data ready for charts.js.

    With `gap` the car chart shows how far each team is behind the leader instead of its score.
    """
    car, engine = car_development(con, team, part), engine_development(con)
    chart = None
    if car["teams"]:
        first = min(r["points"][0][0] for r in car["teams"])
        gaps = gaps_to_leader(car["teams"])
        for r in car["teams"]:
            r["gap_start"], r["gap_now"] = gaps[r["team_id"]][0][1], gaps[r["team_id"]][-1][1]
        main = {r["team_id"] for r in (car["you"], car["compare"]) if r}
        chart = {"kind": "days", "gap": gap, "from": first, "to": max(car["today"], first + 1),
                 "series": [{"name": r["team"], "colour": line_colour(r["colour"]), "main": r["team_id"] in main,
                             "points": [[d, round(v, 2)] for d, v in (gaps[r["team_id"]] if gap else r["points"])]}
                            for r in car["teams"]]}
    engine_chart = engine and {
        "kind": "runs", "labels": engine["labels"], "from": 0, "to": len(engine["labels"]) - 1,
        "series": [{"name": r["name"], "colour": line_colour(r["colour"]), "main": True,
                    "points": [[x, round(v, 2)] for x, v in enumerate(r["power"])]}
                   for r in engine["makers"] if r["power"]]}
    return {"car": car, "gap": gap, "engine": engine, "chart": chart, "engine_chart": engine_chart}
