"""What the player does with their own engine once it's racing: keep it, change partner, or go back to buying one.

It's always a plan for a season that hasn't started, so an engine never changes halfway through one. Going back to being a
customer puts the engine on hold: the maker leaves the game's list, and everything needed to bring it back is kept here. An
engine on hold falls behind, because the others keep developing theirs.
"""
from __future__ import annotations

import sqlite3

from . import contracts, lineup, programme, workshop
from .development import DEV_STATS, _customers, _has_table, makers
from .edits import _current_season, match_editor, move_stat, set_supplier, shown_value

KEEP, PARTNER, ALONE, CUSTOMER, RETURN = "keep", "partner", "alone", "customer", "return"
LOST_A_SEASON = 2  # points on every stat, for each season on hold
USUAL_YEARS = 3


def _tables(con: sqlite3.Connection) -> None:
    contracts._tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_NextEngine (MakerID INTEGER PRIMARY KEY, Season INTEGER, What TEXT, Partner TEXT, Supplier TEXT, Years INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_OnHold (MakerID INTEGER PRIMARY KEY, Season INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_OnHoldHistory (MakerID INTEGER, SeasonID INTEGER, TeamID INTEGER, PRIMARY KEY (MakerID, SeasonID, TeamID))")


def _team(con: sqlite3.Connection) -> int:
    return con.execute("SELECT TeamID FROM Player").fetchone()[0]


def racing(con: sqlite3.Connection) -> int | None:
    """The player's own engine, if it's racing."""
    number = programme.mine(con)
    return number if number is not None and number > 0 else None


def on_hold(con: sqlite3.Connection) -> tuple[int, str] | None:
    """(number, name) of the player's engine while it's on hold."""
    if not _has_table(con, "F1Mod_OnHold"):
        return None
    return con.execute("SELECT h.MakerID, n.Name FROM F1Mod_OnHold h JOIN F1Mod_NewMakers n ON n.MakerID = h.MakerID WHERE n.State = 'hold' AND n.TeamID = ?", (_team(con),)).fetchone()


def season_for(con: sqlite3.Connection) -> int:
    """The first season a plan made now can be for."""
    season = _current_season(con)
    done, left = contracts._races(con, season)
    held = on_hold(con)  # an engine put on hold sits out at least that season
    just_held = held and con.execute("SELECT 1 FROM F1Mod_OnHold WHERE MakerID = ? AND Season = ?", (held[0], season)).fetchone()
    return season if left and not done and not just_held else season + 1


def _others(con: sqlite3.Connection, number: int | None) -> dict[str, int]:
    return {name: m for m, name, _ in makers(con) if m != number}


def plan(con: sqlite3.Connection, what: str, partner: str | None, supplier: str | None, years: int | None, season: int) -> list[str]:
    """Plan what happens with the engine from a season on."""
    number, held = racing(con), on_hold(con)
    if number is None and not held:
        raise ValueError("you don't have an engine of your own")
    if what not in ((KEEP, RETURN) if held else (KEEP, PARTNER, ALONE, CUSTOMER)):
        raise ValueError("that isn't something you can do with your engine now")
    now = programme.partner_of(con, number) if number else None
    if what == PARTNER and partner not in programme.partners(con):
        raise ValueError(f"{partner} isn't looking for a team")
    if what == CUSTOMER:
        years = years or USUAL_YEARS
        if supplier not in _others(con, number):
            raise ValueError("pick who to buy your engine from")
        if years not in contracts.YEARS:
            raise ValueError(f"a deal can be for {contracts.YEARS[0]} to {contracts.YEARS[-1]} seasons")
    _tables(con)
    number, name = held or (number, workshop._maker(con, number)[0])
    con.execute("DELETE FROM F1Mod_NextEngine WHERE MakerID = ?", (number,))
    if what == KEEP or what == PARTNER and partner == now or what == ALONE and now is None:
        return [f"{season}: {name} stays {'on hold' if held else 'as it is'}"]
    con.execute("INSERT INTO F1Mod_NextEngine VALUES (?, ?, ?, ?, ?, ?)", (number, season, what, partner if what == PARTNER else None, supplier if what == CUSTOMER else None, years if what == CUSTOMER else None))
    return [f"{season}: {describe(what, partner, supplier, years, name)}"]


def describe(what: str, partner: str | None, supplier: str | None, years: int | None, name: str = "your engine") -> str:
    return {KEEP: "keep things as they are", PARTNER: f"{partner} join {name}", ALONE: f"{name} goes on without a partner", RETURN: f"{name} comes back",
            CUSTOMER: f"buy engines from {supplier} for {years or USUAL_YEARS} seasons, with {name} on hold"}[what]


def _planned(con: sqlite3.Connection) -> tuple | None:
    held = on_hold(con)
    number = held[0] if held else racing(con)
    if number is None or not _has_table(con, "F1Mod_NextEngine"):
        return None
    return con.execute("SELECT MakerID, Season, What, Partner, Supplier, Years FROM F1Mod_NextEngine WHERE MakerID = ?", (number,)).fetchone()


def leaving(con: sqlite3.Connection, season: int) -> int | None:
    """The player's engine, if it goes on hold when this season starts."""
    row = _planned(con)
    return row[0] if row and row[2] == CUSTOMER and row[1] <= season else None


def due(con: sqlite3.Connection) -> bool:
    row = _planned(con)
    return bool(row and row[1] <= _current_season(con))


def carry_out(con: sqlite3.Connection) -> list[dict]:
    """Do what was planned, once its season has come. Returns what to report."""
    if not due(con):
        return []
    number, _, what, partner, supplier, years = _planned(con)
    con.execute("DELETE FROM F1Mod_NextEngine WHERE MakerID = ?", (number,))
    if what in (PARTNER, ALONE):
        done = _change_partner(con, number, partner)
    elif what == CUSTOMER:
        others = _others(con, number)
        if supplier not in others:  # that supplier has gone since
            return [{"heading": "Your engine", "changes": [f"{supplier} don't supply engines any more, so you keep your own"]}]
        done = _hold(con, number, others[supplier], years)
    else:
        done = _bring_back(con, number)
    return [{"heading": "Your engine", "changes": done}]


def _change_partner(con: sqlite3.Connection, number: int, partner: str | None) -> list[str]:
    old, name = programme.partner_of(con, number), workshop._maker(con, number)[0]
    con.execute("UPDATE F1Mod_Programme SET Partner = ? WHERE MakerID = ?", (partner, number))
    done = [f"{partner} are now {name}'s partner and pay towards its projects" if partner else f"{old} have left, and {name} goes on alone"]
    if name == programme.default_name(con, old):  # it was never given a name of its own, so it follows the partner
        try:
            done += programme.rename(con, programme.default_name(con, partner))
        except ValueError:
            pass
    return done


def _hold(con: sqlite3.Connection, number: int, supplier: int, years: int) -> list[str]:
    _tables(con)
    lineup.keep(con)
    season, team, name = _current_season(con), _team(con), workshop._maker(con, number)[0]
    buyers = [t for t, _ in _customers(con, number)]
    names = {m: n for m, n, _ in makers(con)}
    model = next((lineup._team_designs(con, t) for t, m in con.execute("SELECT TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ? ORDER BY TeamID", (season,)).fetchall()
                  if t != team and t not in contracts._works(con)), None)
    # The game may not know a maker that isn't there, so its old seasons are kept here and shown under the new supplier until it's back
    con.execute("INSERT OR REPLACE INTO F1Mod_OnHoldHistory SELECT ?, SeasonID, TeamID FROM Parts_TeamHistory WHERE EngineManufacturer = ? AND SeasonID < ?", (number, number, season))
    con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = ? WHERE EngineManufacturer = ?", (supplier, number))
    con.execute("UPDATE Parts_EnginePurchase_MonthlyPayments SET EngineManufacturerID = ? WHERE EngineManufacturerID = ?", (supplier, number))
    if _has_table(con, "Player_PreSeason"):
        con.execute("UPDATE Player_PreSeason SET SelectedEngineManufacturer = ? WHERE SelectedEngineManufacturer = ?", (supplier, number))
    con.execute("DELETE FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (number,))
    con.execute("UPDATE F1Mod_NewMakers SET State = 'hold' WHERE MakerID = ?", (number,))
    con.execute("INSERT OR REPLACE INTO F1Mod_OnHold VALUES (?, ?)", (number, season))
    if model:
        lineup._make_masters(con, lineup._team_designs(con, team), tuple(model))  # a customer's parts, not a maker's
    for buyer in (team, *buyers):
        set_supplier(con, buyer, supplier)
        contracts.follow(con, buyer, supplier)
    con.execute("INSERT OR REPLACE INTO F1Mod_SupplierDeals VALUES (?, ?, ?, ?)", (team, supplier, season, season + years - 1))
    return [f"{name} is on hold, and you race with {names[supplier]} until the end of {season + years - 1}"] + \
        ([f"{name}'s customers now buy from {names[supplier]} too"] if buyers else [])


def _bring_back(con: sqlite3.Connection, number: int) -> list[str]:
    season, team, name = _current_season(con), _team(con), on_hold(con)[1]
    away = max(1, season - con.execute("SELECT Season FROM F1Mod_OnHold WHERE MakerID = ?", (number,)).fetchone()[0])
    others = makers(con)
    average = {key: sum(lineup._score(con, m, *key) or 0 for m, _, _ in others) / len(others) for key in DEV_STATS}
    old = {(p, s): v for p, s, v in con.execute("SELECT PartType, PartStat, Value FROM F1Mod_NewMakerStats WHERE MakerID = ?", (number,))}
    designs = lineup._team_designs(con, team)
    cheapest = con.execute("SELECT Value FROM Parts_Enum_EngineManufacturers ORDER BY Cost, Value LIMIT 1").fetchone()[0]
    lineup._make_masters(con, designs, lineup._designs(con, cheapest))
    lineup._enter(con, name, team, designs, cheapest, number)
    for (part, stat), score in average.items():  # what it had, never better than the field, and less for every season away
        shown = shown_value(stat, min(old.get((part, stat), score), score)) - LOST_A_SEASON * away
        move_stat(con, designs[part], part, stat, max(shown_value(stat, 0), shown))
    con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = ? WHERE EXISTS (SELECT 1 FROM F1Mod_OnHoldHistory h WHERE h.MakerID = ? AND h.SeasonID = Parts_TeamHistory.SeasonID "
                "AND h.TeamID = Parts_TeamHistory.TeamID)", (number, number))
    for table in ("F1Mod_OnHold", "F1Mod_OnHoldHistory"):
        con.execute(f"DELETE FROM {table} WHERE MakerID = ?", (number,))
    con.execute("DELETE FROM F1Mod_SupplierDeals WHERE TeamID = ?", (team,))
    con.execute("UPDATE F1Mod_NewMakers SET State = 'racing', EngineDesignID = ?, ErsDesignID = ?, GearboxDesignID = ? WHERE MakerID = ?", (*designs, number))
    lineup._own_engine(con, number, team)
    lineup.keep(con)
    match_editor(con, team)
    return [f"{name} is back after {away} season{'' if away == 1 else 's'} on hold. It has some catching up to do"]


def view(con: sqlite3.Connection) -> dict | None:
    """What the pages show, or None for a team without an engine of its own that has raced."""
    held, number = on_hold(con), racing(con)
    if number is None and not held:
        return None
    row = _planned(con)
    partner = programme.partner_of(con, held[0] if held else number)
    return {"name": held[1] if held else workshop._maker(con, number)[0], "on_hold": held is not None, "season": row[1] if row else season_for(con), "partner": partner,
            "planned": dict(zip(("what", "partner", "supplier", "years"), row[2:])) if row else {"what": KEEP, "partner": None, "supplier": None, "years": None},
            "partners": [{"name": p, "pays": programme.price(con, p)} for p in programme.partners(con)], "suppliers": sorted(_others(con, number)),
            "years": list(contracts.YEARS), "usual_years": USUAL_YEARS}
