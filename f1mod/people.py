"""Drivers, staff and contracts, and editing their ratings and contracts.

A driver's overall rating isn't stored in the save. The game works it out as a weighted average of the nine
skills; the weights below give the exact overall of all 20 drivers in the official F1 Manager 2024 database.
Nothing is known about a weighting for staff, so they get a plain average, and the page calls it that.
"""
from __future__ import annotations

import re
import sqlite3
from math import floor

from .queries import f1_teams, game_date, team_colours, team_names
from .results import _person_name

DRIVER = 0
JOBS = {0: "Driver", 1: "Technical chief", 2: "Race engineer", 3: "Head of aerodynamics", 4: "Sporting director"}
# Staff_Enum_PerformanceStatTypes for each job, in the order the game lists them
SKILLS = {
    0: {2: "Cornering", 3: "Braking", 9: "Reactions", 4: "Control", 5: "Smoothness", 6: "Adaptability",
        7: "Overtaking", 8: "Defending", 10: "Accuracy"},
    1: {0: "Chassis", 1: "Front wing", 14: "Rear wing", 15: "Sidepods", 16: "Floor", 17: "Suspension"},
    2: {13: "Friendliness", 25: "Feedback", 43: "Composure"},
    3: {28: "Low-speed downforce", 27: "Medium-speed downforce", 26: "High-speed downforce", 29: "Drag",
        20: "DRS", 19: "Cooling", 30: "Airflow", 31: "Sensitivity"},
    4: {11: "Training", 22: "Aptitude", 23: "Leadership", 24: "Processes"},
}
# For narrow screens. The driver ones are the game's own.
SHORT = {"Cornering": "CNR", "Braking": "BRK", "Reactions": "RCT", "Control": "CTR", "Smoothness": "SMT",
         "Adaptability": "ADP", "Overtaking": "OVT", "Defending": "DEF", "Accuracy": "ACC",
         "Low-speed downforce": "LOW", "Medium-speed downforce": "MED", "High-speed downforce": "HIGH", "Drag": "DRAG",
         "DRS": "DRS", "Cooling": "COOL", "Airflow": "AIR", "Sensitivity": "SENS"}
OVERALL_WEIGHTS = {2: 1.0, 3: 0.75, 4: 0.75, 10: 0.75, 9: 0.5, 5: 0.5, 6: 0.25, 7: 0.25, 8: 0.25}
EXTRAS = {"growth": "Growth", "aggression": "Aggression", "marketability": "Marketability"}
EXTRA_COLUMNS = {"growth": "Improvability", "aggression": "Aggression", "marketability": "Marketability"}
LIMITS = {"skill": (1, 100), "extra": (0, 100)}
CONTRACT_LIMITS = {"salary": (0, 100_000_000), "signing_bonus": (0, 100_000_000), "race_bonus": (0, 10_000_000), "bonus_place": (1, 22)}
LONGEST_CONTRACT = 5  # seasons after this one
GROUPS = {"race": "Race drivers", "reserve": "Reserves and affiliates", "junior": "F2 and F3", "free": "No team"}


def overall(skills: dict[int, float]) -> float:
    """A driver's overall rating before rounding."""
    return sum(skills[s] * w for s, w in OVERALL_WEIGHTS.items()) / sum(OVERALL_WEIGHTS.values())


def _shown(rating: float) -> int:
    return floor(rating + 0.5)  # halves go up; Python's own round() would send 88.5 to 88


def _age(born, today) -> int:
    return today.year - born.year - ((today.month, today.day) < (born.month, born.day))


