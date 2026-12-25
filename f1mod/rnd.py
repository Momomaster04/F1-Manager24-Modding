"""Read-only research and development: how each team's car, and each engine, has improved.

The game saves every part design with the day it was finished and a 0-1000 score per stat.
A part's score here is the plain average of its performance stats, and a car's score is the
average of its six parts, both shown out of 100. That is our own summary, not a number the game uses.
The game clears old designs at the end of each season and never dates engine changes, so past seasons and
the engines' history come from our own results file (see archive.py).
"""
from __future__ import annotations

import sqlite3
from datetime import date

from .development import STAT_NAMES, _has_table, makers
from .queries import DURABILITY, f1_teams, game_date, team_colours, team_names

CAR_PARTS = {3: "Body", 4: "Front wing", 5: "Rear wing", 6: "Sidepods", 7: "Floor", 8: "Suspension"}
# Parts_Enum_Stats, for the stats car parts have
CAR_STATS = {7: "Low-speed downforce", 8: "Medium-speed downforce", 9: "High-speed downforce", 4: "Drag reduction",
             3: "DRS", 0: "Front airflow", 13: "Middle airflow", 1: "Dirty air tolerance", 5: "Engine cooling",
             2: "Tyre preservation", DURABILITY: "Durability"}


ENGINE_STATS = {f"{part}-{stat}": label for (part, stat), label in STAT_NAMES.items()}  # "0-10": "Power"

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


def car_snapshot(con: sqlite3.Connection) -> dict:
    """This season's finished car part designs of every team, with every stat: all the charts need.

    It is plain JSON-ready data, so a season can also be kept in our own results file (see archive.py).
    """
    today, season = con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()
    names, colours = team_names(con), team_colours(con)
    designs: dict[int, dict] = {}
    for design, team, part, day, stat, value in con.execute(
            "SELECT d.DesignID, d.TeamID, d.PartType, d.DayCompleted, s.PartStat, s.Value FROM Parts_Designs d "
            "JOIN Parts_Designs_StatValues s ON s.DesignID = d.DesignID "
            "WHERE d.ValidFrom = ? AND d.DayCompleted > 0 AND d.PartType BETWEEN 3 AND 8 "
            "ORDER BY d.DayCompleted, d.DesignID, s.PartStat", (season,)):
        row = designs.setdefault(design, {"design": design, "team": team, "part": part, "day": day, "stats": {}})
        row["stats"][str(stat)] = round(value / 10, 8)
    return {"season": season, "today": today, "player": con.execute("SELECT TeamID FROM Player").fetchone()[0],
            "teams": [{"team_id": t, "team": names[t].strip(), "colour": colours.get(t, "#888888")} for t in f1_teams(con)],
            "designs": list(designs.values())}


def _score(design: dict, stat: int | None) -> float:
    """One stat of a design, or the average of all its performance stats."""
    if stat is not None:
        return design["stats"][str(stat)]
    values = [v for s, v in design["stats"].items() if s != str(DURABILITY)]
    return sum(values) / len(values)


def _progress(designs: list[dict], parts: list[int]) -> list[tuple[int, float]]:
    """[(day, score)] each time the average of the newest design of every listed part changes."""
    newest: dict[int, float] = {}
    points: dict[int, float] = {}
    for d in designs:
        newest[d["part"]] = d["score"]
        if len(newest) == len(parts):
            points[d["day"]] = sum(newest.values()) / len(newest)  # the last change of a day wins
    return list(points.items())


