"""Read-only race results and standings for the current season.

The game stores results as ID numbers (driver, team, race). The queries here join them to the
tables that hold the names. Only Formula 1 is shown (RaceFormula 1), not F2 or F3.
"""
from __future__ import annotations

import re
import sqlite3

from .queries import _loc_name, game_date, team_colours, team_names

F1 = 1
FINISHED = 2  # Races.State

# Races_Tracks.Name: (name shown, three-letter code for the season grid)
TRACKS = {
    "AlbertPark": ("Australia", "AUS"), "Bahrain": ("Bahrain", "BHR"), "Shanghai": ("China", "CHN"),
    "Baku": ("Azerbaijan", "AZE"), "Barcelona": ("Spain", "ESP"), "Monaco": ("Monaco", "MON"),
    "Montreal": ("Canada", "CAN"), "PaulRicard": ("France", "FRA"), "RedBullRing": ("Austria", "AUT"),
    "Silverstone": ("Great Britain", "GBR"), "Jeddah": ("Saudi Arabia", "KSA"), "Hungaroring": ("Hungary", "HUN"),
    "SpaFrancorchamps": ("Belgium", "BEL"), "Monza": ("Italy", "ITA"), "MarinaBay": ("Singapore", "SGP"),
    "Sochi": ("Russia", "RUS"), "Suzuka": ("Japan", "JPN"), "HermanosRodriguez": ("Mexico", "MEX"),
    "CircuitOfTheAmericas": ("United States", "USA"), "Interlagos": ("Brazil", "BRA"),
    "YasMarina": ("Abu Dhabi", "ABU"), "Miami": ("Miami", "MIA"), "Zandvoort": ("Netherlands", "NED"),
    "Imola": ("Emilia-Romagna", "EMI"), "Vegas": ("Las Vegas", "LVG"), "Qatar": ("Qatar", "QAT"),
}


def _person_name(loc_key: str) -> str:
    """'[StaffName_Surname_Perez1]' -> 'Perez'; custom names are stored as plain text."""
    custom = _loc_name(loc_key)
    if custom:
        return custom
    name = re.sub(r"\d+$", "", (loc_key or "").strip("[]").rsplit("_", 1)[-1])
    name = re.sub(r"^O(?=[A-Z])", "O'", name)  # OWard -> O'Ward
    # Keys run double names together: deVries -> de Vries, AndreaKimi -> Andrea Kimi, but not MacPherson
    return re.sub(r"(?<=[a-z])(?<!Mc)(?<!Mac)(?=[A-Z])", " ", name).replace("vander ", "van der ")


def race_time(seconds: float) -> str:
    """4714.513 -> '1:18:34.513'."""
    millis = round(seconds * 1000)
    minutes, millis = divmod(millis, 60_000)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02d}:{millis // 1000:02d}.{millis % 1000:03d}"


def lap_time(seconds: float | None) -> str:
    """103.206 -> '1:43.206'. Blank if no lap was set."""
    if not seconds or seconds <= 0:
        return ""
    minutes, millis = divmod(round(seconds * 1000), 60_000)
    return f"{minutes}:{millis // 1000:02d}.{millis % 1000:03d}"


def _finish(retired: int, laps: int, gap: float, total: float, winner_laps: int, position: int) -> str:
    """How the finish is shown: the winner's time, a gap, laps down or a retirement."""
    if retired:
        return f"Retired, lap {laps}"
    if position == 1:
        return race_time(total)
    down = winner_laps - laps
    return f"+{down} lap{'s' if down != 1 else ''}" if down > 0 else f"+{gap:.3f}"


def races(con: sqlite3.Connection, season: int) -> list[dict]:
    """The season's F1 calendar in order."""
    out = []
    for number, (race_id, day, state, track) in enumerate(con.execute(
            "SELECT r.RaceID, r.Day, r.State, t.Name FROM Races r "
            "JOIN Races_Tracks t ON t.TrackID = r.TrackID "
            "WHERE r.SeasonID = ? ORDER BY r.Day", (season,)), 1):
        name, code = TRACKS.get(track, (track, track[:3].upper()))
        out.append({"id": race_id, "round": number, "date": game_date(day), "name": name, "code": code,
                    "finished": state == FINISHED})
    return out


def race_result(con: sqlite3.Connection, race_id: int) -> list[dict]:
    """The full finishing order of one race."""
    teams, colours = team_names(con), team_colours(con)
    rows = con.execute(
        "SELECT r.FinishingPos, r.DriverID, s.FirstName, s.LastName, r.TeamID, r.StartingPos, r.Laps, r.Time, "
        "r.FastestLap, r.Points, r.DNF FROM Races_Results r "
        "JOIN Staff_BasicData s ON s.StaffID = r.DriverID "
        "WHERE r.RaceID = ? ORDER BY r.FinishingPos", (race_id,)).fetchall()
    if not rows:
        return []
    winner_laps, winner_time = rows[0][6], rows[0][7]
    fastest = min((r[8] for r in rows if r[8] and r[8] > 0), default=None)
    return [{
        "position": pos, "driver_id": driver, "driver": f"{_person_name(first)} {_person_name(last)}",
        "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"), "team_id": team,
        "grid": grid, "gained": grid - pos, "retired": bool(dnf), "points": points,
        "finish": _finish(dnf, laps, time - winner_time, time, winner_laps, pos),
        "best_lap": lap_time(lap), "fastest_lap": fastest is not None and lap == fastest,
    } for pos, driver, first, last, team, grid, laps, time, lap, points, dnf in rows]


