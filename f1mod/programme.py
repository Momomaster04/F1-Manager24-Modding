"""The player's own engine: what it costs, who pays, and how it reaches the car.

A team without its own engine can start one at any time, alone or with a carmaker. It can't race before the next overhaul,
because nobody can bring a new engine in the middle of a set of rules. Until then the team buys an engine like any
customer, pays for the factory race by race and runs projects for the new engine. The later it starts, the less it gets done.

Until its first race the engine is a builder, like Audi before 2026 (see lineup.py). Real programmes cost $100 million a
year and more, which no team in the game could pay, so these prices are lower. Every price can be changed, and is kept in
the save.
"""
from __future__ import annotations

import math
import sqlite3

from . import contracts, development, heritage, lineup, rules, workshop
from .development import DEV_STATS, _has_table, _setting, builders, makers
from .edits import _check, _current_season, _money, match_editor, move_stat, shown_value
from .queries import f1_teams, game_date, team_names

M = 1_000_000
PRICES = {  # key: (label, default, unit)
    "factory": ("Engine factory", 50 * M, "$"),
    "upfront": ("Paid when you start", 10 * M, "$"),
    "partner_share": ("Part of both that a partner pays", 50, "%"),
    "safe": ("Safe engine project", 5 * M, "$"),
    "normal": ("Normal engine project", 10 * M, "$"),
    "aggressive": ("Aggressive engine project", 18 * M, "$"),
    "Porsche": ("Porsche pays towards projects, a year", 10 * M, "$"),
    "BMW": ("BMW pays towards projects, a year", 15 * M, "$"),
    "Bentley": ("Bentley pays towards projects, a year", 18 * M, "$"),
    "Lamborghini": ("Lamborghini pays towards projects, a year", 22 * M, "$"),
    "supply": ("A team pays you for your engine, a year", 20 * M, "$"),
    "short": ("Extra for a one-year supplier deal", 3 * M, "$"),
    "leave": ("Leaving a supplier early, for each year left", 10 * M, "$"),
}
PARTNERS = ("Porsche", "BMW", "Bentley", "Lamborghini")
GIVE_UP = (50, 25)  # % of the factory money that comes back in the first year, and after that
YEAR = 365  # days
LIMITS = {"$": (0, 500 * M), "%": (0, 100)}
ENOUGH_RACES = 12  # with fewer than this left before an overhaul, an engine waits for the one after
UNKNOWN_RACES = 48  # what the factory is spread over while no overhaul has been announced
NAME_LIMIT = 20
TRAITS = {False: {"RnD": 5, "Budget": 6, "Consistency": 5, "Risk": 5}, True: {"RnD": 6, "Budget": 7, "Consistency": 6, "Risk": 5}}
EXPERTISE_ALONE, EXPERTISE_PARTNER = 250, (300, 2)  # with a partner: this, and this much for each point of its heritage
ENGINE_PAYMENT = 0  # Finance_Enum_TransactionType: EnginePurchase, shown under Powertrain in the game's finances


def partners(con: sqlite3.Connection) -> list[str]:
    """Carmakers looking for a team. One that makes its own engine isn't."""
    busy = {n for _, n, _ in makers(con)} | {n for _, n, _, _ in builders(con)}
    return [p for p in PARTNERS if p not in busy]


# ---- prices ----

def price(con: sqlite3.Connection, key: str) -> int:
    saved = _setting(con, f"Price.{key}")
    return PRICES[key][1] if saved is None else int(saved)


def shown_price(key: str, value: int) -> str:
    return f"{value}%" if PRICES[key][2] == "%" else _money(value)


def prices(con: sqlite3.Connection) -> dict[str, int]:
    return {key: price(con, key) for key in PRICES}


def check_prices(new: dict[str, int]) -> dict[str, int]:
    """Every price, with the usual ones where there's no new one. Raises ValueError if any makes no sense."""
    for key, value in new.items():
        label, _, unit = PRICES[key]
        _check(label, value, *LIMITS[unit])
    full = {key: int(new.get(key, default)) for key, (_, default, _) in PRICES.items()}
    if full["upfront"] > full["factory"]:
        raise ValueError("what's paid when you start can't be more than the whole factory")
    return full


