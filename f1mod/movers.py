"""Engine makers that come and go when the rules change.

It can only happen at an overhaul after 2026, and it's known as soon as that overhaul is announced, two years ahead:
  - A maker that ended the last two seasons with the worst engine may give up. A carmaker then takes over its engine
    factory, works team and customers. Nobody loses their engine, and the game keeps a maker it knows.
  - A carmaker may start an engine from nothing with a team that buys one now, the way Audi did with Sauber.
Both go ahead unless the player, as the FIA, blocks them before the overhaul comes.
"""
from __future__ import annotations

import random
import sqlite3

from . import contracts, development, heritage, lineup, programme, report, rules, workshop
from .development import DEV_STATS, _has_table, _setting, builders, makers
from .edits import _current_season, match_editor
from .queries import career_id, team_names

TAKEOVER, JOIN = "takeover", "join"
CARMAKERS = {"Toyota": {"RnD": 7, "Budget": 8, "Consistency": 7, "Risk": 4}, "BMW": {"RnD": 7, "Budget": 7, "Consistency": 6, "Risk": 5},
             "Cadillac": {"RnD": 6, "Budget": 9, "Consistency": 5, "Risk": 6}, "Peugeot": {"RnD": 5, "Budget": 6, "Consistency": 5, "Risk": 6}}
CHANCE = {TAKEOVER: 0.6, JOIN: 0.5}
FERRARI = 1  # they've never missed a season
MOST_MAKERS = 7  # without the player's own
KEPT, NEW_EXPERTISE = 0.7, 300  # what a new owner still knows, and what a new maker starts with
DONE_FOR = "MakerMovesFor"  # the overhaul that has been thought about


