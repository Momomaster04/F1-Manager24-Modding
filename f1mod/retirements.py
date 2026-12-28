"""Why a driver retired. The game only stores that they did, so this looks at what was left behind.

* Two or more cars out on the same lap: they hit each other.
* A gearbox, engine or ERS unit at exactly zero, with a new one fitted for the next race: the car failed. Worn parts
  are swapped long before zero, so a dead one is rare and stands out.
* Neither: a driver mistake, most likely. In three long careers these retirements follow the drivers' hidden Control
  skill closely (a correlation of about -0.7), which is what you'd expect of spins and crashes.

The game throws parts away every winter, so a season has to be looked at (and kept, see archive.py) while it's on.
"""
from __future__ import annotations

import sqlite3
from collections import Counter

CAUSES = {"car": "Car failure", "contact": "Crash with another car", "mistake": "Driver mistake, most likely", "unknown": "Not known"}
POWER_PARTS = {0: "EnginePartsUsed", 1: "ERSPartsUsed", 2: "GearboxPartsUsed"}
DEAD = 0.005


def _dead_parts(con: sqlite3.Connection) -> dict[tuple[int, int], list[tuple[int, int]]]:
    """{(team, car): [(kind, which one of the season it was)]} of every power part that broke completely."""
    count, dead = Counter(), {}
    for team, car, kind, condition in con.execute(
            "SELECT d.TeamID, i.AssociatedCar, d.PartType, i.Condition FROM Parts_Items i JOIN Parts_Designs d ON d.DesignID = i.DesignID "
            "WHERE d.PartType IN (0, 1, 2) AND i.AssociatedCar IS NOT NULL ORDER BY i.ManufactureNumber, i.ItemID"):
        count[team, car, kind] += 1
        if condition is not None and condition <= DEAD:
            dead.setdefault((team, car), []).append((kind, count[team, car, kind]))
    return dead


def _broke(part: tuple[int, int], used: list[dict[int, int]], race: int) -> bool:
    """Whether this part died in the race at this place in the season."""
    kind, which = part
    now = used[race].get(kind)
    if now != which:
        return False
    return race == len(used) - 1 or used[race + 1].get(kind, 0) > now


def causes(con: sqlite3.Connection, season: int) -> dict[tuple[int, int], str]:
    """{(race, driver): cause} for every retirement of a season."""
    out = [(race, driver, team, laps) for race, driver, team, laps in con.execute(
        "SELECT RaceID, DriverID, TeamID, Laps FROM Races_Results WHERE Season = ? AND DNF = 1", (season,))]
    together = Counter((race, laps) for race, _, _, laps in out)
    found = {(race, driver): "contact" if together[race, laps] > 1 else "unknown" for race, driver, _, laps in out}
    if season != con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]:
        return found
    try:
        dead = _dead_parts(con)
        seats = {driver: (team, car) for driver, team, car in con.execute(
            "SELECT StaffID, TeamID, PosInTeam FROM Staff_Contracts WHERE ContractType = 0")}
        run = [(race, track) for race, track in con.execute("SELECT RaceID, TrackID FROM Races WHERE SeasonID = ? AND State = 2 ORDER BY Day", (season,))]
        history = {(track, team, car): dict(zip(POWER_PARTS, used)) for track, team, car, *used in con.execute(
            f"SELECT TrackID, TeamID, AssociatedCar, {', '.join(POWER_PARTS.values())} FROM Parts_PowertrainRaceHistoryData")}
    except sqlite3.OperationalError:  # a save without these tables
        return found
    order = {race: i for i, (race, _) in enumerate(run)}
    for race, driver, team, _ in out:
        seat = seats.get(driver)
        if found[race, driver] != "unknown" or not seat or seat[0] != team or race not in order:
            continue  # someone who has changed teams since: no telling which car was theirs
        used = [history.get((track, *seat), {}) for _, track in run]
        if used[order[race]]:
            found[race, driver] = "car" if any(_broke(p, used, order[race]) for p in dead.get(seat, [])) else "mistake"
    return found


def keep_causes(race: list[dict], before: list[dict]) -> None:
    """Fill in why drivers retired from an earlier look, for races whose traces the game has cleared away since."""
    known = {r["driver_id"]: r["cause"] for r in before if r.get("cause") not in (None, "unknown")}
    for r in race:
        if r["retired"] and r.get("cause") in (None, "unknown"):
            r["cause"] = known.get(r["driver_id"], "unknown")
