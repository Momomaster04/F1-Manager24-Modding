"""Engine supply deals that last several seasons.

The game asks for a supplier every winter and lets its own teams swap every year. Real deals last longer, so here a team
signs for 2 to 5 seasons. The game knows nothing about that: it keeps one supplier a season. So a deal is only how long it
lasts, and the supplier is whoever the game says the team raced with in its first season. If the game has another supplier
later in the deal, the right one is put back.

A team building its own engine has a deal until that engine is ready, even if that's one season, which costs extra.
"""
from __future__ import annotations

import random
import sqlite3

from . import development, lineup, programme
from .development import _has_table, _setting, makers
from .edits import _current_season, set_supplier
from .queries import career_id, f1_teams, team_names

YEARS = (2, 3, 4, 5)
USUAL = 2  # when the player doesn't say
FROM = "ContractsFrom"  # the first season the player's supplier needs a deal
RED_BULL, RACING_BULLS = 3, 8  # they have the same owner
OLD_DEALS_END = lineup.SEASON - 1  # the real deals in 2024 ran to the end of those rules


def _tables(con: sqlite3.Connection) -> None:
    development.ensure_tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_SupplierDeals (TeamID INTEGER PRIMARY KEY, MakerID INTEGER, FirstSeason INTEGER, LastSeason INTEGER)")


def _player(con: sqlite3.Connection) -> int:
    return con.execute("SELECT TeamID FROM Player").fetchone()[0]


