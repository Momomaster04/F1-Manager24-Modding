"""Read-only views of a career database, shaped for the control panel."""
from __future__ import annotations

import re
import sqlite3
from datetime import date, timedelta

from .edits import shown_value

# Parts_Enum_Stats values shown for powertrain parts
POWER, FUEL_EFFICIENCY, OPERATIONAL_RANGE, DURABILITY = 10, 6, 14, 15
ENGINE, ERS, GEARBOX = 0, 1, 2

RULE_LABELS = {
    "ExpertiseReduction": "Expertise reduction",
    "PrizeShare": "Prize money split",
    "SpendingCap": "Cost cap",
    "EngineLimit": "Engines per season",
    "ErsLimit": "ERS units per season",
    "GearboxLimit": "Gearboxes per season",
    "PartDevResourceLimit": "Wind tunnel / CFD allowance table",
    "PointScheme": "Points system",
    "DoubleLastRacePoints": "Double points at the final race",
    "FastestLapBonusPoint": "Fastest lap bonus point",
    "PolePositionBonusPoint": "Pole position bonus point",
}

GROUP_LABELS = {
    "ChageToATRLimit": "Change the wind tunnel / CFD allowance",
    "LowBudget": "Lower cost cap",
    "HighBudget": "Higher cost cap",
    "LowEngineLimits": "Fewer engine parts per season",
    "HighEngineLimits": "More engine parts per season",
    "DefulatPrizeShare": "Default prize money split",
    "AltPrizeShare": "Alternative prize money split",
    "ClosePointRange": "Points: close range",
    "WidePointRange": "Points: wide range",
    "ModernPointRange": "Points: modern system",
    "WideAltPointRange": "Points: wide alternative",
    "PolePoint": "Add a pole position point",
    "NoPolePoint": "No pole position point",
    "FastestLapPoint": "Add a fastest lap point",
    "NoFastestLapPoint": "No fastest lap point",
    "DoubleLaspPoints": "Double points at the final race",
    "NoDoubleLaspPoints": "No double points at the final race",
}

PART_WORDS = {"Suspen": "Suspension", "SidePods": "Sidepods", "FrontWing": "Front wing",
              "RearWing": "Rear wing", "AirflowPackage": "Airflow package",
              "SweepingChange": "Sweeping change", "SpeedReduction": "Speed reduction",
              "ChassisRedesign": "Chassis redesign", "WingPackage": "Wing package"}


def game_date(day: int) -> date:
    """The game stores days as spreadsheet serial numbers."""
    return date(1899, 12, 30) + timedelta(days=day)


def _loc_name(loc_key: str) -> str:
    """Turn '[STRING_LITERAL:Value=|Lamborghini Racing|]' into 'Lamborghini Racing'."""
    m = re.match(r"^\[STRING_LITERAL:Value=\|(.*)\|\]$", loc_key or "")
    return m.group(1) if m else ""


def group_label(loc_key: str) -> str:
    """A readable name for a regulation change group."""
    key = loc_key.strip("[]")
    for prefix in ("Regulations_Technical_ChangeGroup_", "Regulations_Sporting_ChangeGroup_",
                   "Regulations_Financial_ChangeGroup_", "Regulations_"):
        if key.startswith(prefix):
            key = key[len(prefix):]
            break
    if key in GROUP_LABELS:
        return GROUP_LABELS[key]
    m = re.match(r"^(\w+?)_(Major|Minor)_(\d+)$", key)
    if m:
        part = PART_WORDS.get(m.group(1), m.group(1))
        return f"{part} ({m.group(2).lower()}, option {int(m.group(3))})"
    return key.replace("_", " ")


def team_names(con: sqlite3.Connection) -> dict[int, str]:
    names = {}
    for team_id, name, loc_key in con.execute("SELECT TeamID, TeamName, TeamNameLocKey FROM Teams"):
        names[team_id] = _loc_name(loc_key) or name
    return names


def team_colours(con: sqlite3.Connection) -> dict[int, str]:
    """First colour of each team as #RRGGBB (stored as ARGB integers)."""
    colours = {}
    for team_id, argb in con.execute("SELECT TeamID, Colour FROM Teams_Colours ORDER BY ColourID"):
        colours.setdefault(team_id, f"#{argb & 0xFFFFFF:06X}")
    return colours


