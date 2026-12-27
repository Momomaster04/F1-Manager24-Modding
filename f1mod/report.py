"""The season report: how every engine did in a season, on one page.

It needs to know where each engine started, and the game only knows where it is now. So the engines are written down when a
season starts and when it ends (F1Mod_EngineYears). A season that's still running is compared with the engines as they are.
"""
from __future__ import annotations

import json
import sqlite3

from . import contracts, development, future, projects
from .development import _has_table, makers
from .queries import f1_teams, team_colours, team_names

F1 = 1  # RaceFormula


def _tables(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineYears (Season INTEGER, MakerID INTEGER, Name TEXT, TeamID INTEGER, StartWorth REAL, EndWorth REAL, StartStats TEXT, EndStats TEXT, "
                "PRIMARY KEY (Season, MakerID))")


def _now(con: sqlite3.Connection, maker_id: int) -> tuple[float, str]:
    """(what the engine is worth, every stat it shows)."""
    stats = {name: round(projects.reading(con, maker_id, key)[0], 1) for key, name in projects.NAMES.items() if projects.reading(con, maker_id, key)}
    return projects.index(con, maker_id), json.dumps(stats)


def started(con: sqlite3.Connection, season: int) -> None:
    """Write down the engines a season starts with. The first time counts."""
    _tables(con)
    works = dict(con.execute("SELECT Value, TeamID FROM Parts_Enum_EngineManufacturers"))
    for maker_id, name, _ in makers(con):
        worth, stats = _now(con, maker_id)
        con.execute("INSERT OR IGNORE INTO F1Mod_EngineYears VALUES (?, ?, ?, ?, ?, NULL, ?, NULL)", (season, maker_id, name, works[maker_id], worth, stats))


def ended(con: sqlite3.Connection, season: int) -> None:
    """Write down the engines a season ends with."""
    _tables(con)
    for maker_id, name, _ in makers(con):
        con.execute("UPDATE F1Mod_EngineYears SET EndWorth = ?, EndStats = ?, Name = ? WHERE Season = ? AND MakerID = ?", (*_now(con, maker_id), name, season, maker_id))


def last_place(con: sqlite3.Connection, seasons: tuple[int, ...], skip: set[int]) -> int | None:
    """The maker that ended every one of these seasons with the worst engine, leaving some makers out."""
    if not _has_table(con, "F1Mod_EngineYears"):
        return None
    last = set()
    for season in seasons:
        rows = con.execute("SELECT EndWorth, MakerID FROM F1Mod_EngineYears WHERE Season = ? AND EndWorth IS NOT NULL ORDER BY EndWorth", (season,)).fetchall()
        last.add(next((m for _, m in rows if m not in skip), None))
    return last.pop() if len(last) == 1 else None


def _places(worth: dict[int, float]) -> dict[int, int]:
    return {m: 1 + sum(o > w + 1e-9 for o in worth.values()) for m, w in worth.items()}


def _scored(con: sqlite3.Connection, season: int) -> dict[int, tuple[int, int]]:
    """{team: (points, wins)} in a season."""
    points = dict(con.execute("SELECT TeamID, Points FROM Races_TeamStandings WHERE SeasonID = ? AND RaceFormula = ?", (season, F1))) if _has_table(con, "Races_TeamStandings") else {}
    wins = dict(con.execute("SELECT TeamID, COUNT(*) FROM Races_Results WHERE Season = ? AND FinishingPos = 1 GROUP BY TeamID", (season,))) if _has_table(con, "Races_Results") else {}
    return {t: (int(points.get(t, 0)), wins.get(t, 0)) for t in {*points, *wins}}


def view(con: sqlite3.Connection, season: int | None = None) -> dict:
    """The report of a season: this one so far, or an earlier one."""
    current = projects._season(con)
    kept = [s for s, in con.execute("SELECT DISTINCT Season FROM F1Mod_EngineYears WHERE EndWorth IS NOT NULL AND Season < ?", (current,))] if _has_table(con, "F1Mod_EngineYears") else []
    seasons = sorted({current, *kept}, reverse=True)
    season = season if season in seasons else current
    live = season == current
    rows = {m: r for m, *r in con.execute("SELECT MakerID, Name, TeamID, StartWorth, EndWorth, StartStats, EndStats FROM F1Mod_EngineYears WHERE Season = ?", (season,))} \
        if _has_table(con, "F1Mod_EngineYears") else {}
    if live:  # as they are now, with a start for those that have one
        works = dict(con.execute("SELECT Value, TeamID FROM Parts_Enum_EngineManufacturers"))
        now = {}
        for m, name, _ in makers(con):
            worth, stats = _now(con, m)
            start = rows.get(m)
            now[m] = [name, works[m], start[2] if start else worth, worth, start[4] if start else stats, stats]
        rows = now
    else:
        rows = {m: r for m, r in rows.items() if r[3] is not None}

    names, colours, player = team_names(con), team_colours(con), con.execute("SELECT TeamID FROM Player").fetchone()[0]
    supplier = dict(con.execute("SELECT TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ?", (season,)))
    supplier |= {r[1]: m for m, r in rows.items()}  # an engine that's on hold now was still theirs then
    scored = _scored(con, season)
    first, last = _places({m: r[2] for m, r in rows.items()}), _places({m: r[3] for m, r in rows.items()})
    everyone = []
    for m, (name, team, start, end, old, new) in rows.items():
        old, new = json.loads(old), json.loads(new)
        teams = [t for t, maker in supplier.items() if maker == m and t in names]
        done = [p for p in projects._rows(con, "ManufacturerID = ? AND Season = ? AND Status = 'done'", (m, season))]
        everyone.append({
            "name": name, "yours": team == player, "colour": colours.get(team, "#888888"), "from": first[m], "place": last[m], "start": round(start, 1), "end": round(end, 1),
            "gain": round(round(end, 1) - round(start, 1), 1), "projects": len(done), "failures": sum(bool(p["Note"]) for p in done), "spent": projects.spent(con, m, season),
            "points": sum(scored.get(t, (0, 0))[0] for t in teams), "wins": sum(scored.get(t, (0, 0))[1] for t in teams),
            "teams": [names[t] for t in sorted(teams, key=lambda t: (t != team, names[t]))],
            "stats": [{"label": k, "start": old.get(k, v), "end": v, "change": round(v - old.get(k, v), 1)} for k, v in new.items()]})
    everyone.sort(key=lambda m: (m["place"], m["name"]))
    raced, to_come = contracts._races(con, season)
    return {"season": season, "seasons": seasons, "live": live, "raced": raced, "total": raced + to_come, "over": not live or bool(raced) and not to_come, "makers": everyone,
            "highlights": _highlights(everyone, raced), "deals": _deals(con, current, names, colours) if live else []}


def _highlights(everyone: list[dict], raced: int) -> list[dict]:
    if not raced or not everyone:
        return []
    found = [("Best engine", everyone[0]["name"], f"{everyone[0]['end']:.1f}")]
    best, worst = max(everyone, key=lambda m: m["gain"]), min(everyone, key=lambda m: m["gain"])
    if best["gain"] > 0:
        found.append(("Most improved", best["name"], f"{best['gain']:+.1f}"))
    if worst["gain"] < best["gain"]:
        found.append(("Least improved" if worst["gain"] >= 0 else "Biggest drop", worst["name"], f"{worst['gain']:+.1f}"))
    unlucky = max(everyone, key=lambda m: m["failures"])
    if unlucky["failures"]:
        found.append(("Most failures", unlucky["name"], str(unlucky["failures"])))
    winner = max(everyone, key=lambda m: m["wins"])
    if winner["wins"]:
        found.append(("Most race wins", winner["name"], str(winner["wins"])))
    return [{"title": t, "name": n, "value": v} for t, n, v in found]


def _deals(con: sqlite3.Connection, season: int, names: dict, colours: dict) -> list[dict]:
    """Who every team races with now, and who with next season as far as anyone knows."""
    from . import supply  # it needs this file too
    engines, works = {m: n for m, n, _ in makers(con)}, contracts._works(con)
    ends = dict(con.execute("SELECT TeamID, LastSeason FROM F1Mod_SupplierDeals WHERE LastSeason >= ?", (season,))) if contracts.in_use(con) else {}
    mine, planned, signed = contracts._player(con), future.view(con), supply.signed(con)
    own = contracts.deal(con)
    if own:
        ends[mine] = own["last"]
    rows = []
    for team in sorted(f1_teams(con), key=lambda t: names[t]):
        maker = contracts._supplier(con, team, season)
        now, until = engines.get(maker, "–"), None
        if team in works:
            after = now
            if team == mine and planned and planned["planned"]["what"] == future.CUSTOMER:
                after = planned["planned"]["supplier"]
        elif team in signed:
            until, after = ends.get(team), engines.get(future.racing(con), "–")
        else:
            until = ends.get(team)
            after = now if until and until > season else None
        rows.append({"team": names[team], "colour": colours.get(team, "#888888"), "yours": team == mine, "now": now, "own": team in works, "until": until, "next": after})
    return rows
