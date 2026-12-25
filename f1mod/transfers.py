"""Swapping two drivers' seats, and signing a driver for next season.

A driver is tied to a team in several places that all have to agree: the contract, the car they drive, their
race engineer and their career history. `plan_swap` checks the rules and describes the swap; `swap_drivers`
carries it out.

Next season's signings are left to the game: it keeps them as a second, "Future" contract, and moves the driver
itself when the season changes. (Checked: Hamilton's 2025 Ferrari deal starts every career as one, and careers that
reached 2025 have him there on exactly those terms.)
"""
from __future__ import annotations

import sqlite3
from datetime import date

from .people import DRIVER, LONGEST_CONTRACT, check_term, everyone, promised
from .queries import f1_teams

RACE_SEATS = (1, 2)
FUTURE = 3  # Staff_Enum_ContractType
CURRENT_OFFER, PREVIOUS_OFFER = 0, 1  # Staff_Enum_ContractOfferType
PENDING, CANCELLED = 0, 3  # Staff_Enum_ContractState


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


def _no_race_weekend(con: sqlite3.Connection) -> None:
    if con.execute("SELECT COUNT(*) FROM Save_Weekend").fetchone()[0] or con.execute(
            "SELECT COUNT(*) FROM Races WHERE State = 1").fetchone()[0]:
        raise ValueError("A race weekend is in progress. Finish it in the game, save, then try again")


def _season(con: sqlite3.Connection) -> int:
    return con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]


def plan_swap(con: sqlite3.Connection, first: int, second: int) -> dict:
    """Both drivers and where each would go. Raises ValueError if the swap isn't allowed."""
    if first == second:
        raise ValueError("Pick two different drivers")
    _no_race_weekend(con)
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

    season, taken_seats = _season(con), promised(con, DRIVER)
    for p, other in zip(people, reversed(people)):
        taker = taken_seats.get((other["contract"]["team_id"], other["contract"]["pos"]))
        if taker and p["contract"]["end"] > season:
            raise ValueError(f"{taker} has already signed for {seat(other['contract'])} from next season, and "
                             f"{p['name']}'s contract runs past this one")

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


def _free_after(con: sqlite3.Connection, season: int) -> set[int]:
    """People whose every current contract is over by the end of the season, including anyone with no contract."""
    busy = {r[0] for r in con.execute("SELECT StaffID FROM Staff_Contracts WHERE ContractType = 0 AND EndSeason > ?", (season,))}
    return {r[0] for r in con.execute("SELECT StaffID FROM Staff_DriverData")} - busy


def open_seats(con: sqlite3.Connection, people: list[dict]) -> list[dict]:
    """Race seats nobody holds next season."""
    from .queries import team_names
    season, taken, names = _season(con), promised(con, DRIVER), team_names(con)
    holders = {(p["contract"]["team_id"], p["contract"]["pos"]): p for p in people if p["job"] == DRIVER and p["at_f1"]}
    seats = []
    for team in f1_teams(con):
        for pos in RACE_SEATS:
            holder = holders.get((team, pos))
            if (team, pos) not in taken and (holder is None or holder["contract"]["end"] <= season):
                seats.append({"team_id": team, "team": names[team].strip(), "pos": pos, "holder": holder and holder["name"],
                              "holder_id": holder and holder["id"]})
    return sorted(seats, key=lambda s: (s["team"], s["pos"]))


def signings(con: sqlite3.Connection) -> dict:
    """What the page needs: open seats, drivers who can sign, and who already has."""
    people = everyone(con)
    season = _season(con)
    free = _free_after(con, season)
    licensed = {r[0] for r in con.execute("SELECT StaffID FROM Staff_DriverData WHERE HasSuperLicense = 1")}
    return {"season": season, "seats": open_seats(con, people),
            "drivers": [p for p in people if p["job"] == DRIVER and p["id"] in free & licensed and not p["next"]],
            "signed": [p for p in people if p["job"] == DRIVER and p["next"]]}


_OFFERS = "FROM Staff_ContractOffers WHERE OfferType = 0 AND ContractState = 0 AND (StaffID = ? OR (TeamID = ? AND PosInTeam = ? AND StaffID IN (SELECT StaffID FROM Staff_DriverData)))"