def set_prices(con: sqlite3.Connection, new: dict[str, int]) -> list[str]:
    """Change prices. They count from now on: what's been paid stays paid."""
    full, changes = check_prices({**prices(con), **new}), []
    for key, value in full.items():
        label, default, _ = PRICES[key]
        old = price(con, key)
        if value != old:
            development.ensure_tables(con)
            if value == default:
                con.execute("DELETE FROM F1Mod_Settings WHERE Key = ?", (f"Price.{key}",))
            else:
                con.execute("INSERT OR REPLACE INTO F1Mod_Settings VALUES (?, ?)", (f"Price.{key}", str(int(value))))
            changes.append(f"{label}: {shown_price(key, old)} → {shown_price(key, value)}")
    return changes


def pay(con: sqlite3.Connection, amount: int, what: str = "Engine projects", received: str = "returned to") -> list[str]:
    """Take money from the player's team (or give it back), as one engine payment in the game's finances."""
    if not amount:
        return []
    team, today = con.execute("SELECT TeamID FROM Player").fetchone()[0], con.execute("SELECT Day FROM Player_State").fetchone()[0]
    con.execute("UPDATE Finance_TeamBalance SET Balance = Balance - ? WHERE TeamID = ?", (amount, team))
    con.execute("INSERT INTO Finance_Transactions (TeamID, Day, Value, TransactionType, Reference, AffectsCostCap) VALUES (?, ?, ?, ?, -1, 0)",
                (team, today, -amount, ENGINE_PAYMENT))
    return [f"{what}: {_money(abs(amount))} {'paid by' if amount > 0 else received} your team"]


# ---- the programme ----