def f1_teams(con: sqlite3.Connection) -> list[int]:
    return [r[0] for r in con.execute("SELECT TeamID FROM Teams WHERE Formula = 1 ORDER BY TeamID")]


def career_start(con: sqlite3.Connection) -> int:
    """The first season of the player's career."""
    return game_date(con.execute("SELECT FirstGameDay FROM Player").fetchone()[0]).year


def career_id(con: sqlite3.Connection) -> str:
    """The same for every save of one career and different for any other: the game gives each a random seed."""
    return "{}-{}".format(*con.execute("SELECT UniqueSeed, FirstGameDay FROM Player").fetchone())


def player_team(con: sqlite3.Connection, season: int) -> int | None:
    """The team the player was running at the end of a season, or None before their career."""
    if season < career_start(con):
        return None
    for team, start, end in con.execute("SELECT TeamID, StartDay, EndDay FROM Player_History ORDER BY StartDay DESC"):
        if game_date(start).year <= season and (end is None or game_date(end).year > season):
            return team
    return None


def summary(con: sqlite3.Connection) -> dict:
    day, season = con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()
    team_id = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    return {"season": season, "date": game_date(day), "team_id": team_id, "career": career_id(con),
            "team": team_names(con)[team_id]}


def _stat_values(con: sqlite3.Connection, design_id: int) -> dict[int, float]:
    return dict(con.execute("SELECT PartStat, UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ?",
                            (design_id,)))


def _durability(con: sqlite3.Connection, design_id: int) -> float | None:
    """An ERS's or gearbox's durability as the game shows it, which goes by the score (see edits.STAT_SCALE)."""
    row = con.execute("SELECT Value FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?", (design_id, DURABILITY)).fetchone()
    return shown_value(DURABILITY, row[0]) if row else None


def _signature(stats: dict[int, float]) -> tuple:
    """The stats that identify an engine (deprecated stats 11 and 12 are ignored)."""
    return tuple(stats.get(s) for s in (POWER, FUEL_EFFICIENCY, OPERATIONAL_RANGE))


def editor_engines(con: sqlite3.Connection) -> dict[tuple, str]:
    """Engines added with the f1dbeditor.com tool, by stat signature.

    The game only knows its 4 built-in manufacturers. The editor keeps extra
    engines in its own Custom_* tables and copies their stats onto a team's car.
    """
    if not con.execute("SELECT 1 FROM sqlite_master WHERE name = 'Custom_Engines_Stats'").fetchone():
        return {}
    names = dict(con.execute("SELECT engineId, name FROM Custom_Engines_List"))
    stats: dict[int, dict[int, float]] = {}
    for engine_id, stat, unit_value in con.execute(
            "SELECT engineId, partStat, unitValue FROM Custom_Engines_Stats WHERE designId = engineId"):
        stats.setdefault(engine_id, {})[stat] = unit_value
    return {_signature(s): names.get(e, f"Editor engine {e}") for e, s in stats.items()}


