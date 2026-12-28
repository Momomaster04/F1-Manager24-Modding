"""Read-only results and standings: every session of every season since the career began.

The game stores results as ID numbers (driver, team, race). The queries here join them to the
tables that hold the names. Only Formula 1 is shown (RaceFormula 1), not F2 or F3.
"""
from __future__ import annotations

import re
import sqlite3

from .queries import _loc_name, career_start, game_date, player_team, team_colours, team_names
from .retirements import causes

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


def _columns(con: sqlite3.Connection, table: str) -> set[str]:
    return {c[1] for c in con.execute(f"PRAGMA table_info({table})")}


MOVES = {"overtakes": "SuccessfulOvertakes", "failed_overtakes": "FailedOvertakes", "defends": "SuccessfulDefends", "failed_defends": "FailedDefends"}


def races(con: sqlite3.Connection, season: int) -> list[dict]:
    """The season's F1 calendar in order."""
    out = []
    rain = [c if c in _columns(con, "Races") else "0" for c in ("RainRace", "RainQualifying")]
    for number, (race_id, day, state, track, wet, wet_qualifying) in enumerate(con.execute(
            f"SELECT r.RaceID, r.Day, r.State, t.Name, {', '.join(rain)} FROM Races r "
            "JOIN Races_Tracks t ON t.TrackID = r.TrackID "
            "WHERE r.SeasonID = ? ORDER BY r.Day", (season,)), 1):
        name, code = TRACKS.get(track, (track, track[:3].upper()))
        out.append({"id": race_id, "round": number, "date": game_date(day), "name": name, "code": code,
                    "finished": state == FINISHED, "wet": bool(wet), "wet_qualifying": bool(wet_qualifying)})
    return out


def race_result(con: sqlite3.Connection, race_id: int) -> list[dict]:
    """The full finishing order of one race."""
    teams, colours = team_names(con), team_colours(con)
    moves = "".join(f", r.{c}" for c in MOVES.values()) if set(MOVES.values()) <= _columns(con, "Races_Results") else ""
    rows = con.execute(
        "SELECT r.FinishingPos, r.DriverID, s.FirstName, s.LastName, r.TeamID, r.StartingPos, r.Laps, r.Time, "
        f"r.FastestLap, r.Points, r.DNF, r.Season{moves} FROM Races_Results r "
        "JOIN Staff_BasicData s ON s.StaffID = r.DriverID "
        "WHERE r.RaceID = ? ORDER BY r.FinishingPos", (race_id,)).fetchall()
    if not rows:
        return []
    winner_laps, winner_time = rows[0][6], rows[0][7]
    fastest = min((r[8] for r in rows if r[8] and r[8] > 0), default=None)
    why = causes(con, rows[0][11]) if any(r[10] for r in rows) else {}
    return [{
        "position": pos, "driver_id": driver, "driver": f"{_person_name(first)} {_person_name(last)}",
        "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"), "team_id": team,
        "grid": grid, "gained": grid - pos, "retired": bool(dnf), "points": points,
        "finish": _finish(dnf, laps, time - winner_time, time, winner_laps, pos),
        "best_lap": lap_time(lap), "fastest_lap": fastest is not None and lap == fastest, "laps": laps, "seconds": time,
        "cause": why.get((race_id, driver)), **dict(zip(MOVES, made)),
    } for pos, driver, first, last, team, grid, laps, time, lap, points, dnf, _, *made in rows]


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


# Races_PracticeResults.BestLapTyre
TYRES = {0: "Hard", 1: "Medium", 2: "Soft", 3: "Intermediate", 4: "Wet"}
SESSIONS = {"practice1": "Practice 1", "practice2": "Practice 2", "practice3": "Practice 3",
            "sprint_qualifying": "Sprint qualifying", "sprint": "Sprint", "qualifying": "Qualifying", "race": "Race"}