def car_development(con: sqlite3.Connection, team: int | None = None, part: int | None = None,
                    stat: int | None = None, season: int | None = None, kept: dict[int, dict] | None = None) -> dict:
    """Every team's progress in one season, for the whole car or one part, plus upgrade lists for two teams.

    `stat` picks a single stat instead of the overall score. `kept` holds past seasons: {season: car_snapshot}.
    """
    current = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    past = {s: snap for s, snap in (kept or {}).items() if s < current}
    season = season if season in past else current
    snap = past.get(season) or car_snapshot(con)
    part = part if part in CAR_PARTS else None

    chosen = [d for d in snap["designs"] if part in (None, d["part"])]
    present = {int(s) for d in chosen for s in d["stats"]}
    stats = {s: name for s, name in CAR_STATS.items() if s in present}
    stat = stat if stat in stats else None
    designs: dict[int, list[dict]] = {}
    for d in chosen:
        if stat is None or str(stat) in d["stats"]:
            designs.setdefault(d["team"], []).append({**d, "score": _score(d, stat)})
    # Not every part has every stat: only the floor, wings and suspension make downforce, for example
    parts = sorted({d["part"] for mine in designs.values() for d in mine}) if stat is not None else \
        [part] if part else list(CAR_PARTS)

    fitted: dict[tuple[int, int], set] = {}
    in_work: dict[int, dict[str, int]] = {}
    if season == current:  # only the save knows what is on the cars and being designed today
        for t, p, design in con.execute("SELECT TeamID, PartType, DesignID FROM Parts_CarLoadout"):
            fitted.setdefault((t, p), set()).add(design)
        for t, p, valid_from in con.execute("SELECT TeamID, PartType, ValidFrom FROM Parts_Designs "
                                            "WHERE DayCompleted <= 0 AND ValidFrom >= ?", (season,)):
            if p in parts:
                row = in_work.setdefault(t, {"now": 0, "next": 0})
                row["now" if valid_from == season else "next"] += 1

    teams = []
    for t in snap["teams"]:
        mine = designs.get(t["team_id"], [])
        points = _progress(mine, parts)
        if not points:
            continue
        newest = {d["part"]: d["design"] for d in mine}
        teams.append({
            **t, "player": t["team_id"] == snap["player"],
            "points": points, "start": points[0][1], "now": points[-1][1], "gain": points[-1][1] - points[0][1],
            "upgrades": len(mine) - len(newest),
            # finished on paper, but at least one of the two cars still runs an older one
            "not_fitted": sum(fitted.get((t["team_id"], p), {design}) != {design} for p, design in newest.items()),
            "designing": in_work.get(t["team_id"], {"now": 0, "next": 0})})
    teams.sort(key=lambda r: (-r["now"], r["team"]))

    rivals = [r for r in teams if not r["player"]]
    compare = next((r for r in rivals if r["team_id"] == team), rivals[0] if rivals else None)
    you = next((r for r in teams if r["player"]), None)
    return {"season": season, "seasons": [current, *sorted(past, reverse=True)], "current": season == current,
            "today": snap["today"], "part": part, "part_name": CAR_PARTS.get(part, "Whole car"),
            "parts": CAR_PARTS, "stat": stat, "stat_name": CAR_STATS.get(stat, "Overall score"), "stats": stats,
            "teams": teams, "you": you, "compare": compare,
            "upgrades": [{"team": r, "rows": _upgrades(designs[r["team_id"]])} for r in (you, compare) if r]}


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


def _upgrades(designs: list[dict]) -> list[dict]:
    """A team's upgrades, newest first, with the score gained over the design each one replaced."""
    before: dict[int, float] = {}
    rows = []
    for d in designs:
        if d["part"] in before:
            rows.append({"date": game_date(d["day"]), "part": CAR_PARTS[d["part"]], "score": d["score"],
                         "gain": d["score"] - before[d["part"]]})
        before[d["part"]] = d["score"]
    return rows[::-1]


def engine_state(con: sqlite3.Connection) -> list[dict]:
    """Every manufacturer's engine stats right now."""
    colours = team_colours(con)
    works = dict(con.execute("SELECT Value, TeamID FROM Parts_Enum_EngineManufacturers"))
    rows = []
    for maker, name, masters in makers(con):
        stats = {}
        for part, stat in STAT_NAMES:
            value = con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?",
                                (masters[part], stat)).fetchone()
            if value:
                stats[f"{part}-{stat}"] = round(value[0], 4)
        rows.append({"id": maker, "name": name, "colour": colours.get(works[maker], "#888888"), "stats": stats})
    return rows


def _engine_runs(con: sqlite3.Connection, after: int) -> list[tuple[int, int, dict]]:
    """[(run, day, {(manufacturer, stat): (before, after)})] for the logged development runs later than `after`."""
    if not _has_table(con, "F1Mod_DevelopmentLog"):
        return []
    runs: dict[int, tuple[int, int, dict]] = {}
    for run, day, maker, part, stat, old, new in con.execute(
            "SELECT RunID, Day, ManufacturerID, PartType, PartStat, Before, After FROM F1Mod_DevelopmentLog "
            "WHERE RunID > ? ORDER BY RunID", (after,)):
        changes = runs.setdefault(run, (run, day, {}))[2]
        if part is not None:
            changes[maker, f"{part}-{stat}"] = (old, new)
    return list(runs.values())


