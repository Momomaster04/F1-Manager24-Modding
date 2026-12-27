"""Selling the player's own engine to other teams.

A team signs for 2 to 5 seasons, from the next one on, and pays for every race. It only wants an engine that's better than
the one it has, and the dearer yours is, the better it has to be. A team that still has a deal can be bought out of it.
The game itself never pays a maker for its customers, so nothing is paid twice.
"""
from __future__ import annotations

import sqlite3

from . import contracts, future, movers, programme, projects
from .development import _customers, _has_table, makers
from .edits import _current_season, set_supplier
from .queries import team_names

MOST = 2  # teams the player can supply. More than that takes a bigger factory
USUAL_PRICE = 20_000_000  # what the game's own engines cost a season, give or take
WORTH = 0.1  # how much better the engine has to be for each million above that
USUAL_YEARS = 3


def _tables(con: sqlite3.Connection) -> None:
    contracts._tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_Supply (TeamID INTEGER PRIMARY KEY, Season INTEGER, Years INTEGER, BuyOut INTEGER)")


def signed(con: sqlite3.Connection) -> dict[int, tuple[int, int, int]]:
    """{team: (first season, seasons, what buying it out cost)} for deals that haven't started."""
    return {t: tuple(r) for t, *r in con.execute("SELECT TeamID, Season, Years, BuyOut FROM F1Mod_Supply")} if _has_table(con, "F1Mod_Supply") else {}


def _until(con: sqlite3.Connection, team: int) -> int | None:
    row = con.execute("SELECT LastSeason FROM F1Mod_SupplierDeals WHERE TeamID = ?", (team,)).fetchone() if contracts.in_use(con) else None
    return row[0] if row else None


def _offer(con: sqlite3.Connection, number: int, team: int, season: int) -> dict:
    """What a team thinks of the player's engine, and what freeing it from its supplier costs."""
    now, until = contracts._supplier(con, team, _current_season(con)), _until(con, team)
    others = [projects.index(con, m) for m, _, _ in makers(con) if m != number]
    against = sum(others) / len(others) if now == number or now is None else projects.index(con, now)  # a customer looks at what else there is
    better = projects.index(con, number) - against - (programme.price(con, "supply") - USUAL_PRICE) / 1_000_000 * WORTH
    tied = until is not None and until >= season
    reason = "" if better > 0 else "Your engine isn't better than theirs" if now != number else "They can get a better engine"
    if now == number and tied:
        reason = "Already your customer"
    elif team in movers.joining(con):
        reason = "They're getting an engine of their own"
    elif contracts._owners_engine(con, team):
        reason = "Red Bull own them"
    return {"supplier": {m: n for m, n, _ in makers(con)}.get(now, "–"), "until": until if tied else None, "cost": programme.price(con, "leave") * (until - season + 1) if tied and now != number else 0,
            "wants": not reason, "why": reason, "customer": now == number}


def sign(con: sqlite3.Connection, team: int, years: int | None, season: int) -> tuple[list[str], int]:
    """Sign a team from a season on, or with no years, take that back. Returns (what was done, what the player pays)."""
    number, names, before = future.racing(con), team_names(con), signed(con).get(team)
    if number is None:
        raise ValueError("you don't have an engine to sell")
    if team not in contracts._rivals(con):
        raise ValueError("that team doesn't buy its engine")
    _tables(con)
    paid = before[2] if before else 0
    con.execute("DELETE FROM F1Mod_Supply WHERE TeamID = ?", (team,))
    if years is None:
        return ([f"{names[team]} won't be your customer after all"] if before else []), -paid
    if years not in contracts.YEARS:
        raise ValueError(f"a deal can be for {contracts.YEARS[0]} to {contracts.YEARS[-1]} seasons")
    offer = _offer(con, number, team, season)
    if not offer["wants"]:
        raise ValueError(f"{names[team]} said no: {offer['why']}")
    if len({*signed(con), *_staying(con, number, season)} - {team}) >= MOST:
        raise ValueError(f"you can only supply {MOST} teams")
    con.execute("INSERT INTO F1Mod_Supply VALUES (?, ?, ?, ?)", (team, season, years, offer["cost"]))
    return [f"{names[team]} race with your engine from {season} until the end of {season + years - 1}"], offer["cost"] - paid


def _staying(con: sqlite3.Connection, number: int, season: int) -> list[int]:
    return [t for t, _ in _customers(con, number) if (_until(con, t) or 0) >= season]


def due(con: sqlite3.Connection) -> bool:
    return any(first <= _current_season(con) for first, _, _ in signed(con).values())


def carry_out(con: sqlite3.Connection) -> list[dict]:
    """New customers get the engine, once their season has come."""
    number, season, done = future.racing(con), _current_season(con), []
    for team, (first, years, _) in signed(con).items():
        if first > season:
            continue
        con.execute("DELETE FROM F1Mod_Supply WHERE TeamID = ?", (team,))
        if number is None or team not in contracts._rivals(con):
            continue
        set_supplier(con, team, number)
        con.execute("INSERT OR REPLACE INTO F1Mod_SupplierDeals VALUES (?, ?, ?, ?)", (team, number, first, first + years - 1))
        done.append(f"{team_names(con)[team]} race with your engine until the end of {first + years - 1}")
    return [{"heading": "Your customers", "changes": done}] if done else []


def drop(con: sqlite3.Connection) -> int:
    """Take back every deal that hasn't started, because the engine is put on hold. Returns the money that comes back."""
    back = sum(cost for _, _, cost in signed(con).values())
    if back or signed(con):
        con.execute("DELETE FROM F1Mod_Supply")
    return back


def income(con: sqlite3.Connection, season: int) -> int:
    """What the player's customers pay for one race."""
    number = future.racing(con)
    if number is None:
        return 0
    races = con.execute("SELECT COUNT(*) FROM Races WHERE SeasonID = ?", (season,)).fetchone()[0]
    return len(_customers(con, number)) * programme.price(con, "supply") // max(1, races)


def view(con: sqlite3.Connection) -> dict | None:
    number = future.racing(con)
    if number is None:
        return None
    season, names, waiting = future.season_for(con), team_names(con), signed(con)
    teams = [{"id": t, "team": names[t], **_offer(con, number, t, season), "years": waiting[t][1] if t in waiting else None} for t in contracts._rivals(con)]
    return {"season": season, "price": programme.price(con, "supply"), "most": MOST, "years": list(contracts.YEARS), "usual_years": USUAL_YEARS, "teams": teams,
            "full": len({*waiting, *_staying(con, number, season)}) >= MOST, "customers": [t["team"] for t in teams if t["customer"]]}
