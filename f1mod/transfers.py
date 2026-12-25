"""Swapping two drivers' seats.

A driver is tied to a team in several places that all have to agree: the contract, the car they drive, their
race engineer and their career history. `plan_swap` checks the rules and describes the swap; `swap_drivers`
carries it out.
"""
from __future__ import annotations

import sqlite3

from .people import DRIVER, everyone
from .queries import f1_teams

RACE_SEATS = (1, 2)


def _racing(person: dict) -> bool:
    return person["contract"]["pos"] in RACE_SEATS


def blocked(con: sqlite3.Connection) -> dict[int, str]:
    """Drivers who can't be given a race seat, and why."""
    reasons = {s: "no super licence" for (s,) in con.execute("SELECT StaffID FROM Staff_DriverData WHERE HasSuperLicense = 0")}
    f1 = ",".join(str(t) for t in f1_teams(con))
    for (s,) in con.execute(f"SELECT StaffID FROM Staff_Contracts WHERE ContractType = 0 AND TeamID NOT IN ({f1})"):
        reasons.setdefault(s, "races in F2 or F3")
    return reasons


def swappable(con: sqlite3.Connection) -> list[dict]:
    """Every driver at an F1 team, by team and seat, with `blocked` set for those who can't race."""
    why = blocked(con)
    drivers = [{**p, "blocked": None if _racing(p) else why.get(p["id"])} for p in everyone(con)
               if p["job"] == DRIVER and p["at_f1"]]
    return sorted(drivers, key=lambda p: (p["contract"]["team"], p["contract"]["pos"]))


def _engineer(con: sqlite3.Connection, driver: int) -> int | None:
    row = con.execute("SELECT RaceEngineerID FROM Staff_RaceEngineerDriverAssignments "
                      "WHERE DriverID = ? AND IsCurrentAssignment = 1", (driver,)).fetchone()
    return row[0] if row else None


def plan_swap(con: sqlite3.Connection, first: int, second: int) -> dict:
    """Both drivers and where each would go. Raises ValueError if the swap isn't allowed."""
    if first == second:
        raise ValueError("Pick two different drivers")
    if con.execute("SELECT COUNT(*) FROM Save_Weekend").fetchone()[0] or con.execute(
            "SELECT COUNT(*) FROM Races WHERE State = 1").fetchone()[0]:
        raise ValueError("A race weekend is in progress. Finish it in the game, save, then swap")
    staff = {p["id"]: p for p in everyone(con)}
    people = [p for p in (staff.get(first), staff.get(second)) if p and p["job"] == DRIVER and p["at_f1"]]
    if len(people) != 2:
        raise ValueError("Both must be drivers at an F1 team")
    if not any(map(_racing, people)):
        raise ValueError("At least one of them must have a race seat, because swapping two reserves changes nothing")
    why = blocked(con)
    for p in people:
        if p["next"]:
            raise ValueError(f"{p['name']} has already signed for {p['next']['team']} next season, so they can't be swapped")
        if not _racing(p) and p["id"] in why:
            raise ValueError(f"{p['name']} can't take a race seat: {why[p['id']]}")

    names = {p["id"]: p["name"] for p in staff.values()}
    engineers = [_engineer(con, p["id"]) for p in people]
    same_team = people[0]["contract"]["team_id"] == people[1]["contract"]["team_id"]
    if not (same_team and all(map(_racing, people))):  # engineers belong to the seat, unless teammates trade cars
        engineers.reverse()
    taken = {r[0] for r in con.execute("SELECT CurrentHolder FROM Staff_DriverNumbers WHERE CurrentHolder IS NOT NULL")}
    free = [r[0] for r in con.execute("SELECT Number FROM Staff_DriverNumbers WHERE CurrentHolder IS NULL AND Number > 1 ORDER BY Number")]
    moves = []
    for p, other, engineer in zip(people, reversed(people), engineers):
        to = other["contract"]
        number = None
        if to["pos"] in RACE_SEATS and p["id"] not in taken:
            if not free:
                raise ValueError(f"There's no free race number for {p['name']}")
            number = free.pop(0)
        moves.append({"driver": p, "from": p["contract"], "to": to, "engineer_id": engineer,
                      "engineer": names.get(engineer), "new_number": number, "same_team": same_team})
    return {"moves": moves}


def seat(contract: dict) -> str:
    return f"{contract['team']} driver {contract['pos']}" if contract["pos"] in RACE_SEATS else f"{contract['team']} reserve"


def swap_drivers(con: sqlite3.Connection, first: int, second: int) -> list[dict]:
    """Trade two drivers' seats. Pay, end year and bonuses stay with each driver."""
    moves = plan_swap(con, first, second)["moves"]
    today = con.execute("SELECT Day FROM Player_State").fetchone()[0]
    starts = {m["driver"]["id"]: con.execute(
        "SELECT StartDay FROM Staff_Contracts WHERE StaffID = ? AND ContractType = 0 AND TeamID = ?",
        (m["driver"]["id"], m["from"]["team_id"])).fetchone()[0] for m in moves}
    for m in moves:
        driver = m["driver"]["id"]
        con.execute("UPDATE Staff_RaceEngineerDriverAssignments SET IsCurrentAssignment = 0 "
                    "WHERE DriverID = ? AND IsCurrentAssignment = 1", (driver,))
    for m in moves:
        driver, old, to = m["driver"]["id"], m["from"], m["to"]
        start = starts[driver]
        if not m["same_team"]:
            if start < today:  # the game adds a line when someone leaves a team
                con.execute("INSERT INTO Staff_CareerHistory (StaffID, TeamID, StartDay, EndDay, PosInTeam) "
                            "VALUES (?, ?, ?, ?, ?)", (driver, old["team_id"], start, today, old["pos"]))
            start = today
        con.execute("UPDATE Staff_Contracts SET TeamID = ?, PosInTeam = ?, StartDay = ? "
                    "WHERE StaffID = ? AND ContractType = 0 AND TeamID = ?",
                    (to["team_id"], to["pos"], start, driver, old["team_id"]))
        con.execute("UPDATE Staff_DriverData SET AssignedCarNumber = ? WHERE StaffID = ?",
                    (to["pos"] if to["pos"] in RACE_SEATS else None, driver))
        if m["engineer_id"] is not None:
            pair = (m["engineer_id"], driver)
            if not con.execute("UPDATE Staff_RaceEngineerDriverAssignments SET IsCurrentAssignment = 1 "
                               "WHERE RaceEngineerID = ? AND DriverID = ?", pair).rowcount:  # they may have worked together before
                con.execute("INSERT INTO Staff_RaceEngineerDriverAssignments (RaceEngineerID, DriverID, DaysTogether, "
                            "RelationshipLevel, IsCurrentAssignment) VALUES (?, ?, 0, 0, 1)", pair)
        if m["new_number"] is not None:
            con.execute("UPDATE Staff_DriverNumbers SET CurrentHolder = ? WHERE Number = ?", (driver, m["new_number"]))
    return [{"heading": m["driver"]["name"], "changes": describe(m)} for m in moves]


def describe(move: dict) -> list[str]:
    lines = [f"{seat(move['from'])} → {seat(move['to'])}"]
    if move["to"]["pos"] in RACE_SEATS:
        lines.append(f"Race engineer: {move['engineer'] or 'none'}")
    if move["new_number"] is not None:
        lines.append(f"Gets race number {move['new_number']}")
    return lines