def sprint_result(con: sqlite3.Connection, race_id: int) -> list[dict]:
    """The finishing order of a weekend's F1 sprint, or an empty list if there wasn't one."""
    teams, colours = team_names(con), team_colours(con)
    rows = con.execute(
        "SELECT r.FinishingPos, r.DriverID, s.FirstName, s.LastName, r.TeamID, r.LapCount, r.TimeDeltaFromLead, "
        "r.RaceTime, r.ChampionshipPoints, r.DNF FROM Races_SprintResults r "
        "JOIN Staff_BasicData s ON s.StaffID = r.DriverID "
        "WHERE r.RaceID = ? AND r.RaceFormula = ? ORDER BY r.FinishingPos", (race_id, F1)).fetchall()
    return [{
        "position": pos, "driver_id": driver, "driver": f"{_person_name(first)} {_person_name(last)}",
        "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"), "team_id": team,
        "points": points, "retired": bool(dnf), "finish": _finish(dnf, laps, gap, time, rows[0][5], pos),
    } for pos, driver, first, last, team, laps, gap, time, points, dnf in rows]


def season_results(con: sqlite3.Connection, race_id: int | None = None) -> dict:
    """Standings, the season grid and one race in full (the latest finished one by default)."""
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    player_team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    teams, colours = team_names(con), team_colours(con)
    calendar = races(con, season)
    finished = [r for r in calendar if r["finished"]]

    # Every driver's result in every race: {driver: {race: cell}}
    cells: dict[int, dict[int, dict]] = {}
    tally: dict[int, dict[str, int]] = {}
    driver_team: dict[int, int] = {}
    for driver, team, race, pos, points, dnf in con.execute(
            "SELECT x.DriverID, x.TeamID, x.RaceID, x.FinishingPos, x.Points, x.DNF FROM Races_Results x "
            "JOIN Races r ON r.RaceID = x.RaceID WHERE r.SeasonID = ? ORDER BY r.Day", (season,)):
        cells.setdefault(driver, {})[race] = {"position": pos, "points": points, "retired": bool(dnf), "sprint": None}
        driver_team[driver] = team  # ends up as the team of their latest race
        for owner in (("driver", driver), ("team", team)):
            t = tally.setdefault(owner, {"wins": 0, "podiums": 0})
            t["wins"] += pos == 1
            t["podiums"] += pos <= 3
    for driver, race, pos in con.execute(
            "SELECT DriverID, RaceID, FinishingPos FROM Races_SprintResults "
            "WHERE SeasonID = ? AND RaceFormula = ? AND ChampionshipPoints > 0", (season, F1)):
        if race in cells.get(driver, {}):
            cells[driver][race]["sprint"] = pos

    none = {"wins": 0, "podiums": 0}
    drivers = [{
        "position": pos, "driver_id": driver, "driver": f"{_person_name(first)} {_person_name(last)}",
        "team_id": driver_team.get(driver), "team": teams.get(driver_team.get(driver), "–"),
        "colour": colours.get(driver_team.get(driver), "#888888"), "points": points,
        "cells": [cells.get(driver, {}).get(r["id"]) for r in finished], **tally.get(("driver", driver), none),
    } for pos, driver, first, last, points in con.execute(
        "SELECT d.Position, d.DriverID, s.FirstName, s.LastName, d.Points FROM Races_DriverStandings d "
        "JOIN Staff_BasicData s ON s.StaffID = d.DriverID "
        "WHERE d.SeasonID = ? AND d.RaceFormula = ? ORDER BY d.Position", (season, F1))]
    constructors = [{
        "position": pos, "team_id": team, "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"),
        "points": points, **tally.get(("team", team), none),
    } for pos, team, points in con.execute(
        "SELECT Position, TeamID, Points FROM Races_TeamStandings WHERE SeasonID = ? AND RaceFormula = ? "
        "ORDER BY Position", (season, F1))]

    chosen = next((r for r in finished if r["id"] == race_id), finished[-1] if finished else None)
    return {"season": season, "player_team": player_team, "races": finished, "total_races": len(calendar),
            "drivers": drivers, "teams": constructors, "race": chosen,
            "result": race_result(con, chosen["id"]) if chosen else [],
            "sprint": sprint_result(con, chosen["id"]) if chosen else []}