def practice_result(con: sqlite3.Connection, race_id: int, session: int) -> list[dict]:
    """One practice session, fastest lap first. Drivers without a time go last."""
    teams, colours = team_names(con), team_colours(con)
    rows = con.execute(
        "SELECT p.DriverID, s.FirstName, s.LastName, p.TeamID, p.BestLapTime, p.BestLapTyre, p.LapCount "
        "FROM Races_PracticeResults p JOIN Staff_BasicData s ON s.StaffID = p.DriverID "
        "WHERE p.RaceID = ? AND p.RaceFormula = ? AND p.PracticeSession = ? "
        "ORDER BY p.BestLapTime <= 0, p.BestLapTime", (race_id, F1, session)).fetchall()
    best = rows[0][4] if rows else 0
    return [{
        "position": pos, "driver_id": driver, "driver": f"{_person_name(first)} {_person_name(last)}",
        "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"), "team_id": team,
        "time": lap_time(lap), "gap": f"+{lap - best:.3f}" if pos > 1 and lap > 0 else "",
        "tyre": TYRES.get(tyre, "") if lap > 0 else "", "laps": laps,
    } for pos, (driver, first, last, team, lap, tyre, laps) in enumerate(rows, 1)]


def seconds(text: str | None) -> float | None:
    """'1:43.206' or '1:18:34.513' -> seconds. None if it isn't a time."""
    if not text or not re.fullmatch(r"(\d+:)*\d+\.\d+", text):
        return None
    total = 0.0
    for part in text.split(":"):
        total = total * 60 + float(part)
    return total


def qualifying_result(con: sqlite3.Connection, race_id: int, sprint: bool = False) -> list[dict]:
    """Qualifying with each driver's Q1, Q2 and Q3 times, in final order (before any grid penalties)."""
    teams, colours = team_names(con), team_colours(con)
    drivers: dict[int, dict] = {}
    for stage, pos, driver, first, last, team, lap, laps in con.execute(
            "SELECT q.QualifyingStage, q.FinishingPos, q.DriverID, s.FirstName, s.LastName, q.TeamID, q.FastestLap, "
            "q.LapCount FROM Races_QualifyingResults q JOIN Staff_BasicData s ON s.StaffID = q.DriverID "
            "WHERE q.RaceID = ? AND q.RaceFormula = ? AND q.SprintShootout = ? ORDER BY q.QualifyingStage",
            (race_id, F1, int(sprint))):
        row = drivers.setdefault(driver, {
            "driver_id": driver, "driver": f"{_person_name(first)} {_person_name(last)}", "team_id": team,
            "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"), "times": ["", "", ""], "laps": 0})
        row["position"] = pos  # their place in the last part they reached is their final place
        row["times"][stage - 1] = lap_time(lap) or "No time"
        row["laps"] += laps
    return sorted(drivers.values(), key=lambda r: r["position"])


def fastest_times(rows: list[dict]) -> list[str]:
    """The quickest time in practice, or in each of Q1, Q2 and Q3. Blank where nobody set one.

    Works from the times as shown, so it also covers sessions kept in our own results file.
    """
    columns = zip(*(r["times"] if "times" in r else [r.get("time", "")] for r in rows))
    # Shorter first, so 9:59.999 beats 10:00.000
    return [min((t for t in times if t and t != "No time"), key=lambda t: (len(t), t), default="") for times in columns]


def weekend_sessions(con: sqlite3.Connection, race_id: int) -> dict[str, list[dict]]:
    """Every session of a weekend that the save has results for."""
    found = {f"practice{n}": practice_result(con, race_id, n) for n in (1, 2, 3)}
    found["sprint_qualifying"] = qualifying_result(con, race_id, sprint=True)
    found["sprint"] = sprint_result(con, race_id)
    found["qualifying"] = qualifying_result(con, race_id)
    found["race"] = race_result(con, race_id)
    return {name: rows for name, rows in found.items() if rows}


def weekends(con: sqlite3.Connection, season: int) -> list[dict]:
    """The finished race weekends of a season, each with all its sessions."""
    return [{**r, "sessions": weekend_sessions(con, r["id"])} for r in races(con, season) if r["finished"]]


def standings(con: sqlite3.Connection, season: int) -> dict:
    """A season's championship tables, and how many races it has."""
    teams, colours = team_names(con), team_colours(con)
    drivers = [{"position": pos, "driver_id": driver, "driver": f"{_person_name(first)} {_person_name(last)}",
                "points": points} for pos, driver, first, last, points in con.execute(
        "SELECT d.Position, d.DriverID, s.FirstName, s.LastName, d.Points FROM Races_DriverStandings d "
        "JOIN Staff_BasicData s ON s.StaffID = d.DriverID "
        "WHERE d.SeasonID = ? AND d.RaceFormula = ? ORDER BY d.Position", (season, F1))]
    constructors = [{"position": pos, "team_id": team, "team": teams.get(team, "?"),
                     "colour": colours.get(team, "#888888"), "points": points} for pos, team, points in con.execute(
        "SELECT Position, TeamID, Points FROM Races_TeamStandings WHERE SeasonID = ? AND RaceFormula = ? "
        "ORDER BY Position", (season, F1))]
    return {"season": season, "drivers": drivers, "teams": constructors, "total_races": len(races(con, season))}