def _tables(con: sqlite3.Connection) -> None:
    lineup._tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_MakerMoves (MoveID INTEGER PRIMARY KEY, Season INTEGER, Kind TEXT, Name TEXT, TeamID INTEGER, MakerID INTEGER, Allowed INTEGER, State TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_MakerNames (MakerID INTEGER, Name TEXT, LastSeason INTEGER, PRIMARY KEY (MakerID, LastSeason))")


def _planned(con: sqlite3.Connection) -> list[dict]:
    if not _has_table(con, "F1Mod_MakerMoves"):
        return []
    return [dict(zip(("id", "season", "kind", "name", "team", "maker", "allowed"), r)) for r in con.execute(
        "SELECT MoveID, Season, Kind, Name, TeamID, MakerID, Allowed FROM F1Mod_MakerMoves WHERE State = 'planned' ORDER BY MoveID")]


def joining(con: sqlite3.Connection) -> set[int]:
    """Teams about to get an engine of their own."""
    return {m["team"] for m in _planned(con) if m["kind"] == JOIN and m["allowed"]}


def names_then(con: sqlite3.Connection) -> list[tuple[int, str, int]]:
    """(maker, name it had, last season it had it) for makers that were taken over."""
    return con.execute("SELECT MakerID, Name, LastSeason FROM F1Mod_MakerNames ORDER BY LastSeason DESC").fetchall() if _has_table(con, "F1Mod_MakerNames") else []


def game_name(con: sqlite3.Connection, maker_id: int, name: str) -> str:
    """What the game's own screens still call a maker."""
    return next((old for m, old, _ in reversed(names_then(con)) if m == maker_id), name)


def _overhaul(con: sqlite3.Connection) -> int | None:
    season = rules.next_overhaul(con, _current_season(con))
    return season if season and season > rules.FIRST_OVERHAUL else None


def due(con: sqlite3.Connection) -> bool:
    ahead = _overhaul(con)
    return _setting(con, DONE_FOR) != (str(ahead) if ahead else None) and bool(ahead or _planned(con))


def consider(con: sqlite3.Connection) -> list[dict]:
    """Once an overhaul is announced, see who wants to come and go. If it's called off, so are they."""
    if not due(con):
        return []
    _tables(con)
    ahead, changes = _overhaul(con), []
    for move in _planned(con):
        if move["season"] != ahead:
            _stop_building(con, move)
            con.execute("DELETE FROM F1Mod_MakerMoves WHERE MoveID = ?", (move["id"],))
            changes.append(f"{move['name']} aren't coming in {move['season']} any more")
    con.execute("DELETE FROM F1Mod_Settings WHERE Key = ?", (DONE_FOR,))
    if ahead:
        con.execute("INSERT INTO F1Mod_Settings VALUES (?, ?)", (DONE_FOR, str(ahead)))
        changes += _propose(con, ahead)
    return [{"heading": f"{ahead} engine makers" if ahead else "Engine makers", "changes": changes}] if changes else []


def _propose(con: sqlite3.Connection, ahead: int) -> list[str]:
    rng, season, player = random.Random(f"{career_id(con)}/movers/{ahead}"), _current_season(con), contracts._player(con)
    works, mine = dict(con.execute("SELECT Value, TeamID FROM Parts_Enum_EngineManufacturers")), programme.mine(con)
    taken = {n for _, n, _ in makers(con)} | {n for _, n, _, _ in builders(con)} | ({programme.partner_of(con, mine)} if mine is not None else set())
    if _has_table(con, "F1Mod_NextEngine"):
        taken |= {p for p, in con.execute("SELECT Partner FROM F1Mod_NextEngine")}
    if _has_table(con, "F1Mod_Programme"):  # also while the player's engine is on hold
        taken |= {p for p, in con.execute("SELECT Partner FROM F1Mod_Programme")}
    free = [c for c in CARMAKERS if c not in taken]
    rng.shuffle(free)
    leaving = report.last_place(con, (season - 1, season - 2), {FERRARI, *(m for m, t in works.items() if t == player)})
    wants_out, wants_in, changes = rng.random() < CHANCE[TAKEOVER], rng.random() < CHANCE[JOIN], []
    if leaving in works and wants_out and free:
        _add(con, ahead, TAKEOVER, free.pop(), works[leaving], leaving)
    from . import supply  # it needs this file too
    teams = [t for t in contracts._rivals(con) if t not in supply.signed(con) and not contracts._owners_engine(con, t)
             and contracts._supplier(con, t, season) != mine]
    if wants_in and free and teams and sum(t != player for t in works.values()) < MOST_MAKERS:
        _add(con, ahead, JOIN, free.pop(), rng.choice(teams), None)
    return [describe(con, m) for m in _planned(con)]


def _add(con: sqlite3.Connection, season: int, kind: str, name: str, team: int, maker_id: int | None) -> None:
    number = con.execute("INSERT INTO F1Mod_MakerMoves (Season, Kind, Name, TeamID, MakerID, Allowed, State) VALUES (?, ?, ?, ?, ?, 1, 'planned')", (season, kind, name, team, maker_id)).lastrowid
    if kind == JOIN:
        _start_building(con, number, name, team)


def _start_building(con: sqlite3.Connection, move: int, name: str, team: int) -> None:
    number = min([0, *(r[0] for r in con.execute("SELECT MakerID FROM F1Mod_NewMakers"))]) - 1
    con.execute("INSERT INTO F1Mod_NewMakers (MakerID, Name, TeamID, StartSeason, State) VALUES (?, ?, ?, ?, 'building')", (number, name, team, _current_season(con)))
    development.set_traits(con, number, CARMAKERS[name])
    for key in DEV_STATS:
        workshop.set_expertise(con, number, key, NEW_EXPERTISE)
    con.execute("UPDATE F1Mod_MakerMoves SET MakerID = ? WHERE MoveID = ?", (number, move))


def _stop_building(con: sqlite3.Connection, move: dict) -> None:
    if move["kind"] != JOIN or move["maker"] is None:
        return
    con.execute("DELETE FROM F1Mod_NewMakers WHERE MakerID = ?", (move["maker"],))
    for table in ("F1Mod_EngineProjects", "F1Mod_EngineResearch", "F1Mod_EngineDirections", "F1Mod_EngineExpertise", "F1Mod_EngineTraits"):
        if _has_table(con, table):
            con.execute(f"DELETE FROM {table} WHERE ManufacturerID = ?", (move["maker"],))
    con.execute("UPDATE F1Mod_MakerMoves SET MakerID = NULL WHERE MoveID = ?", (move["id"],))


def describe(con: sqlite3.Connection, move: dict) -> str:
    team = team_names(con).get(move["team"], "a team")
    if move["kind"] == JOIN:
        return f"{move['name']} want to make engines with {team} from {move['season']}"
    old = next((n for m, n, _ in makers(con) if m == move["maker"]), "A maker")
    return f"{old} want to quit, and {move['name']} would take over their engines and {team} from {move['season']}"


def allow(con: sqlite3.Connection, number: int, allowed: bool) -> list[str]:
    """The FIA's say in it."""
    move = next((m for m in _planned(con) if m["id"] == number), None)
    if move is None:
        raise ValueError("that isn't up to you any more")
    if bool(move["allowed"]) == allowed:
        return []
    con.execute("UPDATE F1Mod_MakerMoves SET Allowed = ? WHERE MoveID = ?", (int(allowed), number))
    if move["kind"] == JOIN:
        if allowed:  # what they had is gone, so they start again
            _start_building(con, number, move["name"], move["team"])
        else:
            _stop_building(con, move)
    return [f"{'Approved' if allowed else 'Blocked'}: {describe(con, move)}"]


def arrive(con: sqlite3.Connection, season: int) -> list[dict]:
    """What was approved happens, just before everyone's new engine is worked out."""
    changes, player = [], contracts._player(con)
    for move in _planned(con):
        if move["season"] > season:
            continue
        works = dict(con.execute("SELECT Value, TeamID FROM Parts_Enum_EngineManufacturers"))
        possible = move["allowed"] and move["season"] == season and move["team"] != player
        if possible and move["kind"] == TAKEOVER and works.get(move["maker"]) == move["team"]:
            changes.append(_take_over(con, move, season))
        elif possible and move["kind"] == JOIN and move["team"] not in works.values() and move["maker"] is not None:
            started = con.execute("SELECT StartSeason FROM F1Mod_NewMakers WHERE MakerID = ?", (move["maker"],)).fetchone()[0]
            lineup.arrive(con, move["maker"], move["name"], move["team"], started, season)
            if contracts.in_use(con):
                con.execute("DELETE FROM F1Mod_SupplierDeals WHERE TeamID = ?", (move["team"],))
            changes.append(f"{move['name']} arrive with {team_names(con)[move['team']]}")
        else:
            _stop_building(con, move)
        con.execute("UPDATE F1Mod_MakerMoves SET State = 'done' WHERE MoveID = ?", (move["id"],))
    return [{"heading": f"{season} engine makers", "changes": changes}] if changes else []


def _take_over(con: sqlite3.Connection, move: dict, season: int) -> str:
    number, old = move["maker"], next(n for m, n, _ in makers(con) if m == move["maker"])
    con.execute("INSERT OR REPLACE INTO F1Mod_MakerNames VALUES (?, ?, ?)", (number, old, season - 1))
    con.execute("UPDATE Parts_Enum_EngineManufacturers SET Name = ? WHERE Value = ?", (move["name"], number))
    development.set_traits(con, number, CARMAKERS[move["name"]])
    for key in DEV_STATS:
        score = lineup._score(con, number, *key) or 0
        workshop.set_expertise(con, number, key, max(NEW_EXPERTISE, KEPT * workshop.expertise(con, number, key, score)))
    lineup._remember(con, number, move["name"], move["team"], season, season)
    match_editor(con, move["team"])
    return f"{old} quit, and {move['name']} take over their engines and {team_names(con)[move['team']]}"


def view(con: sqlite3.Connection) -> dict[int, list[dict]]:
    """{season: what's planned for it}"""
    found: dict[int, list[dict]] = {}
    for move in _planned(con):
        found.setdefault(move["season"], []).append({"id": move["id"], "text": describe(con, move), "allowed": bool(move["allowed"]), "heritage": heritage.rating(move["name"])})
    return found