def engines(con: sqlite3.Connection) -> dict:
    """The engine manufacturers, who they supply, and teams whose car doesn't match the record."""
    names = team_names(con)
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    official = dict(con.execute("SELECT TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ?",
                                (season,)))
    makers, signature_to_maker = [], {}
    for (value, name, works, eng, ers, gbx, cost, upfront, monthly, months) in con.execute(
            "SELECT Value, Name, TeamID, EngineDesignID, ErsDesignID, GearboxDesignID, Cost, "
            "StartOfSeasonUpfrontCost, StartOfSeasonMonthlyCost, StartOfSeasonMonthlyCostNumMonths "
            "FROM Parts_Enum_EngineManufacturers ORDER BY Value"):
        engine_stats = _stat_values(con, eng)
        signature_to_maker[_signature(engine_stats)] = value
        makers.append({
            "id": value, "name": name, "works_team": names.get(works, "?"),
            "power": engine_stats.get(POWER), "fuel_efficiency": engine_stats.get(FUEL_EFFICIENCY),
            "operational_range": engine_stats.get(OPERATIONAL_RANGE),
            "ers_durability": _durability(con, ers),
            "gearbox_durability": _durability(con, gbx),
            "price": cost, "upfront": upfront, "monthly": monthly, "months": months,
            "customers": [],
        })
    by_id = {m["id"]: m for m in makers}
    from_editor = editor_engines(con)
    # Customers get each development upgrade one run late, so until then their engine matches
    # their supplier's engine as it was before the last run.
    before_last_run = {}
    if con.execute("SELECT 1 FROM sqlite_master WHERE name = 'F1Mod_DevelopmentLog'").fetchone():
        last = con.execute("SELECT MAX(RunID) FROM F1Mod_DevelopmentLog").fetchone()[0]
        for m in makers:
            stats = {POWER: m["power"], FUEL_EFFICIENCY: m["fuel_efficiency"], OPERATIONAL_RANGE: m["operational_range"]}
            for stat, before in con.execute("SELECT PartStat, Before FROM F1Mod_DevelopmentLog WHERE RunID = ? "
                                            "AND ManufacturerID = ? AND PartType = ?", (last, m["id"], ENGINE)):
                stats[stat] = before
            before_last_run[_signature(stats)] = m["id"]

    colours = team_colours(con)
    works = {m["works_team"]: m["id"] for m in makers}
    by_name = {name: t for t, name in names.items()}
    for m in makers:
        m["colour"] = colours.get(by_name.get(m["works_team"]), "#888888")
    mismatches, teams = [], []
    for team_id in f1_teams(con):
        row = con.execute("SELECT DesignID FROM Parts_Designs WHERE TeamID = ? AND PartType = ? "
                          "ORDER BY DesignID DESC LIMIT 1", (team_id, ENGINE)).fetchone()
        car_stats = _stat_values(con, row[0]) if row else {}
        on_car = signature_to_maker.get(_signature(car_stats)) if row else None
        record = official.get(team_id)
        waiting = on_car is None and row is not None and before_last_run.get(_signature(car_stats)) == record
        if waiting:
            on_car = record
        if record in by_id and names[team_id] != by_id[record]["works_team"]:
            by_id[record]["customers"].append(names[team_id])
        if waiting:
            car_engine, source = by_id[on_car]["name"], "waiting"
        elif on_car in by_id:
            car_engine, source = by_id[on_car]["name"], "game"
        elif _signature(car_stats) in from_editor:
            car_engine, source = from_editor[_signature(car_stats)], "editor"
        else:
            car_engine, source = "Unrecognised", "unknown"
        official_name = by_id[record]["name"] if record in by_id else "none"
        teams.append({"team_id": team_id, "team": names[team_id], "colour": colours.get(team_id, "#888888"),
                      "official_id": record, "official": official_name,
                      "on_car_id": on_car if on_car in by_id else None, "on_car": car_engine, "source": source,
                      "power": car_stats.get(POWER), "works": works.get(names[team_id]) is not None})
        if on_car != record:
            mismatches.append({"team": names[team_id], "official": official_name,
                               "on_car": car_engine, "source": source, "power": car_stats.get(POWER)})
    return {"season": season, "manufacturers": makers, "mismatches": mismatches, "teams": teams}


