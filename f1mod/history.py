"""Read-only history: past champions, final standings and all-time records.

The game only keeps the standings of the last five seasons (the current one and four before it)
and drops the oldest each year. All-time records are kept separately, in one table for before
the career began and one for since.
"""
from __future__ import annotations

import sqlite3

from .queries import game_date, team_colours, team_names
from .results import F1, _person_name


def past_seasons(con: sqlite3.Connection) -> list[int]:
    """Finished seasons the save still has standings for, newest first."""
    return [s for (s,) in con.execute(
        "SELECT DISTINCT d.SeasonID FROM Races_DriverStandings d, Player_State p "
        "WHERE d.RaceFormula = ? AND d.SeasonID < p.CurrentSeason ORDER BY d.SeasonID DESC", (F1,))]


def career_start(con: sqlite3.Connection) -> int:
    """The first season of the player's career."""
    return game_date(con.execute("SELECT FirstGameDay FROM Player").fetchone()[0]).year


def player_team(con: sqlite3.Connection, season: int) -> int | None:
    """The team the player was running at the end of a season, or None before their career."""
    if season < career_start(con):
        return None
    for team, start, end in con.execute("SELECT TeamID, StartDay, EndDay FROM Player_History ORDER BY StartDay DESC"):
        if game_date(start).year <= season and (end is None or game_date(end).year > season):
            return team
    return None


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
    # LEFT JOIN: keep the team even if its engine supplier wasn't recorded
    constructors = [{
        "position": pos, "team_id": team, "team": teams.get(team, "?"), "colour": colours.get(team, "#888888"),
        "engine": engine or "–", "points": points, **counts(("team", team)),
    } for pos, team, points, engine in con.execute(
        "SELECT t.Position, t.TeamID, t.Points, e.Name FROM Races_TeamStandings t "
        "LEFT JOIN Parts_TeamHistory h ON h.SeasonID = t.SeasonID AND h.TeamID = t.TeamID "
        "LEFT JOIN Parts_Enum_EngineManufacturers e ON e.Value = h.EngineManufacturer "
        "WHERE t.SeasonID = ? AND t.RaceFormula = ? ORDER BY t.Position", (season, F1))]
    return {"season": season, "drivers": drivers, "teams": constructors, "complete": complete, "player_team": mine,
            "you": next((t for t in constructors if t["team_id"] == mine), None)}


# Record shown: (column in the driver tables, column in the team tables)
RECORDS = {
    "titles": ("TotalChampionshipWins", "TotalConstructorChampionshipWins"),
    "wins": ("TotalWins", "TotalDriverWins"),
    "podiums": ("TotalPodiums", "TotalDriverPodiums"),
    "poles": ("TotalPoles", "TotalDriverPoles"),
    "fastest_laps": ("TotalFastestLaps", "TotalDriverFastestLaps"),
}


def _records(con: sqlite3.Connection, table: str, id_column: str, which: int, where: str = "") -> dict[int, dict]:
    """{id: {record: (total, since the career began)}} from a pair of Before/Since tables."""
    columns = ", ".join(c[which] for c in RECORDS.values())
    out: dict[int, dict] = {}
    for period in ("BeforeGameStart", "SinceGameStart"):
        for row_id, *values in con.execute(f"SELECT {id_column}, {columns} FROM {table}{period} {where}"):
            row = out.setdefault(row_id, {name: (0, 0) for name in RECORDS})
            for name, value in zip(RECORDS, values):
                total, since = row[name]
                row[name] = (total + (value or 0), since + ((value or 0) if period == "SinceGameStart" else 0))
    return out


def _best_first(rows: list[dict]) -> list[dict]:
    return sorted(rows, key=lambda r: [-r[k][0] for k in ("titles", "wins", "podiums", "poles")] + [r["name"]])


def driver_records(con: sqlite3.Connection) -> list[dict]:
    """All-time F1 records of every driver in the save with a podium, or with a race seat now."""
    names = {s: f"{_person_name(f)} {_person_name(l)}" for s, f, l in con.execute(
        "SELECT StaffID, FirstName, LastName FROM Staff_BasicData")}
    # Seats come from contracts, not standings: before a season starts the standings are incomplete.
    # Staff type 0 is a driver, contract type 0 a current contract, and seats 1 and 2 are the race seats.
    racing = {d for (d,) in con.execute(
        "SELECT c.StaffID FROM Staff_Contracts c JOIN Staff_GameData g ON g.StaffID = c.StaffID "
        "JOIN Teams t ON t.TeamID = c.TeamID "
        "WHERE g.StaffType = 0 AND c.ContractType = 0 AND c.PosInTeam IN (1, 2) AND t.Formula = ?", (F1,))}
    records = _records(con, "Staff_Driver_RaceRecord", "StaffID", 0, f"WHERE Formula = {F1}")
    return _best_first([{"name": names[d], "racing": d in racing, **r} for d, r in records.items()
                        if d in names and (d in racing or r["podiums"][0] or r["titles"][0])])


def team_records(con: sqlite3.Connection) -> list[dict]:
    """All-time records of the current F1 teams."""
    names, colours = team_names(con), team_colours(con)
    records = _records(con, "Teams_RaceRecord", "TeamID", 1)
    return _best_first([{"name": names[t], "team": names[t], "team_id": t, "colour": colours.get(t, "#888888"),
                         **records.get(t, {name: (0, 0) for name in RECORDS})}
                        for (t,) in con.execute("SELECT TeamID FROM Teams WHERE Formula = 1")])


def career_history(con: sqlite3.Connection, season: int | None = None) -> dict:
    """Everything on the History page. `season` picks the standings shown (the latest one by default)."""
    seasons = [final_standings(con, s) for s in past_seasons(con)]
    chosen = next((s for s in seasons if s["season"] == season), seasons[0] if seasons else None)
    return {"seasons": seasons, "chosen": chosen, "drivers": driver_records(con), "teams": team_records(con),
            "player_team": con.execute("SELECT TeamID FROM Player").fetchone()[0],
            "career_start": career_start(con)}
