"""Numbers worked out from every race of a career: two drivers side by side, season analysis and records.

Races come from the save while it still has them, and from our own results file (archive.py) after that.
The game deletes qualifying every winter. For a race whose qualifying nobody kept, the starting place is
used as the qualifying place, and Q2, Q3 and lap times stay unknown.
"""
from __future__ import annotations

import re
import sqlite3
from collections import Counter

from .queries import career_start, team_colours, team_names
from .results import F1, TRACKS, _person_name, live_seasons, qualifying_result, race_result, races, sprint_result, standings
from . import rating
from .retirements import CAUSES, keep_causes

WHITE = "#F4F5F7"
SMOOTH_FROM, SMOOTH = 30, 5  # with more races than this, graphs show an average of the last few


# --- Every race of the career ---

def _seconds(text: str | None) -> float | None:
    """'1:43.206' or '1:18:34.513' -> seconds. None if it isn't a time."""
    if not text or not re.fullmatch(r"(\d+:)*\d+\.\d+", text):
        return None
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


def _gap(row: dict, winner: dict) -> float | None:
    """Seconds behind the winner. Someone a lap down gets the time their pace would have cost over the full distance."""
    if row["retired"]:
        return None
    if row.get("laps") and winner.get("laps") and "seconds" in row and "seconds" in winner:
        return (row["seconds"] / row["laps"] - winner["seconds"] / winner["laps"]) * winner["laps"]
    if row["position"] == 1:
        return 0.0
    return _seconds(row["finish"].lstrip("+"))  # kept before laps were recorded


def _picked_drivers_of_the_day(con: sqlite3.Connection) -> dict[int, int]:
    """{race: driver} as picked by f1dbeditor.com, which adds its own table to the saves it has edited."""
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'Custom_DriverOfTheDay_Ranking'").fetchone():
        return {}
    return dict(con.execute("SELECT RaceID, DriverID FROM Custom_DriverOfTheDay_Ranking WHERE Rank = 1"))


def driver_of_the_day(race: list[dict]) -> int | None:
    """Our own pick, because the game has none: places gained, how close to the winner, and a bonus for a win or podium.

    Checked against 112 races that f1dbeditor.com had picked: the same driver in about 4 out of 5.
    """
    def score(r: dict) -> float:
        gap = _gap(r, race[0])
        return 0.86 * r["gained"] - 0.06 * min(200, 200 if gap is None else gap) + 3.3 * (r["position"] == 1) + 1.15 * (r["position"] <= 3)
    return max(race, key=score)["driver_id"] if race else None


def career(con: sqlite3.Connection, kept=None) -> dict:
    """Every finished race since the career began, oldest first, and each season's championship tables."""
    current = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    live, shelved = live_seasons(con), kept.seasons() if kept else {}
    picked = _picked_drivers_of_the_day(con)
    weekends, tables = [], {}
    for season in sorted({*live, *(s for s in shelved if s < current)}):
        if season in live:
            tables[season], found = standings(con, season), []
            for r in races(con, season):
                if r["finished"]:
                    sessions = {"race": race_result(con, r["id"]), "sprint": sprint_result(con, r["id"]), "qualifying": qualifying_result(con, r["id"])}
                    if kept and (not sessions["qualifying"] or any(x["cause"] == "unknown" for x in sessions["race"])):
                        before = kept.sessions(con, r["id"])
                        sessions["qualifying"] = sessions["qualifying"] or before.get("qualifying", [])
                        keep_causes(sessions["race"], before.get("race", []))
                    found.append({**r, "sessions": sessions})
        else:
            tables[season], found = shelved[season], kept.weekends(season)
        raced = [w for w in found if w["sessions"].get("race")]
        shown = sum(r["points"] for w in raced for s in ("race", "sprint") for r in w["sessions"].get(s, []))
        # Some careers give a point for pole, which isn't part of any race's points
        pole_point = bool(raced) and sum(d["points"] for d in tables[season]["drivers"]) - shown == len(raced)
        for w in raced:
            race = w["sessions"]["race"]
            weekends.append({
                "id": w["id"], "season": season, "round": w["round"], "name": w["name"], "code": w["code"], "date": w["date"],
                "wet": w.get("wet", False), "wet_qualifying": w.get("wet_qualifying", False),
                "race": race, "sprint": w["sessions"].get("sprint", []), "qualifying": w["sessions"].get("qualifying", []),
                "pole_point": pole_point, "best": picked.get(w["id"]) or driver_of_the_day(race), "picked": w["id"] in picked})
    return {"seasons": sorted(tables, reverse=True), "weekends": weekends, "tables": tables}