def live_seasons(con: sqlite3.Connection) -> list[int]:
    """The career's seasons that are still in the save, oldest first. The current one is always included."""
    current = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    past = con.execute("SELECT DISTINCT SeasonID FROM Races_DriverStandings WHERE RaceFormula = ? AND SeasonID >= ? "
                       "AND SeasonID < ? ORDER BY SeasonID", (F1, career_start(con), current))
    return [s for (s,) in past] + [current]


def season_results(con: sqlite3.Connection, race_id: int | None = None, season: int | None = None,
                   session: str | None = None, kept=None) -> dict:
    """One season's standings and season grid, and one session in full (the latest race by default).

    `kept` is this save's shelf in our own results file (see archive.py). It fills in sessions and
    whole seasons that the game has deleted.
    """
    current = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    live = live_seasons(con)
    shelved = kept.seasons() if kept else {}
    seasons = sorted({*live, *(s for s in shelved if s < current)}, reverse=True)
    season = season if season in seasons else current

    if season in live:
        table, mine = standings(con, season), player_team(con, season)
        rounds = weekends(con, season)
        for w in rounds:
            if kept:
                w["sessions"] = {**kept.sessions(con, w["id"]), **w["sessions"]}
    else:
        table, mine = shelved[season], shelved[season]["player_team"]
        rounds = kept.weekends(season)
    if mine is None:
        mine = con.execute("SELECT TeamID FROM Player").fetchone()[0]

    # Every driver's result in every race, and wins and podiums for drivers and teams
    cells: dict[int, dict[int, dict]] = {}
    tally: dict[tuple, dict[str, int]] = {}
    drove_for: dict[int, dict] = {}
    for w in rounds:
        sprint = {r["driver_id"]: r["position"] for r in w["sessions"].get("sprint", []) if r["points"] > 0}
        for r in w["sessions"].get("race", []):
            cells.setdefault(r["driver_id"], {})[w["id"]] = {
                "position": r["position"], "points": r["points"], "retired": r["retired"],
                "sprint": sprint.get(r["driver_id"])}
            drove_for[r["driver_id"]] = r  # ends up as the team of their latest race
            for owner in (("driver", r["driver_id"]), ("team", r["team_id"])):
                t = tally.setdefault(owner, {"wins": 0, "podiums": 0})
                t["wins"] += r["position"] == 1
                t["podiums"] += r["position"] <= 3

    none = {"wins": 0, "podiums": 0}
    no_team = {"team_id": None, "team": "–", "colour": "#888888"}
    drivers = [{**d, **{k: drove_for.get(d["driver_id"], no_team)[k] for k in no_team},
                "cells": [cells.get(d["driver_id"], {}).get(w["id"]) for w in rounds],
                **tally.get(("driver", d["driver_id"]), none)} for d in table["drivers"]]
    constructors = [{**t, **tally.get(("team", t["team_id"]), none)} for t in table["teams"]]

    # Some careers give a point for pole. It counts in the standings but isn't part of any race's points.
    shown = sum(r["points"] for w in rounds for s in ("race", "sprint") for r in w["sessions"].get(s, []))
    pole_points = sum(d["points"] for d in table["drivers"]) - shown
    chosen = next((w for w in rounds if w["id"] == race_id), rounds[-1] if rounds else None)
    held = chosen["sessions"] if chosen else {}
    session = session if session in held else "race"
    return {"season": season, "seasons": seasons, "current": season == current, "player_team": mine, "races": rounds,
            "total_races": table["total_races"], "drivers": drivers, "teams": constructors, "race": chosen,
            "sessions": [(key, label) for key, label in SESSIONS.items() if key in held],
            "pole_points": bool(rounds) and pole_points == len(rounds), "session": session, "rows": held.get(session, []),
            "fastest": fastest_times(held.get(session, [])),
            "saved_from": kept.start() if kept else None}