def _with_changes(state: list[dict], changes: dict, side: int) -> list[dict]:
    """The engines with a run's values filled in: side 0 is before the run, 1 is after it."""
    return [{**m, "stats": {k: changes[m["id"], k][side] if (m["id"], k) in changes else v
                            for k, v in m["stats"].items()}} for m in state]


def _same_engines(a: list[dict], b: list[dict]) -> bool:
    a, b = ({(m["id"], k): v for m in state for k, v in m["stats"].items()} for state in (a, b))
    return a.keys() == b.keys() and all(abs(a[k] - b[k]) < 0.01 for k in a)


def engine_steps(con: sqlite3.Connection, last: list[dict] | None = None, last_run: int = 0) -> list[dict]:
    """Every engine change since `last`, oldest first: one step per logged run, then anything else that differs.

    The game keeps no dates for engines, so apart from our own runs a change is only known from the day it
    was seen. Without `last` the first step is how the engines started.
    """
    now, steps = engine_state(con), []
    runs = _engine_runs(con, last_run)
    today = con.execute("SELECT Day FROM Player_State").fetchone()[0]
    if last is None:
        last = now
        for _, _, changes in reversed(runs):
            last = _with_changes(last, changes, 0)
        steps.append({"date": game_date(runs[0][1] if runs else today).isoformat(), "run": None, "makers": last})
    for run, day, changes in runs:
        last = _with_changes(last, changes, 1)
        steps.append({"date": game_date(day).isoformat(), "run": run, "makers": last})
    if not _same_engines(last, now):
        steps.append({"date": game_date(today).isoformat(), "run": None, "makers": now})
    return steps


def engine_development(con: sqlite3.Connection, steps: list[dict] | None = None) -> dict:
    """Each manufacturer's engine stats through every recorded change (from the save alone if none are given)."""
    steps = steps or engine_steps(con)
    rows = []
    for maker in steps[-1]["makers"]:
        then = [next((m["stats"] for m in s["makers"] if m["id"] == maker["id"]), {}) for s in steps]
        stats = []
        for key, label in ENGINE_STATS.items():
            values = [t.get(key) for t in then]  # None before a manufacturer existed
            if values[-1] is not None:
                stats.append({"key": key, "label": label, "values": values,
                              "gain": values[-1] - next(v for v in values if v is not None)})
        rows.append({"id": maker["id"], "name": maker["name"], "colour": maker["colour"], "stats": stats})
    dates = [date.fromisoformat(s["date"]) for s in steps]
    return {"labels": [f"{d:%d %b %Y}" for d in dates], "since": dates[0], "changes": len(steps) - 1,
            "notes": ["first recorded"] + ["development run" if s["run"] else "other change" for s in steps[1:]],
            "makers": rows, "stats": ENGINE_STATS}


def overview(con: sqlite3.Connection, team: int | None = None, part: int | None = None, gap: bool = False,
             stat: int | None = None, season: int | None = None, engine_stat: str | None = None, kept=None) -> dict:
    """Everything on the R&D page, with the chart data ready for charts.js.

    With `gap` the car chart shows how far each team is behind the leader instead of its score.
    `kept` is this save's shelf in our own results file: past seasons, and every engine change seen.
    """
    car = car_development(con, team, part, stat, season, kept.cars() if kept else None)
    engine = engine_development(con, kept.engines() if kept else None)
    engine_stat = engine_stat if engine_stat in ENGINE_STATS else next(iter(ENGINE_STATS))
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
    engine_chart = {
        "kind": "runs", "labels": engine["labels"], "notes": engine["notes"], "from": 0, "to": len(engine["labels"]) - 1,
        "series": [{"name": r["name"], "colour": line_colour(r["colour"]), "main": True,
                    "points": [[x, round(v, 2)] for x, v in enumerate(s["values"]) if v is not None]}
                   for r in engine["makers"] for s in r["stats"] if s["key"] == engine_stat]} if engine["changes"] else None
    return {"car": car, "gap": gap, "engine": engine, "engine_stat": engine_stat, "chart": chart,
            "engine_chart": engine_chart}