def everyone(con: sqlite3.Connection) -> list[dict]:
    """Every driver and staff member who hasn't retired, with their skills and current contract."""
    day, season = con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()
    today = game_date(day)
    names, colours, f1 = team_names(con), team_colours(con), set(f1_teams(con))
    skills: dict[int, dict[int, float]] = {}
    for staff, stat, value in con.execute("SELECT StaffID, StatID, Val FROM Staff_PerformanceStats"):
        skills.setdefault(staff, {})[stat] = value
    current: dict[int, list[dict]] = {}
    future: dict[int, dict] = {}
    for staff, kind, team, pos, start, end, salary, signing, bonus, target, clause in con.execute(
            "SELECT StaffID, ContractType, TeamID, PosInTeam, StartDay, EndSeason, Salary, StartingBonus, RaceBonus, "
            "RaceBonusTargetPos, BreakoutClause FROM Staff_Contracts WHERE ContractType IN (0, 3)"):
        row = {"team_id": team, "team": names.get(team, "?"), "colour": colours.get(team, "#888888"), "pos": pos,
               "start": game_date(start), "end": end,
               "seasons": max(0, end - season + 1),  # this season counts too, as it does in the game
               "salary": salary, "signing_bonus": signing,
               "race_bonus": bonus, "bonus_place": target, "clause": clause}
        if kind == 3:
            future[staff] = row
        else:
            current.setdefault(staff, []).append(row)
    extra = {s: {"growth": g, "aggression": a, "marketability": m} for s, g, a, m in con.execute(
        "SELECT StaffID, Improvability, Aggression, Marketability FROM Staff_DriverData")}

    people = []
    for staff, job, first, last, born, country in con.execute(
            "SELECT g.StaffID, g.StaffType, b.FirstName, b.LastName, b.DOB, c.EnumName FROM Staff_GameData g "
            "JOIN Staff_BasicData b ON b.StaffID = g.StaffID LEFT JOIN Countries c ON c.CountryID = b.CountryID "
            "WHERE g.Retired = 0"):
        mine = {s: skills.get(staff, {}).get(s) for s in SKILLS.get(job, {})}
        if not mine or None in mine.values():
            continue  # not someone the game rates
        # A junior can have an F1 affiliate deal and an F2 or F3 seat at the same time: the F1 one comes first
        deals = sorted(current.get(staff, []), key=lambda k: k["team_id"] not in f1)
        deal = deals[0] if deals else None
        at_f1 = bool(deal) and deal["team_id"] in f1
        rating = overall(mine) if job == DRIVER else sum(mine.values()) / len(mine)
        people.append({
            "id": staff, "name": f"{_person_name(first)} {_person_name(last)}", "job": job, "job_name": JOBS[job],
            "age": _age(game_date(born), today), "country": re.sub(r"(?<=[a-z])(?=[A-Z])", " ", country or "?"),
            "skills": mine, "exact": rating, "rating": _shown(rating), "contract": deal, "at_f1": at_f1,
            "also": deals[1]["team"] if at_f1 and len(deals) > 1 else None, "next": future.get(staff),
            "group": "free" if not deal else "junior" if not at_f1 else
                     "race" if job != DRIVER or deal["pos"] <= 2 else "reserve", **extra.get(staff, {})})
    people.sort(key=lambda p: (-p["exact"], p["name"]))
    return people


def person(con: sqlite3.Connection, staff_id: int) -> dict | None:
    return next((p for p in everyone(con) if p["id"] == staff_id), None)