def _tables(con: sqlite3.Connection) -> None:
    lineup._tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_Programme (MakerID INTEGER PRIMARY KEY, Partner TEXT, StartDay INTEGER, NotBefore INTEGER, Paid INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_PartnerMoney (Season INTEGER, MakerID INTEGER, ProjectID INTEGER PRIMARY KEY, Amount INTEGER)")


def _row(con: sqlite3.Connection, maker_id: int | None) -> dict | None:
    if maker_id is None or not _has_table(con, "F1Mod_Programme"):
        return None
    row = con.execute("SELECT Partner, StartDay, NotBefore, Paid FROM F1Mod_Programme WHERE MakerID = ?", (maker_id,)).fetchone()
    return dict(zip(("partner", "day", "not_before", "paid"), row)) if row else None


def player_builder(con: sqlite3.Connection) -> int | None:
    """The engine the player's team is building, if there is one."""
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    return next((number for number, _, team_id, _ in builders(con) if team_id == team and _row(con, number)), None)


def partner_of(con: sqlite3.Connection, maker_id: int) -> str | None:
    return (_row(con, maker_id) or {}).get("partner")


def debut_season(con: sqlite3.Connection, maker_id: int) -> int | None:
    """When the engine will race, or None while that overhaul hasn't been announced."""
    return rules.next_overhaul(con, _row(con, maker_id)["not_before"] - 1)


def _share(con: sqlite3.Connection, partner: str | None, key: str) -> int:
    """The team's own part of what the factory costs."""
    return _part(prices(con), partner, key)


def _part(now: dict[str, int], partner: str | None, key: str) -> int:
    return round(now[key] * (1 - now["partner_share"] / 100 if partner else 1))


def _races_left(con: sqlite3.Connection, season: int, day: int) -> int:
    return con.execute("SELECT COUNT(*) FROM Races WHERE SeasonID = ? AND Day >= ? AND State != 2", (season, day)).fetchone()[0]


def _first_chance(con: sqlite3.Connection, day: int) -> int:
    """The first season an engine started on this day could race in, if that season has an overhaul."""
    season = _current_season(con)
    too_late = rules.next_overhaul(con, season) == season + 1 and _races_left(con, season, day) < ENOUGH_RACES
    return season + (2 if too_late else 1)


def cant_start(con: sqlite3.Connection) -> str:
    """Why the player's team can't start its own engine, or an empty string."""
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    if team not in f1_teams(con):
        return "You need to be running a Formula 1 team"
    own = con.execute("SELECT Name FROM Parts_Enum_EngineManufacturers WHERE TeamID = ?", (team,)).fetchone()
    if own:
        return f"You already have your own engine: {own[0]}"
    from . import future  # it needs this file too
    if future.on_hold(con):
        return f"{future.on_hold(con)[1]} is on hold. Bring it back instead of starting another"
    coming = next(((number, name) for number, name, team_id, _ in builders(con) if team_id == team), None)
    if coming:
        return "You're already building one" if _row(con, coming[0]) else f"{coming[1]} are already building your {lineup.SEASON} engine, and you'll be their works team"
    return ""


def default_name(con: sqlite3.Connection, partner: str | None) -> str:
    team = team_names(con).get(con.execute("SELECT TeamID FROM Player").fetchone()[0], "Your team")
    return (f"{team.split()[0]} {partner}" if partner else team)[:NAME_LIMIT].strip()


def tidy_name(name: str) -> str:
    """An engine's name with its spaces in order. Raises ValueError if it can't be used."""
    name = " ".join(name.split())
    if not name or len(name) > NAME_LIMIT or not all(c.isalnum() or c in " -.&'" for c in name):
        raise ValueError(f"an engine's name can have up to {NAME_LIMIT} letters and numbers")
    return name


def _free_name(con: sqlite3.Connection, name: str) -> str:
    name = tidy_name(name)
    if name.lower() in {n.lower() for n in [*(m[1] for m in makers(con)), *(b[1] for b in builders(con)), *heritage.RECORDS]}:
        raise ValueError(f"there's already an engine maker called {name}")
    return name


def mine(con: sqlite3.Connection) -> int | None:
    """The engine the player started, whether it's racing yet or not."""
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    row = con.execute("SELECT Value FROM Parts_Enum_EngineManufacturers WHERE TeamID = ?", (team,)).fetchone()
    return player_builder(con) if row is None else row[0] if _row(con, row[0]) else None


def rename(con: sqlite3.Connection, name: str) -> list[str]:
    """Give the player's own engine another name, everywhere it's shown."""
    number = mine(con)
    if number is None:
        raise ValueError("you don't have an engine of your own to name")
    old = workshop._maker(con, number)[0]
    if tidy_name(name) == old:
        return []
    if tidy_name(name).lower() != old.lower():
        name = _free_name(con, name)
    name = tidy_name(name)
    con.execute("UPDATE F1Mod_NewMakers SET Name = ? WHERE MakerID = ?", (name, number))
    con.execute("UPDATE Parts_Enum_EngineManufacturers SET Name = ? WHERE Value = ?", (name, number))
    return [f"{old} is now called {name}"]


def start(con: sqlite3.Connection, partner: str | None, name: str, day: int) -> tuple[list[str], int]:
    """Start the player's own engine. Returns (what was done, what the team pays now)."""
    reason = cant_start(con)
    if reason:
        raise ValueError(reason)
    if partner is not None and partner not in partners(con):
        raise ValueError(f"{partner} isn't looking for a team")
    name = _free_name(con, name or default_name(con, partner))
    _tables(con)
    season, team = _current_season(con), con.execute("SELECT TeamID FROM Player").fetchone()[0]
    number = min([0, *(r[0] for r in con.execute("SELECT MakerID FROM F1Mod_NewMakers"))]) - 1
    con.execute("INSERT INTO F1Mod_NewMakers (MakerID, Name, TeamID, StartSeason, State) VALUES (?, ?, ?, ?, 'building')", (number, name, team, season))
    first = _share(con, partner, "upfront")
    con.execute("INSERT INTO F1Mod_Programme VALUES (?, ?, ?, ?, ?)", (number, partner, day, _first_chance(con, day), first))
    development.set_traits(con, number, TRAITS[partner is not None])
    base, each = EXPERTISE_PARTNER
    for key in DEV_STATS:
        workshop.set_expertise(con, number, key, base + each * heritage.rating(partner) if partner else EXPERTISE_ALONE)
    ready = debut_season(con, number)
    return [f"{name} started{f' with {partner}' if partner else ''}. It races in {ready}" if ready else
            f"{name} started{f' with {partner}' if partner else ''}. It races when the next overhaul comes"], first


def money_back(con: sqlite3.Connection, number: int, day: int) -> int:
    """What the team gets for its part of the factory if it gives up. A partner sells its own part."""
    row = _row(con, number)
    return row["paid"] * GIVE_UP[day - row["day"] >= YEAR] // 100


def stop(con: sqlite3.Connection, day: int) -> tuple[list[str], int]:
    """Give up on the engine, and sell the factory for less than it cost. Returns (what was done, money back)."""
    number = player_builder(con)
    if number is None:
        raise ValueError("you aren't building an engine")
    name, paid, back = workshop._maker(con, number)[0], _row(con, number)["paid"], money_back(con, number, day)
    for table, column in (("F1Mod_NewMakers", "MakerID"), ("F1Mod_Programme", "MakerID"), ("F1Mod_PartnerMoney", "MakerID"), ("F1Mod_EngineResearch", "ManufacturerID"),
                          ("F1Mod_EngineDirections", "ManufacturerID"), ("F1Mod_EngineExpertise", "ManufacturerID"), ("F1Mod_EngineTraits", "ManufacturerID"),
                          ("F1Mod_EngineProjects", "ManufacturerID")):
        if _has_table(con, table):
            con.execute(f"DELETE FROM {table} WHERE {column} = ?", (number,))
    return [f"{name} was given up. The factory cost you {_money(paid)} and sold for {_money(back)}"], back


# ---- the factory ----

def owed(con: sqlite3.Connection, maker_id: int) -> int:
    row = _row(con, maker_id)
    return max(0, _share(con, row["partner"], "factory") - row["paid"])


def _races_to_go(con: sqlite3.Connection, maker_id: int, season: int, day: int) -> int:
    """Races from this one on until the engine's own first race."""
    ready = debut_season(con, maker_id)
    if ready is None:
        return UNKNOWN_RACES
    this_season = con.execute("SELECT COUNT(*), SUM(Day >= ?) FROM Races WHERE SeasonID = ?", (day, season)).fetchone()
    return max(1, (this_season[1] or 0) + max(0, ready - season - 1) * this_season[0])


def instalment(con: sqlite3.Connection, season: int, day: int) -> int:
    """What the factory costs the player's team at a race, noted as paid."""
    number = player_builder(con)
    if number is None or day <= _row(con, number)["day"]:
        return 0
    amount = min(owed(con, number), math.ceil(owed(con, number) / _races_to_go(con, number, season, day)))
    con.execute("UPDATE F1Mod_Programme SET Paid = Paid + ? WHERE MakerID = ?", (amount, number))
    return amount


# ---- the partner's money ----

def partner_left(con: sqlite3.Connection, maker_id: int | None, season: int) -> int:
    """What the partner still pays towards projects this season."""
    partner = partner_of(con, maker_id) if maker_id is not None else None
    if not partner:
        return 0
    used = con.execute("SELECT COALESCE(SUM(Amount), 0) FROM F1Mod_PartnerMoney WHERE MakerID = ? AND Season = ?", (maker_id, season)).fetchone()[0]
    return max(0, price(con, partner) - used)


def team_pays(con: sqlite3.Connection, project: dict) -> int:
    """The team's part of a new project. The partner's money goes first."""
    covered = min(project["Cost"], partner_left(con, project["ManufacturerID"], project["Season"]))
    if covered:
        con.execute("INSERT OR REPLACE INTO F1Mod_PartnerMoney VALUES (?, ?, ?, ?)", (project["Season"], project["ManufacturerID"], project["ProjectID"], covered))
    return project["Cost"] - covered


def team_part(con: sqlite3.Connection, project: dict, back: int) -> int:
    """How much of the money coming back from a project is the team's own."""
    row = con.execute("SELECT Amount FROM F1Mod_PartnerMoney WHERE ProjectID = ?", (project["ProjectID"],)).fetchone() if _has_table(con, "F1Mod_PartnerMoney") else None
    return back - round(back * row[0] / project["Cost"]) if row and project["Cost"] else back


def team_gets(con: sqlite3.Connection, project: dict, back: int) -> int:
    """Hand back a project's money. Returns the team's part; the partner's can be used again this season."""
    mine = team_part(con, project, back)
    if mine != back:
        con.execute("UPDATE F1Mod_PartnerMoney SET Amount = Amount - ? WHERE ProjectID = ?", (back - mine, project["ProjectID"]))
    return mine


# ---- its first race ----

def debut(con: sqlite3.Connection, season: int) -> tuple[list[dict], int]:
    """Engines whose overhaul has come join the game, before everyone's new engine is worked out. Returns (what to report, what the player owes)."""
    groups, bill = [], 0
    mine = player_builder(con)
    for number, name, team_id, started in builders(con):
        row = _row(con, number)
        if not row or row["not_before"] > season:
            continue
        if con.execute("SELECT 1 FROM Parts_Enum_EngineManufacturers WHERE TeamID = ?", (team_id,)).fetchone():
            con.execute("DELETE FROM F1Mod_NewMakers WHERE MakerID = ?", (number,))
            groups.append({"heading": name, "changes": ["The team has another engine of its own now, so this one was dropped"]})
            continue
        if number == mine:
            bill += owed(con, number)
        new = lineup.arrive(con, number, name, team_id, started, season)
        for table in ("F1Mod_Programme", "F1Mod_PartnerMoney"):
            con.execute(f"UPDATE {table} SET MakerID = ? WHERE MakerID = ?", (new, number))
        con.execute("UPDATE F1Mod_Programme SET Paid = Paid + ? WHERE MakerID = ?", (owed(con, new), new))
        groups.append({"heading": name, "changes": [f"{name} is ready for its first season, and {team_names(con)[team_id]} are its works team"]})
    return groups, bill


# ---- what the pages show ----

def offer(now: dict[str, int], alone: str, together: dict[str, str]) -> dict:
    """What each way to make an engine costs and brings, at these prices. The names are what the engine would be called."""
    return {"partners": [{"name": p, "heritage": heritage.rating(p), "record": heritage.record(p), "pays": now[p], "engine": together[p]} for p in together],
            "alone": {"heritage": heritage.NEWCOMER, "engine": alone},
            "costs": {who: {"upfront": _part(now, partner, "upfront"), "rest": max(0, _part(now, partner, "factory") - _part(now, partner, "upfront"))}
                      for who, partner in (("alone", None), ("partner", PARTNERS[0]))},
            "prices": [{"key": k, "label": label, "value": now[k], "default": default, "unit": unit} for k, (label, default, unit) in PRICES.items()]}


def new_career_view(now: dict[str, int], name: str, plan: dict | None, years: int | None = None) -> dict:
    """What a career that hasn't started yet can choose. Its team has no name we could know."""
    return {"season": lineup.START, "debut": lineup.SEASON, "seasons": lineup.SEASON - lineup.START, "missed": None, "mine": None, "cant_start": "",
            "chosen": {"partner": plan["partner"]} if plan else None, "name": name, "deal": contracts.new_career_view(years, now),
            **offer(now, name or "Your team", {p: name or f"Your team {p}" for p in PARTNERS})}


def view(con: sqlite3.Connection) -> dict:
    season, day = _current_season(con), con.execute("SELECT Day FROM Player_State").fetchone()[0]
    number, reason = player_builder(con), cant_start(con)
    chance = _first_chance(con, day)
    ready = rules.next_overhaul(con, chance - 1)
    before = rules.next_overhaul(con, season)
    built = None
    if number is not None:
        row, name = _row(con, number), workshop._maker(con, number)[0]
        races = _races_to_go(con, number, season, day + 1)
        total = _share(con, row["partner"], "factory")
        when = debut_season(con, number)
        built = {"name": name, "partner": row["partner"], "debut": when, "started": f"{game_date(row['day']):%d %b %Y}".lstrip("0"), "paid": row["paid"], "total": max(total, row["paid"]),
                "back": money_back(con, number, day), "each": math.ceil(owed(con, number) / races), "races": races if when else None, "heritage": workshop.maker_heritage(con, number),
                "partner_pays": price(con, row["partner"]) if row["partner"] else 0, "partner_left": partner_left(con, number, season)}
    from . import future, movers, supply
    seasons = ready - contracts.coming(con) if ready else None  # the season that's over doesn't count
    own = mine(con)
    return {"mine": built, "own_name": workshop._maker(con, own)[0] if own is not None else None, "cant_start": "" if number is not None else reason, "season": season, "debut": ready, "seasons": seasons,
            "missed": before if before and before != ready else None, "deal": contracts.view(con), "future": future.view(con), "supply": supply.view(con),
            "renamed": [{"game": movers.game_name(con, m, n), "now": n} for m, n, _ in makers(con) if movers.game_name(con, m, n) != n],
            **offer(prices(con), default_name(con, None), {p: default_name(con, p) for p in partners(con)})}