def _choose(data: dict, season: int | None) -> list[dict]:
    return [w for w in data["weekends"] if season is None or w["season"] == season]


# --- Totals ---

COUNTED = ("races", "wins", "podiums", "poles", "front_rows", "q3", "q2", "fastest_laps", "best_drivers", "sprint_wins", "dnfs", "points")


def _tally(weekends: list[dict], tables: dict, owner: str = "driver") -> dict[int, dict]:
    """Totals of each driver, or of each team (`owner`)."""
    key, out = f"{owner}_id", {}
    for w in weekends:
        seen = set()
        reached = {q["driver_id"]: sum(bool(t) for t in q["times"]) for q in w["qualifying"]}
        for r in w["race"]:
            row = out.setdefault(r[key], {**dict.fromkeys(COUNTED, 0), "timed": 0, "id": r[key], "name": r[owner]})
            row.update(team_id=r["team_id"], team=r["team"], colour=r["colour"])  # ends up as their latest team
            row["races"] += r[key] not in seen  # a team's two cars are one race
            row["timed"] += bool(w["qualifying"]) and r[key] not in seen
            seen.add(r[key])
            for name, hit in (("wins", r["position"] == 1), ("podiums", r["position"] <= 3), ("poles", r["grid"] == 1),
                              ("front_rows", r["grid"] <= 2), ("q3", reached.get(r["driver_id"], 0) >= 3), ("q2", reached.get(r["driver_id"], 0) >= 2),
                              ("fastest_laps", r["fastest_lap"]), ("best_drivers", r["driver_id"] == w["best"]), ("dnfs", r["retired"])):
                row[name] += bool(hit)
        for r in w["sprint"]:
            if r["position"] == 1 and r[key] in out:
                out[r[key]]["sprint_wins"] += 1
    for season in {w["season"] for w in weekends}:
        for r in tables[season][f"{owner}s"]:
            if r[key] in out:
                out[r[key]]["points"] += r["points"]
    return out


def share(part: float, whole: float) -> float | None:
    return part / whole if whole else None


# --- Two drivers side by side ---

def _mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _qualifying(w: dict, driver: int, race: dict | None) -> dict | None:
    """One driver's qualifying: place, times and the gap to pole. Only the starting place if the session is gone."""
    row = next((q for q in w["qualifying"] if q["driver_id"] == driver), None)
    if not row:
        return {"place": race["grid"], "times": [None] * 3, "gap": None, "reached": None} if race and not w["qualifying"] else None
    times = [_seconds(t) for t in row["times"]]
    pole = next((_seconds(t) for t in reversed(w["qualifying"][0]["times"]) if _seconds(t)), None)
    best = next((t for t in reversed(times) if t), None)
    return {"place": row["position"], "times": times, "reached": sum(bool(t) for t in row["times"]),
            "gap": best - pole if best and pole else None}


def _best(entries: list[dict], key: str) -> dict | None:
    """The best place, where it happened the first time, and how often."""
    placed = [e for e in entries if e[key]]
    if not placed:
        return None
    top = min(e[key] for e in placed)
    hits = [e for e in placed if e[key] == top]
    return {"place": top, "race": f"{hits[0]['weekend']['name']} {hits[0]['weekend']['season']}", "times": len(hits)}


