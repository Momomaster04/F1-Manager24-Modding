"""Pit crews, team rating and what each board expects."""
from __future__ import annotations

import sqlite3

from .queries import f1_teams, team_colours, team_names

# Staff_Enum_PerformanceStatTypes, in the order of a pit stop
PIT_SKILLS = {32: "Jacks", 40: "Wheel gun", 41: "Wheel off", 42: "Wheel on", 34: "Front wing", 35: "Release",
              36: "Speed", 39: "Car setup"}
FATIGUE = 38  # not a skill: it's out of 1,000, and the game moves it with training and races
GOALS = {0: "Win the championship", 1: "Top 3", 2: "Top 5"}  # Board_Enum_ObjectiveTypes and its ExpectedRank
ONGOING = 0
LIMITS = {"pit": (1, 100), "target": (1, 10), "confidence": (1, 100)}  # the board has given up on you at 0
LONGEST_GOAL = 5  # seasons after this one


def _season(con: sqlite3.Connection) -> int:
    return con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]


def _teams(con: sqlite3.Connection) -> list[dict]:
    names, colours = team_names(con), team_colours(con)
    return [{"id": t, "name": names[t].strip(), "colour": colours.get(t, "#888888")} for t in f1_teams(con)]


def _player(con: sqlite3.Connection) -> int:
    return con.execute("SELECT TeamID FROM Player").fetchone()[0]


def _whole(label: str, value: int, limit: str) -> None:
    low, high = LIMITS[limit]
    if value != int(value) or not low <= value <= high:
        raise ValueError(f"{label} must be a whole number between {low} and {high} (got {value:,})")


def pit_crews(con: sqlite3.Connection) -> dict:
    """Every pit crew's skills, best first."""
    values: dict[int, dict[int, float]] = {}
    for team, stat, value in con.execute("SELECT TeamID, StatID, Val FROM Staff_PitCrew_PerformanceStats"):
        values.setdefault(team, {})[stat] = value
    rows = []
    for t in _teams(con):
        mine = values.get(t["id"], {})
        skills = {s: round(mine[s]) for s in PIT_SKILLS if s in mine}
        if len(skills) == len(PIT_SKILLS):
            rows.append({**t, "skills": skills, "average": sum(skills.values()) / len(skills),
                         "fatigue": round(mine.get(FATIGUE, 0) / 10)})
    rows.sort(key=lambda r: (-r["average"], r["name"]))
    return {"view": "pit", "teams": rows, "skills": PIT_SKILLS, "limit": LIMITS["pit"], "player_team": _player(con)}


def set_pit_crew(con: sqlite3.Connection, team_id: int, skills: dict[int, int]) -> list[str]:
    row = next((t for t in pit_crews(con)["teams"] if t["id"] == team_id), None)
    if row is None:
        raise ValueError("this team has no pit crew in the save")
    changes = {}
    for stat, value in skills.items():
        if stat not in PIT_SKILLS:
            raise ValueError(f"pit crews have no skill {stat}")
        _whole(f"{row['name']} {PIT_SKILLS[stat].lower()}", value, "pit")
        if value != row["skills"][stat]:
            changes[stat] = value
    for stat, value in changes.items():
        # The game's training screen forecasts from the start-of-month value, so an edit has to move that too.
        con.execute("UPDATE Staff_PitCrew_PerformanceStats SET Val = ?, MonthStartVal = ? WHERE TeamID = ? AND StatID = ?",
                    (value, value, team_id, stat))
    return [f"{PIT_SKILLS[s]}: {row['skills'][s]} → {v}" for s, v in changes.items()]