def set_ratings(con: sqlite3.Connection, staff_id: int, skills: dict[int, int] | None = None,
                extras: dict[str, int] | None = None) -> list[str]:
    """Change someone's skills and, for a driver, growth, aggression and marketability.

    Everything is checked before anything is written. Values they already have are left alone.
    """
    before = person(con, staff_id)
    if before is None:
        raise ValueError("this person isn't in the save, or has retired")
    names = SKILLS[before["job"]]
    skill_changes, extra_changes = {}, {}
    for stat, value in (skills or {}).items():
        if stat not in names:
            raise ValueError(f"a {before['job_name'].lower()} has no skill {stat}")
        _check_rating(names[stat], value, "skill")
        if value != before["skills"][stat]:
            skill_changes[stat] = value
    for key, value in (extras or {}).items():
        if key not in EXTRAS or key not in before:
            raise ValueError(f"{before['name']} has no {key}")
        _check_rating(EXTRAS[key], value, "extra")
        if value != before[key]:
            extra_changes[key] = value

    scouted = 0
    for stat, value in skill_changes.items():
        con.execute("UPDATE Staff_PerformanceStats SET Val = ? WHERE StaffID = ? AND StatID = ?", (value, staff_id, stat))
        # Scout reports keep their own copy of the ratings, so the old number could still be shown
        scouted += con.execute("UPDATE Scouting_Staff_PerformanceStats SET Val = ? WHERE StaffID = ? AND StatID = ?",
                               (value, staff_id, stat)).rowcount
    for key, value in extra_changes.items():
        con.execute(f"UPDATE Staff_DriverData SET {EXTRA_COLUMNS[key]} = ? WHERE StaffID = ?", (value, staff_id))
        if key == "marketability":  # it moves towards a target, so without this it would drift back
            con.execute("UPDATE Staff_DriverData SET TargetMarketability = ?, MarketabilityProgress = 0 "
                        "WHERE StaffID = ?", (value, staff_id))

    lines = [f"{names[s]}: {before['skills'][s]} → {v}" for s, v in skill_changes.items()]
    after = person(con, staff_id)
    if after["rating"] != before["rating"]:
        lines.append(f"{'Overall' if before['job'] == DRIVER else 'Average'}: {before['rating']} → {after['rating']}")
    lines += [f"{EXTRAS[k]}: {before[k]} → {v}" for k, v in extra_changes.items()]
    if scouted:
        lines.append("The scout report on them was updated to match")
    return lines


def contract_person(con: sqlite3.Connection, staff_id: int) -> dict | None:
    """Someone with a current F1 contract."""
    found = person(con, staff_id)
    return {**found, "role": _role(found)} if found and found["at_f1"] else None


def contract_years(con: sqlite3.Connection) -> range:
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    return range(season, season + LONGEST_CONTRACT + 1)


def promised(con: sqlite3.Connection, job: int) -> dict[tuple[int, int], str]:
    """(team, position) of every seat someone has already signed for next season, and who."""
    return {(team, pos): f"{_person_name(first)} {_person_name(last)}" for team, pos, first, last in con.execute(
        "SELECT k.TeamID, k.PosInTeam, b.FirstName, b.LastName FROM Staff_Contracts k "
        "JOIN Staff_GameData g ON g.StaffID = k.StaffID JOIN Staff_BasicData b ON b.StaffID = k.StaffID "
        "WHERE k.ContractType = 3 AND g.StaffType = ?", (job,))}


def check_term(label: str, term: str, value: int) -> None:
    low, high = CONTRACT_LIMITS[term]
    if value != int(value):
        raise ValueError(f"{label} must be a whole number")
    if not low <= value <= high:
        show = (lambda v: f"P{v}") if term == "bonus_place" else (lambda v: f"${v:,}")
        raise ValueError(f"{label} must be between {show(low)} and {show(high)} (got {show(value)})")


def set_contract(con: sqlite3.Connection, staff_id: int, **terms: int) -> list[str]:
    """Change someone's current F1 contract: end, salary, and for race drivers race_bonus and bonus_place.

    Everything is checked before anything is written. Terms that already have that value are left alone.
    """
    who = contract_person(con, staff_id)
    if who is None:
        raise ValueError("this person doesn't have an F1 contract")
    deal = who["contract"]
    labels = {"end": "Ends after season", "salary": "Salary a year"}
    if who["job"] == DRIVER and who["group"] == "race":  # nobody else is ever paid one
        labels |= {"race_bonus": "Race bonus", "bonus_place": "Race bonus place"}
    changes = {}
    for term, value in terms.items():
        if term not in labels:
            raise ValueError(f"{who['name']}'s contract has no {term.replace('_', ' ')} to change")
        if value != int(value):
            raise ValueError(f"{labels[term]} must be a whole number")
        if value == deal[term]:
            continue
        if term == "end":
            years = contract_years(con)
            if who["next"]:
                raise ValueError(f"{who['name']} has already signed for {who['next']['team']}, "
                                 "so the end year can't be changed")
            taker = promised(con, who["job"]).get((deal["team_id"], deal["pos"]))
            if taker and value > years[0]:
                raise ValueError(f"{taker} has already signed for this seat from next season")
            if value not in years:
                raise ValueError(f"The contract must end between {years[0]} and {years[-1]} (got {value})")
        else:
            check_term(labels[term], term, value)
        changes[term] = value

    columns = {"end": "EndSeason", "salary": "Salary", "race_bonus": "RaceBonus", "bonus_place": "RaceBonusTargetPos"}
    # Scout reports keep their own copy of these
    reports = {"salary": ("Scouting_Staff_CommonData", "AnnualSalary"), "race_bonus": ("Scouting_Staff_Bonuses", "RaceBonus"),
               "bonus_place": ("Scouting_Staff_Bonuses", "RaceBonusTargetPos")}
    scouted, lines = 0, []
    for term, value in changes.items():
        con.execute(f"UPDATE Staff_Contracts SET {columns[term]} = ? WHERE StaffID = ? AND ContractType = 0 AND TeamID = ?",
                    (value, staff_id, deal["team_id"]))
        if term in reports:
            table, column = reports[term]
            scouted += con.execute(f"UPDATE {table} SET {column} = ? WHERE StaffID = ?", (value, staff_id)).rowcount
        show = {"end": str, "bonus_place": lambda v: f"P{v}"}.get(term, lambda v: f"${v:,}")
        lines.append(f"{labels[term]}: {show(deal[term])} → {show(value)}")
    if scouted:
        lines.append("The scout report on them was updated to match")
    return lines