def _entries(weekends: list[dict], driver: int) -> dict[int, dict]:
    """{place in the list of weekends: everything one driver did there}."""
    out = {}
    for i, w in enumerate(weekends):
        race = next((r for r in w["race"] if r["driver_id"] == driver), None)
        qualifying = _qualifying(w, driver, race)
        if not race:
            continue
        points = sum(r["points"] for s in ("race", "sprint") for r in w[s] if r["driver_id"] == driver) + (w["pole_point"] and race["grid"] == 1)
        out[i] = {"weekend": w, "race": race, "qualifying": qualifying, "points": points, "gap": _gap(race, w["race"][0]),
                  "finish": None if race["retired"] else race["position"], "start": qualifying["place"] if qualifying else None,
                  "pace": race["seconds"] / race["laps"] if race.get("laps") and "seconds" in race and not race["retired"] else None}
    return out


def _smooth(points: list[list], on: bool) -> list[list]:
    if not on:
        return points
    return [[x, sum(v for _, v in points[max(0, i - SMOOTH + 1):i + 1]) / len(points[max(0, i - SMOOTH + 1):i + 1])] for i, (x, _) in enumerate(points)]


GRAPHS = (  # key, tab, what it shows, how values are written, whether lower is better
    ("race", "Race form", "Finishing place in each race. Retirements are left out.", "place", True),
    ("qualifying", "Qualifying form", "Qualifying place in each race.", "place", True),
    ("points", "Points", "Points added up, race by race, with sprints.", "points", False),
    ("rating", "Rating", "A mark out of 10 for every race, with the car taken out of it. See Driver ratings.", None, False),
    ("winner", "Gap to the winner", "Seconds behind the winner. For a lapped car it's worked out from its pace.", "seconds", True),
    ("pole", "Gap to pole", "Seconds from pole, using the best lap in the last part they reached.", "seconds", True),
)