def board(con: sqlite3.Connection) -> dict:
    """Each team's rating and targets, and the player's board confidence."""
    season, player = _season(con), _player(con)
    ratings = dict(con.execute(
        "SELECT TeamID, PtsFromConstructorResults + PtsFromDriverResults + PtsFromSeasonsEntered + PtsFromChampionshipsWon "
        "+ PtsFromNewTeamHype FROM Board_TeamRating WHERE SeasonID = ?", (season,)))
    targets = dict(con.execute("SELECT TeamID, TargetPos FROM Board_SeasonObjectives WHERE SeasonID = ? AND State = ?", (season, ONGOING)))
    goals = {}
    for team, start, kind, end in con.execute("SELECT TeamID, StartYear, Type, TargetEndYear FROM Board_Objectives "
                                              "WHERE State = ? AND StartYear <= ? ORDER BY StartYear", (ONGOING, season)):
        goals[team] = {"start": start, "kind": kind, "end": end}  # the newest one counts
    rows = [{**t, "rating": ratings.get(t["id"]), "target": targets.get(t["id"]), "goal": goals.get(t["id"])} for t in _teams(con)]
    rows.sort(key=lambda r: (-(r["rating"] or 0), r["name"]))
    confidence = con.execute("SELECT Confidence FROM Board_Confidence WHERE Season = ?", (season,)).fetchone()
    levels = con.execute("SELECT Name, UpperBound FROM Board_Enum_ConfidenceLevels ORDER BY UpperBound").fetchall()
    value = confidence[0] if confidence else None
    return {"view": "board", "season": season, "player_team": player, "teams": rows, "goals": GOALS,
            "places": range(LIMITS["target"][0], LIMITS["target"][1] + 1), "years": range(season, season + LONGEST_GOAL + 1),
            "confidence": value, "limit": LIMITS["confidence"],
            "level": next((n for n, top in levels if value is not None and value <= top), None),
            "payments": dict(con.execute("SELECT SeasonExpectation, Budget FROM Board_Payments"))}


def set_confidence(con: sqlite3.Connection, value: int) -> list[str]:
    now = board(con)
    if now["confidence"] is None:
        raise ValueError("this save has no board confidence for this season")
    _whole("Board confidence", value, "confidence")
    if value == now["confidence"]:
        return []
    con.execute("UPDATE Board_Confidence SET Confidence = ? WHERE Season = ?", (value, now["season"]))
    return [f"Board confidence: {now['confidence']} → {value}"]


def set_targets(con: sqlite3.Connection, team_id: int, target: int | None = None, goal: int | None = None,
                end: int | None = None) -> list[str]:
    """Change this season's target place, and the long-term goal and its last year. None leaves one alone."""
    data = board(con)
    row = next((t for t in data["teams"] if t["id"] == team_id), None)
    if row is None:
        raise ValueError("not an F1 team")
    lines = []
    if target is not None and target != row["target"]:
        if row["target"] is None:
            raise ValueError(f"{row['name']} has no target for this season")
        _whole(f"{row['name']}'s target", target, "target")
        lines.append(f"Target in {data['season']}: P{row['target']} → P{target}")
    now = row["goal"]
    if (goal is not None or end is not None) and now is None:
        raise ValueError(f"{row['name']} has no long-term goal to change")
    if goal is not None and goal != now["kind"]:
        if goal not in GOALS:
            raise ValueError("no such long-term goal")
        lines.append(f"Long-term goal: {GOALS[now['kind']]} → {GOALS[goal]}")
    if end is not None and end != now["end"]:
        if end not in data["years"]:
            raise ValueError(f"{row['name']}'s goal must end between {data['years'][0]} and {data['years'][-1]} (got {end})")
        lines.append(f"Goal deadline: {now['end']} → {end}")
    if target is not None:
        con.execute("UPDATE Board_SeasonObjectives SET TargetPos = ? WHERE TeamID = ? AND SeasonID = ?", (target, team_id, data["season"]))
    if goal is not None or end is not None:
        con.execute("UPDATE Board_Objectives SET Type = ?, TargetEndYear = ? WHERE TeamID = ? AND StartYear = ?",
                    (now["kind"] if goal is None else goal, now["end"] if end is None else end, team_id, now["start"]))
    return lines