def regulations(con: sqlite3.Connection) -> dict:
    rules_raw = con.execute("SELECT ChangeID, Name, CurrentValue, PreviousValue, MinValue, MaxValue "
                            "FROM Regulations_Enum_Changes ORDER BY ChangeID").fetchall()
    current = {name: cur for _, name, cur, _, _, _ in rules_raw}

    schemes: dict[int, list[int]] = {}
    for scheme, points in con.execute("SELECT PointScheme, Points FROM Regulations_NonTechnical_PointSchemes "
                                      "ORDER BY PointScheme, RacePos"):
        schemes.setdefault(scheme, []).append(points)

    def show(name: str, value):
        if isinstance(value, float) and value.is_integer():
            value = int(value)
        if name == "SpendingCap":
            return money(value)
        if name in ("DoubleLastRacePoints", "FastestLapBonusPoint", "PolePositionBonusPoint", "ExpertiseReduction"):
            return "Yes" if value else "No"
        if name == "PointScheme":
            return "-".join(str(p) for p in schemes.get(value, []) if p) or str(value)
        if name in ("PartDevResourceLimit", "PrizeShare"):
            return f"Table {value}"
        return str(value)

    def options(name: str, lo: int, hi: int) -> list[tuple[int, str]] | None:
        """Choices for rules picked from a list; None for rules typed as a number."""
        if name == "SpendingCap" or hi - lo > 20:
            return None
        return [(v, show(name, v)) for v in range(int(lo), int(hi) + 1)]

    rules = [{"name": RULE_LABELS.get(name, name), "key": name, "current": show(name, cur),
              "previous": show(name, prev), "changed": cur != prev,
              "range": f"Scheme {lo} – {hi}" if name == "PointScheme" else f"{show(name, lo)} – {show(name, hi)}",
              "value": cur, "min": lo, "max": hi, "options": options(name, lo, hi), "money": name == "SpendingCap"}
             for _, name, cur, prev, lo, hi in rules_raw]

    resources: dict[int, list[tuple]] = {}
    for package, pos, wt, cfd in con.execute("SELECT ResourcePackage, StandingPos, WindTunnelBlocks, CfdBlocks "
                                             "FROM Regulations_NonTechnical_PartResources "
                                             "ORDER BY ResourcePackage, StandingPos"):
        resources.setdefault(package, []).append((pos, wt, cfd))

    type_names = dict(con.execute("SELECT Value, Name FROM Regulations_Enum_ChangeType"))
    state_names = dict(con.execute("SELECT Value, Name FROM Regulations_Enum_State"))
    group_names = {g: group_label(k) for g, k in con.execute("SELECT GroupID, LocKey FROM Regulations_ChangeGroups")}
    proposals = []
    for pid, ctype, vote_day, target in con.execute("SELECT ProposalID, ChangeType, VoteDay, TargetSeason "
                                                    "FROM Regulations_Proposals ORDER BY VoteDay DESC"):
        options = [{"name": group_names.get(g, f"Group {g}"), "state": state_names.get(s, str(s))}
                   for g, s in con.execute("SELECT GroupID, State FROM Regulations_Proposals_ChangeGroups "
                                           "WHERE ProposalID = ? ORDER BY GroupID", (pid,))]
        proposals.append({"type": re.sub(r"(?<!^)(?=[A-Z])", " ", type_names.get(ctype, "")).capitalize(),
                          "vote_date": game_date(vote_day), "target": target, "options": options})

    return {"rules": rules, "resources": resources, "active_resource_table": current.get("PartDevResourceLimit"),
            "point_schemes": schemes, "active_point_scheme": current.get("PointScheme"), "proposals": proposals}


def finances(con: sqlite3.Connection) -> dict:
    names, colours = team_names(con), team_colours(con)
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    player = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    balances = sorted(
        ({"team_id": t, "team": names[t], "colour": colours.get(t, "#888888"), "balance": b, "player": t == player}
         for t, b in con.execute("SELECT TeamID, Balance FROM Finance_TeamBalance")
         if t in set(f1_teams(con))),
        key=lambda r: r["balance"], reverse=True)

    pool, base_fee, per_point_first, per_point_other = con.execute(
        "SELECT PrizePool, EntryBaseFee, EntryPerPointFirst, EntryPerPointOther FROM Seasons WHERE SeasonID = ?",
        (season,)).fetchone()
    system = con.execute("SELECT CurrentValue FROM Regulations_Enum_Changes WHERE Name = 'PrizeShare'").fetchone()[0]
    prize_split = [{"position": pos, "share": share, "amount": share * pool}
                   for pos, share in con.execute("SELECT FinishPosition, PrizeShare FROM Regulations_NonTechnical_PrizeShare "
                                                 "WHERE DistributionSystem = ? ORDER BY FinishPosition", (system,))]
    board = con.execute("SELECT SeasonExpectation, Budget FROM Board_Payments ORDER BY SeasonExpectation").fetchall()
    target = con.execute("SELECT TargetPos FROM Board_SeasonObjectives WHERE TeamID = ? AND SeasonID = ?",
                         (player, season)).fetchone()
    return {"season": season, "balances": balances, "prize_pool": pool, "prize_system": system,
            "prize_split": prize_split, "entry_fee": {"base": base_fee, "per_point_first": per_point_first,
                                                      "per_point_other": per_point_other},
            "board_payments": board, "player_target": target[0] if target else None}


def money(value: float) -> str:
    """$293.9M style, keeping the sign."""
    sign = "-" if value < 0 else ""
    value = abs(value)
    if value >= 1_000_000:
        return f"{sign}${value / 1_000_000:,.1f}M"
    return f"{sign}${value:,.0f}"