def compare(con: sqlite3.Connection, a: int | None = None, b: int | None = None, season: int | None = None, everything: bool = False, kept=None,
            rules: dict | None = None) -> dict:
    """Two drivers over one season, or over every season with `everything`."""
    data = career(con, kept)
    raced = {w["season"] for w in data["weekends"]}
    seasons = [s for s in data["seasons"] if s in raced]
    season = None if everything else season if season in raced else seasons[0] if seasons else None
    weekends = _choose(data, season)
    totals = _tally(weekends, data["tables"])
    drivers = sorted(totals.values(), key=lambda d: (d["team"], d["name"]))
    pairs = head_to_heads(weekends)
    base = {"season": season, "seasons": seasons, "everything": everything, "drivers": drivers, "pairs": pairs, "a": None, "b": None}
    if len(drivers) < 2:
        return base
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    if a not in totals:
        mine = next((p for p in pairs if p["team_id"] == team), pairs[0] if pairs else None)
        a, b = (mine["a"]["id"], mine["b"]["id"]) if mine and b not in totals else (next(d["id"] for d in drivers if d["id"] != b), b)
    if b not in totals or a == b:
        mate = next((p for p in pairs if a in (p["a"]["id"], p["b"]["id"])), None)
        b = (mate["b"] if mate["a"]["id"] == a else mate["a"])["id"] if mate else next(d["id"] for d in drivers if d["id"] != a)

    rated = rating.ratings(data["weekends"], season, **(rules or {}))
    marks = {d["id"]: d for d in rated["drivers"]}
    grades = {d: {r["race_id"]: r["grade"] for r in rated["races"].get(d, [])} for d in (a, b)}
    entries = {d: _entries(weekends, d) for d in (a, b)}
    both = sorted(entries[a].keys() & entries[b].keys())
    sides = []
    for d in (a, b):
        rows = list(entries[d].values())
        finished = [e for e in rows if e["finish"]]
        sides.append({**totals[d], "marks": marks.get(d), "points_a_race": share(totals[d]["points"], len(rows)),
                      "finish": _mean(e["finish"] for e in rows), "grid": _mean(e["race"]["grid"] for e in rows),
                      "gained": _mean(e["race"]["gained"] for e in finished), "qualifying": _mean(e["start"] for e in rows),
                      "best_race": _best(rows, "finish"), "best_qualifying": _best(rows, "start"),
                      "win_rate": share(totals[d]["wins"], len(rows)), "podium_rate": share(totals[d]["podiums"], len(rows))})

    def lap_difference(i: int) -> float | None:
        """In the last part of qualifying where both set a time."""
        mine, theirs = entries[a][i]["qualifying"], entries[b][i]["qualifying"]
        found = [x - y for x, y in zip(mine["times"], theirs["times"]) if x and y] if mine and theirs else []
        return found[-1] if found else None

    pace = [entries[a][i]["pace"] - entries[b][i]["pace"] for i in both if entries[a][i]["pace"] and entries[b][i]["pace"]]
    laps = [d for d in map(lap_difference, both) if d is not None]
    head = {"race": [0, 0], "qualifying": [0, 0]}
    for i in both:
        x, y = entries[a][i], entries[b][i]
        if not (x["race"]["retired"] and y["race"]["retired"]):
            head["race"][x["race"]["position"] > y["race"]["position"]] += 1
        if x["start"] and y["start"]:
            head["qualifying"][x["start"] > y["start"]] += 1

    # Teammates share a colour, so the second line is white then
    sides[1]["line"] = WHITE if sides[0]["colour"].upper() == sides[1]["colour"].upper() else sides[1]["colour"]
    sides[0]["line"] = sides[0]["colour"]
    used = [i for i in range(len(weekends)) if i in entries[a] or i in entries[b]]
    place, smooth = {i: n for n, i in enumerate(used)}, len(used) > SMOOTH_FROM
    values = {"race": lambda e: e["finish"], "qualifying": lambda e: e["start"], "winner": lambda e: e["gap"],
              "rating": lambda e: grades[e["race"]["driver_id"]].get(e["weekend"]["id"]), "pole": lambda e: e["qualifying"]["gap"] if e["qualifying"] else None}
    graphs = []
    for key, name, text, unit, low in GRAPHS:
        series = []
        for d, side in zip((a, b), sides):
            if key == "points":
                total, points = 0, []
                for i, e in entries[d].items():
                    total += e["points"]
                    points.append([place[i], total])
            else:
                points = _smooth([[place[i], values[key](e)] for i, e in entries[d].items() if values[key](e) is not None], smooth)
            if points:
                series.append({"name": side["name"], "colour": side["line"], "main": True, "points": points})
        chart = {"kind": "runs", "unit": unit, "low": low, "from": 0, "to": max(1, len(used) - 1), "short": True, "series": series,
                 "labels": [weekends[i]["code"] if season else f"{weekends[i]['code']} {weekends[i]['season'] % 100}" for i in used],
                 "notes": [f"{weekends[i]['name']} {weekends[i]['season']}" for i in used]}
        graphs.append({"key": key, "name": name, "text": text + (f" Each point is the average of the last {SMOOTH} races." if smooth and key != "points" else ""),
                       "chart": chart if series else None})
    return {**base, "a": sides[0], "b": sides[1], "together": len(both), "pace": _mean(pace), "pace_races": len(pace), "lap": _mean(laps), "lap_races": len(laps),
            "head": head, "graphs": graphs, "teammates": any({a, b} == {p["a"]["id"], p["b"]["id"]} for p in pairs),
            "untimed": sum(not weekends[i]["qualifying"] for i in used)}


# --- Season analysis ---