def _works(con: sqlite3.Connection) -> set[int]:
    return {t for t, in con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers")}


def _supplier(con: sqlite3.Connection, team_id: int, season: int) -> int | None:
    row = con.execute("SELECT EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ? AND TeamID = ?", (season, team_id)).fetchone()
    return row[0] if row else None


def _races(con: sqlite3.Connection, season: int) -> tuple[int, int]:
    """(races raced, races still to come) in a season."""
    today = con.execute("SELECT Day FROM Player_State").fetchone()[0]
    done, left = con.execute("SELECT SUM(State = 2), SUM(State != 2 AND Day >= ?) FROM Races WHERE SeasonID = ?", (today, season)).fetchone()
    return done or 0, left or 0


def coming(con: sqlite3.Connection) -> int:
    """The season a supplier picked now is for: this one, or the next once this one's races are over."""
    season = _current_season(con)
    return season if _races(con, season)[1] else season + 1


def _follows(con: sqlite3.Connection) -> bool:
    """Whether this career is one that gets brought up to date, so a deal nobody picked would really be written down."""
    return in_use(con) or _setting(con, "EngineProjects") == "1" or _setting(con, "EngineProjects") is None and _current_season(con) < lineup.SEASON


def _starts(con: sqlite3.Connection) -> int:
    saved = _setting(con, FROM)
    if saved is not None:
        return int(saved)
    season = _current_season(con)
    return season + 1 if _races(con, season)[0] else coming(con)  # nobody is signed up halfway through a season without being asked


def deal(con: sqlite3.Connection) -> dict | None:
    """The player's team's deal, or None without one. Whatever wasn't chosen is filled in the way it will be."""
    team, season = _player(con), _current_season(con)
    if team not in f1_teams(con) or team in _works(con):
        return None
    row = con.execute("SELECT MakerID, FirstSeason, LastSeason FROM F1Mod_SupplierDeals WHERE TeamID = ?", (team,)).fetchone() if _has_table(con, "F1Mod_SupplierDeals") else None
    if row and row[2] >= season:
        maker, first, last = row
    elif _follows(con) and season >= _starts(con) and coming(con) == season:
        maker, first, last = None, season, season + USUAL - 1
    else:
        return None
    own = programme.player_builder(con)
    ready = programme.debut_season(con, own) if own is not None else None
    if ready and ready > season:  # their own engine takes over, and until then nobody has to be asked again
        fresh = maker is None or first >= season
        last = ready - 1 if fresh else min(last, ready - 1)
    maker = maker or _supplier(con, team, first)
    names = {m: n for m, n, _ in makers(con)}
    if maker is not None and maker not in names:
        return None
    return {"maker_id": maker, "maker": names.get(maker), "first": first, "last": last}


def locked(con: sqlite3.Connection) -> dict | None:
    """The player's deal, if it was signed in an earlier season and covers the one a supplier would be picked for."""
    now, season = deal(con), coming(con)
    return now if now and now["maker_id"] and now["first"] < season <= now["last"] else None


def sign(con: sqlite3.Connection, years: int, season: int) -> list[str]:
    """Sign with whoever the player races with in `season`."""
    if years not in YEARS:
        raise ValueError(f"a deal can be for {YEARS[0]} to {YEARS[-1]} seasons")
    if _player(con) not in f1_teams(con) or _player(con) in _works(con):
        raise ValueError("your team doesn't buy its engine")
    now = deal(con)
    if now and now["maker_id"] and now["first"] < season <= now["last"]:
        raise ValueError(f"you're signed with {now['maker']} until the end of {now['last']}")
    _tables(con)
    con.execute("INSERT OR REPLACE INTO F1Mod_SupplierDeals VALUES (?, NULL, ?, ?)", (_player(con), season, season + years - 1))
    return [f"Engine supply deal: {years} seasons, until the end of {season + years - 1}"]


def leaving_costs(con: sqlite3.Connection, now: dict, after: int) -> int:
    return programme.price(con, "leave") * max(0, now["last"] - after)


def leave(con: sqlite3.Connection, after: int) -> tuple[list[str], int]:
    """End the player's deal after a season. Returns (what was done, what it costs)."""
    now = deal(con)
    if not now or now["last"] <= after or now["first"] > after:
        raise ValueError("there's no deal to leave")
    _tables(con)
    cost = leaving_costs(con, now, after)
    con.execute("INSERT OR REPLACE INTO F1Mod_SupplierDeals VALUES (?, ?, ?, ?)", (_player(con), now["maker_id"], now["first"], after))
    return [f"The deal with {now['maker'] or 'your supplier'} ends after {after}, {now['last'] - after} season{'' if now['last'] - after == 1 else 's'} early"], cost


def follow(con: sqlite3.Connection, team_id: int, maker_id: int) -> None:
    """A supplier changed by hand on the panel takes over the deal."""
    if _has_table(con, "F1Mod_SupplierDeals"):
        con.execute("UPDATE F1Mod_SupplierDeals SET MakerID = ? WHERE TeamID = ? AND LastSeason >= ?", (maker_id, team_id, _current_season(con)))


def _rivals(con: sqlite3.Connection) -> list[int]:
    return sorted(set(f1_teams(con)) - _works(con) - {_player(con)})


def _wrong(con: sqlite3.Connection) -> list[tuple[int, int, int]]:
    """(team, its real supplier, last season) wherever the game has another supplier than the deal says."""
    season, works, known = _current_season(con), _works(con), {m for m, _, _ in makers(con)}
    if not _has_table(con, "F1Mod_SupplierDeals"):
        return []
    return [(t, m, last) for t, m, first, last in con.execute("SELECT TeamID, MakerID, FirstSeason, LastSeason FROM F1Mod_SupplierDeals ORDER BY TeamID").fetchall()
            if m in known and first <= season <= last and t not in works and _supplier(con, t, season) not in (None, m)]


def _unsigned(con: sqlite3.Connection) -> list[int]:
    """Teams racing this season without a deal that's been written down."""
    season = _current_season(con)
    have = {t for t, in con.execute("SELECT TeamID FROM F1Mod_SupplierDeals WHERE MakerID IS NOT NULL AND LastSeason >= ?", (season,))} if _has_table(con, "F1Mod_SupplierDeals") else set()
    teams = [t for t in _rivals(con) if _supplier(con, t, season)]
    now = deal(con)
    if now and now["maker_id"] and now["first"] <= season:
        teams.append(_player(con))
    return [t for t in teams if t not in have]


def _owners_engine(con: sqlite3.Connection, team: int) -> int | None:
    """Racing Bulls always race with Red Bull's engine, once Red Bull make one."""
    row = con.execute("SELECT Value FROM Parts_Enum_EngineManufacturers WHERE TeamID = ?", (RED_BULL,)).fetchone()
    return row[0] if row and team == RACING_BULLS else None


def due(con: sqlite3.Connection) -> bool:
    return coming(con) == _current_season(con) and (_setting(con, FROM) is None or bool(_wrong(con)) or bool(_unsigned(con)))


def in_use(con: sqlite3.Connection) -> bool:
    return _has_table(con, "F1Mod_SupplierDeals")


def advance(con: sqlite3.Connection) -> list[dict]:
    """Write down new deals and hold every team to its own. Returns what to report."""
    season = _current_season(con)
    if coming(con) != season:  # between seasons nobody has picked yet
        return []
    starts, changes = _starts(con), []
    _tables(con)
    names, engines, player = team_names(con), {m: n for m, n, _ in makers(con)}, _player(con)
    con.execute("INSERT OR IGNORE INTO F1Mod_Settings VALUES (?, ?)", (FROM, str(starts)))
    for team in _unsigned(con):
        if team == player:
            now = deal(con)
            maker, first, last = now["maker_id"], now["first"], now["last"]
            changes.append(f"You're signed with {now['maker']} until the end of {last}")
            if first == last:
                changes += programme.pay(con, programme.price(con, "short"), "One-year engine deal")
        else:
            maker, first = _owners_engine(con, team) or _supplier(con, team, season), season
            years = random.Random(f"{career_id(con)}/{team}/{season}").choice(YEARS)
            last = OLD_DEALS_END if season <= OLD_DEALS_END else season + years - 1
        con.execute("INSERT OR REPLACE INTO F1Mod_SupplierDeals VALUES (?, ?, ?, ?)", (team, maker, first, last))
    for team, maker, last in _wrong(con):
        try:
            set_supplier(con, team, maker)
        except ValueError:
            continue
        changes.append(f"{names.get(team, team)} stay with {engines[maker]}: their deal runs until the end of {last}")
    return [{"heading": "Engine supply deals", "changes": changes}] if changes else []


def real_deal(con: sqlite3.Connection, team_id: int, maker_id: int) -> None:
    """The 2026 customers' real deals run to 2030, like McLaren's and Williams's."""
    _tables(con)
    con.execute("INSERT OR REPLACE INTO F1Mod_SupplierDeals VALUES (?, ?, ?, ?)", (team_id, maker_id, lineup.SEASON, lineup.SEASON + 4))


def _shown(now: dict | None, held: bool, season: int, years: int | None, short: int, cost: int) -> dict:
    return {"season": season, "locked": held, "maker": now["maker"] if now else None, "first": now["first"] if now else None, "last": now["last"] if now else None,
            "years": years, "usual": USUAL, "short": short, "leave": cost, "options": [{"years": y, "until": season + y - 1} for y in YEARS]}


def view(con: sqlite3.Connection) -> dict | None:
    """What the pages show, or None for a team that makes its own engine."""
    if _player(con) not in f1_teams(con) or _player(con) in _works(con):
        return None
    now, held, season = deal(con), locked(con), coming(con)
    row = con.execute("SELECT LastSeason - FirstSeason + 1 FROM F1Mod_SupplierDeals WHERE TeamID = ? AND FirstSeason = ?", (_player(con), season)).fetchone() if _has_table(con, "F1Mod_SupplierDeals") else None
    from . import movers  # it needs this file too
    shown = _shown(now, held is not None, season, row[0] if row and row[0] in YEARS else None, programme.price(con, "short"), leaving_costs(con, now, _current_season(con)) if now and now["first"] <= _current_season(con) else 0)
    return {**shown, "card": movers.game_name(con, now["maker_id"], now["maker"]) if now and now["maker_id"] else None}


def new_career_view(years: int | None, now: dict[str, int]) -> dict:
    return _shown(None, False, lineup.START, years, now["short"], 0)

