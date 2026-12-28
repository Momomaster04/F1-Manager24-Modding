"""What a save's home page shows: how the season is going, what's next, and the player's engine."""
from __future__ import annotations

import sqlite3

from . import queries, results

SHOWN = 5  # places at the top of each championship


def _short(rows: list[dict], team: int) -> list[dict]:
    """The top of a table, plus the player's own rows."""
    return [r for i, r in enumerate(rows) if i < SHOWN or r["team_id"] == team]


def _seats(con: sqlite3.Connection) -> dict[int, dict]:
    """Each driver's team now. Results only know it once they've raced."""
    names, colours = queries.team_names(con), queries.team_colours(con)
    return {driver: {"team_id": team, "team": names.get(team), "colour": colours.get(team, "#888888")} for driver, team in con.execute(
        "SELECT StaffID, TeamID FROM Staff_Contracts WHERE ContractType = 0 AND PosInTeam <= 2") if team in queries.f1_teams(con)}


def _weather(con: sqlite3.Connection, race: int) -> list[dict]:
    """[(session, kind, degrees)] of the next race, or nothing if the save doesn't have it."""
    columns = {r[1] for r in con.execute("PRAGMA table_info(Races)")}
    return [{"session": s, "kind": kind, "degrees": round(degrees)} for s in ("Practice", "Qualifying", "Race") if f"WeatherState{s}" in columns
            for kind, degrees in con.execute(f"SELECT WeatherState{s}, Temperature{s} FROM Races WHERE RaceID = ?", (race,))]


def view(con: sqlite3.Connection, kept=None) -> dict:
    season = results.season_results(con, kept=kept)
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    seats = _seats(con)
    drivers = [d if d["team_id"] else {**d, **seats.get(d["driver_id"], {})} for d in season["drivers"]]
    races = results.races(con, season["season"])
    coming = next((r for r in races if not r["finished"]), None)
    mine = next((t for t in season["teams"] if t["team_id"] == team), None)
    above = next((t for t in season["teams"] if mine and t["position"] == mine["position"] - 1), None)
    last = season["races"][-1] if season["races"] else None
    engines = queries.engines(con)
    car = next((t for t in engines["teams"] if t["team_id"] == team), None)
    maker = next((m for m in engines["manufacturers"] if car and m["id"] == car["on_car_id"]), None)
    return {
        "season": season["season"], "team_id": team, "raced": sum(r["finished"] for r in races), "races": races,
        "next": {**coming, "weather": _weather(con, coming["id"])} if coming else None,
        "mine": mine, "gap": above["points"] - mine["points"] if above else None, "above": above,
        "drivers": _short(drivers, team), "teams": _short(season["teams"], team),
        "last": last, "podium": last["sessions"].get("race", [])[:3] if last else [],
        "engine": maker, "engine_name": car["on_car"] if car else None,
    }