def head_to_heads(weekends: list[dict]) -> list[dict]:
    """Every pair of teammates who raced together, most races first within a team."""
    out = {}
    for w in weekends:
        for team in dict.fromkeys(r["team_id"] for r in w["race"]):
            two = sorted((r for r in w["race"] if r["team_id"] == team), key=lambda r: r["driver_id"])
            if len(two) != 2:
                continue
            pair = out.setdefault((team, two[0]["driver_id"], two[1]["driver_id"]), {
                "team_id": team, "races": 0, "race": [0, 0], "qualifying": [0, 0],
                "a": {"id": two[0]["driver_id"], "name": two[0]["driver"], "wins": 0, "podiums": 0, "poles": 0},
                "b": {"id": two[1]["driver_id"], "name": two[1]["driver"], "wins": 0, "podiums": 0, "poles": 0}})
            pair.update(team=two[0]["team"], colour=two[0]["colour"])
            pair["races"] += 1
            if not (two[0]["retired"] and two[1]["retired"]):
                pair["race"][two[0]["position"] > two[1]["position"]] += 1
            starts = [_qualifying(w, r["driver_id"], r) for r in two]
            if all(starts):
                pair["qualifying"][starts[0]["place"] > starts[1]["place"]] += 1
            for side, r in zip("ab", two):
                pair[side]["wins"] += r["position"] == 1
                pair[side]["podiums"] += r["position"] <= 3
                pair[side]["poles"] += r["grid"] == 1
    return sorted(out.values(), key=lambda p: (p["team"], -p["races"]))


def analysis(con: sqlite3.Connection, season: int | None = None, everything: bool = False, kept=None) -> dict:
    """Totals of every driver and team over one season or the whole career, and teammates head to head."""
    data = career(con, kept)
    raced = {w["season"] for w in data["weekends"]}
    seasons = [s for s in data["seasons"] if s in raced]
    season = None if everything else season if season in raced else seasons[0] if seasons else None
    weekends = _choose(data, season)
    order = lambda r: (-r["points"], -r["wins"], r["name"])
    drivers = sorted(_tally(weekends, data["tables"]).values(), key=order)
    teams = sorted(_tally(weekends, data["tables"], "team").values(), key=order)
    leaders = []
    for key, title in (("wins", "Most wins"), ("poles", "Most poles"), ("podiums", "Most podiums"), ("best_drivers", "Driver of the day")):
        top = max(drivers, key=lambda d: d[key], default=None)
        if top and top[key]:
            leaders.append({"title": title, "value": top[key], "colour": top["colour"], "names": [d["name"] for d in drivers if d[key] == top[key]]})
    return {"season": season, "seasons": seasons, "everything": everything, "races": len(weekends), "drivers": drivers, "teams": teams,
            "leaders": leaders, "pairs": head_to_heads(weekends), "timed": sum(bool(w["qualifying"]) for w in weekends),
            "picked": sum(w["picked"] for w in weekends), "player_team": con.execute("SELECT TeamID FROM Player").fetchone()[0]}


# --- Records ---

RECORDS = {  # key: (name, name of the rate next to it, how the rate is worked out)
    "wins": ("Wins", "Win rate"), "poles": ("Poles", "Pole rate"), "podiums": ("Podiums", "Podium rate"),
    "best_drivers": ("Driver of the day", "Rate"), "titles": ("Championships", None), "points": ("Points", "Points a race"), "races": ("Races", None),
}
MILESTONES = (("FirstRace", "First race"), ("FirstWin", "First win"), ("FirstPodium", "First podium"), ("LastWin", "Last win"))


def _game_records(con: sqlite3.Connection, table: str, key: str, formula: bool) -> dict[int, dict[str, dict]]:
    """{id: {"BeforeGameStart": row, "SinceGameStart": row}} from the game's own record tables."""
    out: dict[int, dict[str, dict]] = {}
    for period in ("BeforeGameStart", "SinceGameStart"):
        found = con.execute(f"SELECT * FROM {table}{period}" + (f" WHERE Formula = {F1}" if formula else ""))
        names = [c[0] for c in found.description]
        for values in found:
            row = dict(zip(names, values))
            out.setdefault(row[key], {})[period] = row
    return out