def plan_signing(con: sqlite3.Connection, driver: int, team: int, pos: int) -> dict:
    """What signing this driver would do, with suggested terms. Raises ValueError if it isn't allowed."""
    _no_race_weekend(con)
    season, people = _season(con), everyone(con)
    who = next((p for p in people if p["id"] == driver and p["job"] == DRIVER), None)
    if who is None:
        raise ValueError("Pick a driver")
    if who["next"]:
        raise ValueError(f"{who['name']} has already signed for {who['next']['team']} next season")
    if not con.execute("SELECT HasSuperLicense FROM Staff_DriverData WHERE StaffID = ?", (driver,)).fetchone()[0]:
        raise ValueError(f"{who['name']} has no super licence")
    if driver not in _free_after(con, season):
        raise ValueError(f"{who['name']}'s contract runs past {season}. Change its end year first")
    place = next((s for s in open_seats(con, people) if (s["team_id"], s["pos"]) == (team, pos)), None)
    if place is None:
        raise ValueError(f"That seat isn't free for {season + 1}")
    if place["holder_id"] == driver:
        raise ValueError(f"{who['name']} already has this seat. Change the end year of their contract instead")
    retires = con.execute("SELECT RetirementAge FROM Staff_GameData WHERE StaffID = ?", (driver,)).fetchone()[0]
    deal = who["contract"] or {"salary": 1_000_000, "race_bonus": 0, "bonus_place": 10}
    return {"driver": who, "seat": f"{place['team']} driver {pos}", "holder": place["holder"],
            "years": list(range(season + 1, season + 1 + LONGEST_CONTRACT)), "retiring": who["age"] + 1 >= retires,
            "offers": con.execute(f"SELECT COUNT(*) {_OFFERS}", (driver, team, pos)).fetchone()[0],
            "terms": {"end": season + 2, "salary": deal["salary"], "signing_bonus": deal["salary"] // 10,  # what the game usually pays
                      "race_bonus": deal["race_bonus"], "bonus_place": deal["bonus_place"]}}


def _cancel_offers(con: sqlite3.Connection, driver: int, team: int, pos: int) -> int:
    """Close open offers the way the game does: they become a previous offer, marked cancelled."""
    offers = con.execute(f"SELECT StaffID, TeamID {_OFFERS}", (driver, team, pos)).fetchall()
    for staff, bidder in offers:
        con.execute("DELETE FROM Staff_ContractOffers WHERE OfferType = ? AND StaffID = ? AND TeamID = ?",
                    (PREVIOUS_OFFER, staff, bidder))  # the game only keeps the latest one
        con.execute("UPDATE Staff_ContractOffers SET OfferType = ?, ContractState = ? WHERE OfferType = ? AND StaffID = ? "
                    "AND TeamID = ?", (PREVIOUS_OFFER, CANCELLED, CURRENT_OFFER, staff, bidder))
    return len(offers)


def sign_driver(con: sqlite3.Connection, driver: int, team: int, pos: int, *, end: int, salary: int, signing_bonus: int,
                race_bonus: int, bonus_place: int) -> list[dict]:
    """Give a driver a contract with another team that starts next season."""
    plan = plan_signing(con, driver, team, pos)
    if end not in plan["years"]:
        raise ValueError(f"The contract must end between {plan['years'][0]} and {plan['years'][-1]} (got {end})")
    for label, term, value in [("Salary a year", "salary", salary), ("Signing bonus", "signing_bonus", signing_bonus),
                               ("Race bonus", "race_bonus", race_bonus), ("Race bonus place", "bonus_place", bonus_place)]:
        check_term(label, term, value)
    start = plan["years"][0]
    con.execute("INSERT INTO Staff_Contracts (StaffID, ContractType, TeamID, PosInTeam, StartDay, EndSeason, Salary, "
                "StartingBonus, RaceBonus, RaceBonusTargetPos, BreakoutClause, AffiliateDualRoleClause) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0.5, 0)",
                (driver, FUTURE, team, pos, (date(start, 1, 1) - date(1899, 12, 30)).days, end, salary, signing_bonus,
                 race_bonus, bonus_place))
    cancelled = _cancel_offers(con, driver, team, pos)
    changes = [f"Joins {plan['seat']} in {start}, until the end of {end}", f"Salary a year: ${salary:,}"]
    if plan["holder"]:
        changes.append(f"{plan['holder']} leaves the seat after {start - 1}")
    if cancelled:
        changes.append(f"{cancelled} open offer{'s' if cancelled != 1 else ''} cancelled")
    return [{"heading": plan["driver"]["name"], "changes": changes}]


def cancel_signing(con: sqlite3.Connection, driver: int) -> list[dict]:
    who = next((p for p in everyone(con) if p["id"] == driver and p["job"] == DRIVER), None)
    if who is None or not who["next"]:
        raise ValueError("This driver hasn't signed for next season")
    con.execute("DELETE FROM Staff_Contracts WHERE StaffID = ? AND ContractType = ?", (driver, FUTURE))
    return [{"heading": who["name"], "changes": [f"No longer joining {who['next']['team']} in {who['next']['start'].year}"]}]