def _check_rating(label: str, value: int, kind: str) -> None:
    low, high = LIMITS[kind]
    if isinstance(value, bool) or value != int(value):
        raise ValueError(f"{label} must be a whole number")
    if not low <= value <= high:
        raise ValueError(f"{label} must be between {low} and {high} (got {value:,})")


def _role(person: dict) -> str:
    pos = person["contract"]["pos"]
    if person["job"] == DRIVER:
        return f"Driver {pos}" if pos <= 2 else "Reserve or affiliate"
    return f"Race engineer {pos}" if person["job"] == 2 else person["job_name"]


def overview(con: sqlite3.Connection, view: str | None = None, group: str | None = None, job: int | None = None,
             team: int | None = None, a: int | None = None, b: int | None = None) -> dict:
    """Everything one view of the page needs: drivers, staff or contracts."""
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    player = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    names = team_names(con)
    people = everyone(con)
    drivers = [p for p in people if p["job"] == DRIVER]
    racing = [p for p in drivers if p["group"] == "race"]
    view = view if view in ("drivers", "staff", "contracts") else "drivers"
    group = group if group in GROUPS else "race"
    job = job if job in JOBS and job != DRIVER else 1
    teams = {t: names[t].strip() for t in f1_teams(con)}
    team = team if team in teams else None

    # Compare: your first driver against the best of the others, unless two are picked
    by_id = {p["id"]: p for p in drivers}
    mine = sorted((p for p in racing if p["contract"]["team_id"] == player), key=lambda p: p["contract"]["pos"])
    first = by_id.get(a) or (mine or racing or drivers or [None])[0]
    second = by_id.get(b) if b != (first or {}).get("id") else None
    second = second or next((p for p in racing + drivers if p is not first), None)

    contracts = sorted((p for p in people if p["at_f1"]), key=lambda p: (p["contract"]["end"], -p["contract"]["salary"]))
    contracts = [{**p, "role": _role(p)} for p in contracts]
    return {"view": view, "season": season, "player_team": player, "group": group, "groups": GROUPS, "job": job,
            "jobs": {k: v for k, v in JOBS.items() if k != DRIVER}, "teams": teams, "team": team,
            "short": SHORT, "skills": SKILLS[DRIVER] if view != "staff" else SKILLS[job],
            "drivers": [p for p in drivers if p["group"] == group],
            "staff": [p for p in people if p["job"] == job and p["at_f1"]],
            "free_staff": [p for p in people if p["job"] == job and not p["at_f1"]],
            "choices": sorted(drivers, key=lambda p: p["name"]), "a": first, "b": second,
            "ending": [p for p in contracts if p["contract"]["end"] <= season and p["group"] == "race"],
            "contracts": [p for p in contracts if team in (None, p["contract"]["team_id"])],
            "payroll": sum(p["contract"]["salary"] for p in contracts if team in (None, p["contract"]["team_id"]))}