def _milestones(rows: dict[str, dict], tracks: dict[int, str]) -> list[dict]:
    """First race, first win, first podium and last win, with the year and place."""
    before, since = rows.get("BeforeGameStart", {}), rows.get("SinceGameStart", {})
    out = []
    for column, label in MILESTONES:
        already = before.get("TotalPodiums" if "TotalPodiums" in before else "TotalDriverPodiums") if column == "FirstPodium" else None
        if already and not before.get(column):
            continue  # it was before the career, and the game doesn't know when
        row = next((r for r in ((since, before) if column.startswith("Last") else (before, since)) if r.get(column)), None)
        if row:
            out.append({"label": label, "text": " ".join(filter(None, (tracks.get(row.get(f"{column}TrackID")), str(row[column]))))})
    return out


def records(con: sqlite3.Connection, by: str = "wins", season: int | None = None, teams: bool = False, kept=None) -> dict:
    """A table of records, all time or for one season of the career, ordered by one of RECORDS."""
    data = career(con, kept)
    raced = {w["season"] for w in data["weekends"]}
    seasons = [s for s in data["seasons"] if s in raced]
    season = season if season in raced else None
    by = by if by in RECORDS and (by != "titles" or season is None) else "wins"
    owner = "team" if teams else "driver"
    mine = _tally(_choose(data, season), data["tables"], owner)
    tracks = {t: TRACKS.get(name, (name,))[0] for t, name in con.execute("SELECT TrackID, Name FROM Races_Tracks")}
    kept_rows = _game_records(con, "Teams_RaceRecord" if teams else "Staff_Driver_RaceRecord", "TeamID" if teams else "StaffID", not teams)

    if season is None:
        colours, names = team_colours(con), team_names(con)
        if teams:
            people = {t: names[t] for (t,) in con.execute("SELECT TeamID FROM Teams WHERE Formula = ?", (F1,))}
        else:
            people = {s: f"{_person_name(f)} {_person_name(l)}" for s, f, l in con.execute("SELECT StaffID, FirstName, LastName FROM Staff_BasicData")}
        prefix, rows = "TotalDriver" if teams else "Total", []
        for who, name in people.items():
            both, ours = kept_rows.get(who, {}), mine.get(who, {})
            before, since = both.get("BeforeGameStart", {}), both.get("SinceGameStart", {})
            total = lambda column: (before.get(column) or 0) + (since.get(column) or 0)
            # A team's old total already counts races, not cars
            starts = (before.get("TotalDriverStarts") or 0) + (since.get("TotalUniqueStarts") or 0) if teams else total("TotalStarts")
            row = {"id": who, "name": name, "team": ours.get("team"), "team_id": who if teams else ours.get("team_id"),
                   "colour": colours.get(who, "#888888") if teams else ours.get("colour"), "races": starts,
                   "wins": total(f"{prefix}Wins"), "podiums": total(f"{prefix}Podiums"), "poles": total(f"{prefix}Poles"),
                   "fastest_laps": total(f"{prefix}FastestLaps"), "sprint_wins": total(f"{prefix}SprintWins"),
                   "titles": total("TotalConstructorChampionshipWins" if teams else "TotalChampionshipWins"),
                   # The game's own total since the career began leaves out sprints, so the championship tables are used for those years
                   "points": (before.get("TotalDriverPoints" if teams else "TotalPointsScored") or 0) + ours.get("points", 0),
                   "best_drivers": ours.get("best_drivers", 0), "rated": ours.get("races", 0)}
            if row["races"] or row["wins"] or row["podiums"] or teams:
                rows.append(row)
    else:
        rows = [{**r, "rated": r["races"]} for r in mine.values()]
    for r in rows:
        r["rates"] = {k: share(r[k], r["races"]) for k in ("wins", "podiums", "poles", "points")}
        r["rates"]["best_drivers"] = share(r["best_drivers"], r["rated"])
        r["milestones"] = _milestones(kept_rows.get(r["id"], {}), tracks)
    rows.sort(key=lambda r: (-r[by], -r["wins"], -r["podiums"], -r["points"], r["name"]))
    place = 0
    for i, r in enumerate(rows, 1):
        place = place if i > 1 and r[by] == rows[i - 2][by] else i
        r["place"] = place
    return {"by": by, "season": season, "seasons": seasons, "teams": teams, "rows": rows, "top": max((r[by] for r in rows), default=0) or 1,
            "career_start": career_start(con), "player_team": con.execute("SELECT TeamID FROM Player").fetchone()[0]}


