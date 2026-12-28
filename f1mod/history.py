"""Read-only history: past champions and final standings.

The game only keeps the standings of the last five seasons (the current one and four before it)
and drops the oldest each year.
"""
from __future__ import annotations

import sqlite3

from . import lineup
from .queries import career_start, player_team, team_colours, team_names
from .results import F1, _person_name


def past_seasons(con: sqlite3.Connection) -> list[int]:
    """Finished seasons the save still has standings for, newest first."""
    return [s for (s,) in con.execute(
        "SELECT DISTINCT d.SeasonID FROM Races_DriverStandings d, Player_State p "
        "WHERE d.RaceFormula = ? AND d.SeasonID < p.CurrentSeason ORDER BY d.SeasonID DESC", (F1,))]


def final_standings(con: sqlite3.Connection, season: int) -> dict:
    """Final driver and team standings of one season, with wins and podiums where they're known.

    The race results the game ships for real seasons have gaps (18 of 2021's 22 races, and
    most of the drivers missing from some 2023 races), so only career seasons are counted.
    """
    teams, colours = team_names(con), team_colours(con)
    complete = season >= career_start(con)
    mine = player_team(con, season)
    drove_for, tally = {}, {}
    for driver, team, pos in con.execute(
            "SELECT DriverID, TeamID, FinishingPos FROM Races_Results WHERE Season = ? ORDER BY RaceID", (season,)):
        drove_for[driver] = team  # ends up as their last team of the season
        for owner in (("driver", driver), ("team", team)):
            t = tally.setdefault(owner, {"wins": 0, "podiums": 0})
            t["wins"] += pos == 1
            t["podiums"] += pos <= 3

    def counts(owner):
        if not complete:
            return {"wins": None, "podiums": None}
        return tally.get(owner, {"wins": 0, "podiums": 0})

    drivers = [{
        "position": pos, "driver": f"{_person_name(first)} {_person_name(last)}", "points": points,
        "team_id": drove_for.get(driver), "team": teams.get(drove_for.get(driver), "–"),
        "colour": colours.get(drove_for.get(driver), "#888888"), **counts(("driver", driver)),
    } for pos, driver, first, last, points in con.execute(
        "SELECT d.Position, d.DriverID, s.FirstName, s.LastName, d.Points FROM Races_DriverStandings d "
        "JOIN Staff_BasicData s ON s.StaffID = d.DriverID "
        "WHERE d.SeasonID = ? AND d.RaceFormula = ? ORDER BY d.Position", (season, F1))]
    then = lineup.engines_then(con)
    # LEFT JOIN: keep the team even if its engine supplier wasn't recorded
    constructors = [{
        "position": pos, "team_id": team, "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"),
        "engine": then.get((season, team)) or engine or "–", "points": points, **counts(("team", team)),
    } for pos, team, points, engine in con.execute(
        "SELECT t.Position, t.TeamID, t.Points, e.Name FROM Races_TeamStandings t "
        "LEFT JOIN Parts_TeamHistory h ON h.SeasonID = t.SeasonID AND h.TeamID = t.TeamID "
        "LEFT JOIN Parts_Enum_EngineManufacturers e ON e.Value = h.EngineManufacturer "
        "WHERE t.SeasonID = ? AND t.RaceFormula = ? ORDER BY t.Position", (season, F1))]
    return {"season": season, "drivers": drivers, "teams": constructors, "complete": complete, "player_team": mine,
            "you": next((t for t in constructors if t["team_id"] == mine), None)}


def career_history(con: sqlite3.Connection, season: int | None = None, kept: dict[int, dict] | None = None) -> dict:
    """Everything on the History page. `season` picks the standings shown (the latest one by default).

    `kept` holds final standings from our own results file, for seasons the game has deleted.
    """
    current = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    found = {s: v for s, v in (kept or {}).items() if s < current}
    found.update({s: final_standings(con, s) for s in past_seasons(con)})
    seasons = [found[s] for s in sorted(found, reverse=True)]
    chosen = next((s for s in seasons if s["season"] == season), seasons[0] if seasons else None)
    return {"seasons": seasons, "chosen": chosen}
