"""Teams' facilities: every building's level and condition, and changing them.

The save has one row per team and building (Buildings_HQ), pointing at the building *and* its level: 53 is a level 3
wind tunnel. Running cost comes with the level, is paid on the 1st of each month and counts towards the cost cap.
"""
from __future__ import annotations

import sqlite3

from .queries import f1_teams, team_colours, team_names

# The save also has a "Medical Bay Upgrade" (16), but it does nothing and no team ever builds it, so it's left out.
# type: (name, short name, group, what a higher level does)
BUILDINGS = {
    2: ("Design centre", "Design", "car", "More engineers, and better new parts"),
    3: ("Factory", "Factory", "car", "Builds parts faster, and more at once"),
    5: ("Wind tunnel", "Wind", "car", "More expertise from each block of wind tunnel time"),
    6: ("CFD simulator", "CFD", "car", "More expertise from each block of CFD time"),
    7: ("Suspension simulator", "Susp.", "car", "Better new parts"),
    8: ("Car part test centre", "Test", "car", "Better new parts"),
    4: ("Race simulator", "Sim", "staff", "Drivers improve faster"),
    9: ("Team hub", "Hub", "staff", "Staff improve faster, and morale is better"),
    14: ("Scouting department", "Scouts", "staff", "More scouts"),
    1: ("Weather centre", "Weather", "operations", "Better weather forecasts"),
    10: ("Helipad", "Helipad", "operations", "More from sponsors, and a more attractive team"),
    11: ("Memorabilia room", "Museum", "operations", "Better morale, and a more attractive team"),
    12: ("Tour centre", "Tours", "operations", "Weekly income"),
    13: ("Hospitality area", "Hosp.", "operations", "A more attractive team"),
    15: ("Board room", "Board", "operations", "Board confidence grows faster"),
}
GROUPS = {"car": "Car development", "staff": "People", "operations": "Operations"}
LEVELS = range(6)
OPEN = 2  # Building_Enum_States
WORK = {1: "being built", 3: "being refurbished", 4: "being upgraded"}


def overview(con: sqlite3.Connection) -> dict:
    """Every F1 team with its buildings, strongest facilities first."""
    names, colours = team_names(con), team_colours(con)
    teams = {t: {"id": t, "name": names[t].strip(), "colour": colours.get(t, "#888888"), "buildings": {}} for t in f1_teams(con)}
    for team, kind, level, condition, state, upkeep in con.execute(
            "SELECT h.TeamID, h.BuildingType, b.UpgradeLevel, h.DegradationValue, h.BuildingState, b.UpkeepCost "
            "FROM Buildings_HQ h JOIN Buildings b ON b.BuildingID = h.BuildingID"):
        if team in teams and kind in BUILDINGS:
            teams[team]["buildings"][kind] = {"level": level, "condition": round(condition * 100), "work": WORK.get(state),
                                              "upkeep": upkeep}
    rows = [t for t in teams.values() if t["buildings"]]
    for t in rows:
        built = [b for b in t["buildings"].values() if b["level"]]
        t["levels"] = sum(b["level"] for b in built)
        t["car_levels"] = sum(b["level"] for k, b in t["buildings"].items() if BUILDINGS[k][2] == "car")
        t["condition"] = round(sum(b["condition"] for b in built) / len(built)) if built else 100
        t["upkeep"] = sum(b["upkeep"] for b in t["buildings"].values())
    rows.sort(key=lambda t: (-t["levels"], t["name"]))
    return {"teams": rows, "kinds": BUILDINGS, "groups": GROUPS, "levels": LEVELS,
            "player_team": con.execute("SELECT TeamID FROM Player").fetchone()[0]}


def team(con: sqlite3.Connection, team_id: int) -> dict | None:
    data = overview(con)
    found = next((t for t in data["teams"] if t["id"] == team_id), None)
    upkeep = {(kind, level): cost for kind, level, cost in con.execute("SELECT Type, UpgradeLevel, UpkeepCost FROM Buildings")}
    return {**data, "team": found, "upkeep": upkeep} if found else None


def set_buildings(con: sqlite3.Connection, team_id: int, changes: dict[int, tuple[int, int]]) -> list[str]:
    """Set {building type: (level, condition in %)} for one team. Unchanged buildings are left alone."""
    data = team(con, team_id)
    if data is None:
        raise ValueError("this team has no facilities in the save")
    current = data["team"]["buildings"]
    todo = []
    for kind, (level, condition) in changes.items():
        if kind not in current:
            raise ValueError(f"{data['team']['name']} doesn't have that building")
        name = BUILDINGS[kind][0]
        if level not in LEVELS:
            raise ValueError(f"{name} level must be between 0 and 5 (got {level})")
        if condition != int(condition) or not 1 <= condition <= 100:
            raise ValueError(f"{name} condition must be a whole number between 1 and 100 (got {condition})")
        if level == 0:
            condition = 100  # nothing there to wear out; the game keeps these at 100%
        old = current[kind]
        if (level, condition) != (old["level"], old["condition"]):
            todo.append((kind, name, old, level, condition))

    today = con.execute("SELECT Day FROM Player_State").fetchone()[0]
    lines = []
    for kind, name, old, level, condition in todo:
        row = con.execute("SELECT BuildingID FROM Buildings WHERE Type = ? AND UpgradeLevel = ?", (kind, level)).fetchone()
        if row is None:
            raise ValueError(f"the game has no level {level} {name.lower()}")
        building, parts = row[0], []
        if condition != old["condition"]:
            con.execute("UPDATE Buildings_HQ SET DegradationValue = ? WHERE TeamID = ? AND BuildingType = ?",
                        (condition / 100, team_id, kind))
            parts.append(f"condition {old['condition']}% → {condition}%")
        if level != old["level"]:
            con.execute("UPDATE Buildings_HQ SET BuildingID = ? WHERE TeamID = ? AND BuildingType = ?", (building, team_id, kind))
            # The game records each level once it's finished. Forget any above the new level, or finishing one again would clash
            con.execute("DELETE FROM Buildings_HQ_History WHERE TeamID = ? AND Type = ? AND BuildingID IN "
                        "(SELECT BuildingID FROM Buildings WHERE Type = ? AND UpgradeLevel > ?)", (team_id, kind, kind, level))
            if level:
                con.execute("INSERT OR IGNORE INTO Buildings_HQ_History (BuildingID, Type, TeamID, DayConstructed) "
                            "VALUES (?, ?, ?, ?)", (building, kind, team_id, today))
            parts.insert(0, f"level {old['level']} → {level}")
        if old["work"]:
            con.execute("UPDATE Buildings_HQ SET BuildingState = ?, WorkDone = NULL WHERE TeamID = ? AND BuildingType = ?",
                        (OPEN, team_id, kind))
            parts.append(f"it was {old['work']}, and that work was stopped")
        lines.append(f"{name}: {', '.join(parts)}")
    after = sum(b["upkeep"] for b in team(con, team_id)["team"]["buildings"].values())
    if after != data["team"]["upkeep"]:
        lines.append(f"Running cost a month: ${data['team']['upkeep']:,} → ${after:,}")
    return lines