def season_extras(con: sqlite3.Connection, season: int, kept=None) -> dict:
    """{"drivers": {name: totals}, "teams": {id: totals}} of one season, for the standings on the History page."""
    data = career(con, kept)
    weekends = _choose(data, season)
    return {"drivers": {d["name"]: d for d in _tally(weekends, data["tables"]).values()}, "teams": _tally(weekends, data["tables"], "team")}


# --- Driver ratings ---

def driver_ratings(con: sqlite3.Connection, season: int | None = None, everything: bool = False, driver: int | None = None, kept=None,
                   rules: dict | None = None) -> dict:
    """Every driver's rating (see rating.py) next to where the championship puts them, and one driver race by race."""
    data = career(con, kept)
    raced = {w["season"] for w in data["weekends"]}
    seasons = [s for s in data["seasons"] if s in raced]
    season = None if everything else season if season in raced else seasons[0] if seasons else None
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    rated = rating.ratings(data["weekends"], season, **(rules or {})) if seasons else {"drivers": [], "races": {}, "wet_races": 0}
    points = Counter()
    for s in (seasons if season is None else [season]):
        for r in data["tables"][s]["drivers"]:
            points[r["driver_id"]] += r["points"]
    drivers = rated["drivers"]
    by_points = sorted(drivers, key=lambda d: (-points[d["id"]], d["place"]))
    if season is not None:  # ties are already settled in the championship table
        order = {r["driver_id"]: r["position"] for r in data["tables"][season]["drivers"]}
        by_points.sort(key=lambda d: order.get(d["id"], 99))
    for i, d in enumerate(by_points, 1):
        d.update(points=points[d["id"]], points_place=i, better=i - d["place"])
    chosen = next((d for d in drivers if d["id"] == driver), None) or next((d for d in drivers if d["team_id"] == team), drivers[0] if drivers else None)
    races = rated["races"].get(chosen["id"], []) if chosen else []
    smooth = len(races) > SMOOTH_FROM
    chart = {"kind": "runs", "low": False, "from": 0, "to": max(1, len(races) - 1), "short": True,
             "labels": [r["code"] if season else f"{r['code']} {r['season'] % 100}" for r in races], "notes": [r["race"] for r in races],
             "series": [{"name": chosen["name"], "colour": chosen["colour"], "main": True,
                         "points": _smooth([[i, r["grade"]] for i, r in enumerate(races) if r["grade"] is not None], smooth)}]} if len(races) > 1 else None
    leaders = []
    if drivers:
        gem, luck, tough = max(drivers, key=lambda d: d["better"]), max(drivers, key=lambda d: d["unlucky"]), max(drivers, key=lambda d: d["mate_level"] or 0)
        leaders = [("Best driver", f"{drivers[0]['rating']:.1f}", drivers[0], "")]
        beats = [d for d in drivers if d["beat"] is not None]
        if beats:
            best = max(beats, key=lambda d: d["beat"])
            leaders.append(("Gets the most from the car", f"{best['beat']:+.1f}", best, f"places a race above a P{best['par']:.0f} car"))
        if gem["better"] > 0:
            leaders.append(("Most underrated", f"P{gem['place']}", gem, f"P{gem['points_place']} on points"))
        if tough["mate_level"]:
            leaders.append(("Toughest teammate", f"{tough['mate_level']:.1f}", tough, "had the strongest teammate"))
        if luck["unlucky"] >= 1:
            leaders.append(("Unluckiest", f"{luck['unlucky']:.0f}", luck, "points lost, not their fault"))
    return {**rated, "season": season, "seasons": seasons, "everything": everything, "player_team": team, "chosen": chosen, "chosen_races": races,
            "chart": chart, "smooth": SMOOTH if smooth else None, "leaders": leaders, "causes": CAUSES,
            "unchecked": sum(d["causes"]["unknown"] for d in drivers)}
