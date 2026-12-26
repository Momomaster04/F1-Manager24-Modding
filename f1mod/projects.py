"""Engine projects: develop one part at a time through the season, under an engine cost cap.

A manufacturer can run one project on its engine, one on its ERS and one on its gearbox. A project costs money, takes
a few races, then goes on the works team's car. Customer teams get it one race later. The player runs the projects of
the manufacturer they are the works team of; the others run their own, by the same rules and under the same cap.

Everything lives in the save, in F1Mod_* tables. Time moves in steps: `advance` works through every race finished since
the last time it ran, in order, so it doesn't matter how many races were played in between.
"""
from __future__ import annotations

import random
import sqlite3

from . import development
from .development import (DEV_STATS, ERAS, FULL_GAIN_BELOW, MAX_GAIN_PER_RUN, NEW_REGS_GAIN_MULTIPLIER, MINOR_GAIN_MULTIPLIER,
                         PERFORMANCE_STATS, _has_table, _setting, _stat, _to_shown, catch_up_multiplier, ensure_tables, era_for, get_traits, makers)
from .edits import SCORE_LIMIT, STAT_NAMES, _check, _money, score_per_point
from .queries import game_date

PARTS = {0: "Engine", 1: "ERS", 2: "Gearbox"}
# How hard to push: (label, races it takes, engine cost, size of the gain, chance it goes wrong)
PUSHES = {
    "safe": ("Safe", 3, 5_000_000, 0.7, 0.0),
    "normal": ("Normal", 4, 10_000_000, 1.2, 0.10),
    "aggressive": ("Aggressive", 5, 18_000_000, 2.2, 0.35),
}
SMALL_PART_COST = 0.5  # an ERS or gearbox project costs this share of an engine one
DURABILITY_LOSS = (40, 120)  # score an engine project that goes wrong costs the ERS or gearbox
CANCEL_REFUND = 0.5  # once a race has gone by; before that it's all of it
REAL_CAP = ((2026, 130_000_000), (0, 95_000_000))  # the real one for engine makers, from each season on
CAP_LIMITS = (0, 500_000_000)
ENGINE_PAYMENT = 0  # Finance_Enum_TransactionType: EnginePurchase, shown under Powertrain in the game's finances
START, CANCEL, ERA, CAP = "start", "cancel", "era", "cap"  # the kinds of choice the player can make


def _tables(con: sqlite3.Connection) -> None:
    ensure_tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineProjects (ProjectID INTEGER PRIMARY KEY, ManufacturerID INTEGER, PartType INTEGER, "
                "PartStat INTEGER, Push TEXT, Cost INTEGER, Season INTEGER, StartDay INTEGER, Races INTEGER, Seed INTEGER, Status TEXT, "
                "EndDay INTEGER, Before REAL, After REAL, Note TEXT)")


def _set(con: sqlite3.Connection, key: str, value) -> None:
    con.execute("INSERT OR REPLACE INTO F1Mod_Settings VALUES (?, ?)", (key, str(value)))


def _today(con: sqlite3.Connection) -> int:
    return con.execute("SELECT Day FROM Player_State").fetchone()[0]


def is_on(con: sqlite3.Connection) -> bool:
    """Projects only run in careers where the player has used them."""
    return _setting(con, "EngineProjects") == "1"


def cap(con: sqlite3.Connection, season: int | None = None) -> int:
    """The engine cost cap: the player's own, or the real one for that season."""
    chosen = _setting(con, "EngineCostCap")
    season = season or game_date(_today(con)).year
    return int(chosen) if chosen else next(value for start, value in REAL_CAP if season >= start)


def refund(con: sqlite3.Connection, project: dict) -> int:
    return project["Cost"] if not races_done(con, project, _today(con)) else int(project["Cost"] * CANCEL_REFUND)


def player_maker(con: sqlite3.Connection) -> int | None:
    """The manufacturer the player is the works team of. A customer team has no say in its engine."""
    row = con.execute("SELECT m.Value FROM Parts_Enum_EngineManufacturers m JOIN Player p ON p.TeamID = m.TeamID ORDER BY m.Value").fetchone()
    return row[0] if row else None


def cost(part_type: int, push: str) -> int:
    return int(PUSHES[push][2] * (1 if part_type == 0 else SMALL_PART_COST))


def spent(con: sqlite3.Connection, maker_id: int, season: int) -> int:
    """What a manufacturer has put into projects started in a season. Refunds are already taken off."""
    if not _has_table(con, "F1Mod_EngineProjects"):
        return 0
    return con.execute("SELECT COALESCE(SUM(Cost), 0) FROM F1Mod_EngineProjects WHERE ManufacturerID = ? AND Season = ?", (maker_id, season)).fetchone()[0]


def _rows(con: sqlite3.Connection, where: str = "1", values: tuple = ()) -> list[dict]:
    if not _has_table(con, "F1Mod_EngineProjects"):
        return []
    found = con.execute(f"SELECT * FROM F1Mod_EngineProjects WHERE {where} ORDER BY ProjectID", values)
    names = [c[0] for c in found.description]
    return [dict(zip(names, r)) for r in found.fetchall()]


def races_done(con: sqlite3.Connection, project: dict, until: int) -> int:
    count = con.execute("SELECT COUNT(*) FROM Races WHERE State = 2 AND Day > ? AND Day <= ?", (project["StartDay"], until)).fetchone()[0]
    return min(count, project["Races"])


# ---- how much a project gains ----

def _mean_gain(con: sqlite3.Connection, maker_id: int, part_type: int, stat: int, push: str, era: str) -> tuple[float, float]:
    """(average gain in score, how much luck moves it) for a project under an era."""
    traits = get_traits(con)[maker_id]
    score = _stat(con, dict((m, d) for m, _, d in makers(con))[maker_id][part_type], stat)[1]
    room = max(0.0, min(1.0, (SCORE_LIMIT[1] - score) / (SCORE_LIMIT[1] - FULL_GAIN_BELOW)))
    gain = MAX_GAIN_PER_RUN * traits["RnD"] / 10 * PUSHES[push][3] * room
    if (part_type, stat) in PERFORMANCE_STATS:
        if era == "freeze":
            gain = 0.0
        elif era == "catchup":
            gain *= catch_up_multiplier(development._field_best(con)[(part_type, stat)] - score)
    if era == "newregs":
        gain *= NEW_REGS_GAIN_MULTIPLIER
    elif era == "minor":
        gain *= MINOR_GAIN_MULTIPLIER
    return gain, (11 - traits["Consistency"]) * 0.06


def expected(con: sqlite3.Connection, maker_id: int, part_type: int, stat: int, push: str, era: str) -> list[float]:
    """The likely gain, from a poor result to a good one, in the points the game shows."""
    gain, luck = _mean_gain(con, maker_id, part_type, stat, push, era)
    shown, score = _stat(con, dict((m, d) for m, _, d in makers(con))[maker_id][part_type], stat)
    return [round(_to_shown(part_type, stat, shown, score, score + gain * max(0.0, 1 + side * 1.3 * luck)) - shown, 1) for side in (-1, 1)]


def blocked(con: sqlite3.Connection, maker_id: int, part_type: int, stat: int, era: str) -> str:
    """Why a stat can't be worked on, or an empty string."""
    if era == "freeze" and (part_type, stat) in PERFORMANCE_STATS:
        return "Frozen this season"
    current = _stat(con, dict((m, d) for m, _, d in makers(con))[maker_id][part_type], stat)
    if current is None:
        return "Not on this engine"
    return "At its maximum" if SCORE_LIMIT[1] - current[1] < 0.1 * score_per_point(part_type, stat) else ""


# ---- the player's choices ----

def _start(con: sqlite3.Connection, maker_id: int, part_type: int, stat: int, push: str, day: int, seed: int) -> dict:
    if (part_type, stat) not in DEV_STATS or push not in PUSHES:
        raise ValueError("that isn't a part you can develop")
    season = game_date(day).year
    reason = blocked(con, maker_id, part_type, stat, era_for(con, season))
    if reason:
        raise ValueError(f"{STAT_NAMES[(part_type, stat)]} can't be developed: {reason.lower()}")
    if _rows(con, "ManufacturerID = ? AND PartType = ? AND Status = 'running'", (maker_id, part_type)):
        raise ValueError(f"there's already {'an ERS' if part_type == 1 else 'an engine' if part_type == 0 else 'a gearbox'} project running")
    price, left = cost(part_type, push), cap(con, season) - spent(con, maker_id, season)
    if price > left:
        raise ValueError(f"that costs {_money(price)}, but only {_money(max(0, left))} is left under the engine cost cap")
    con.execute("INSERT INTO F1Mod_EngineProjects (ManufacturerID, PartType, PartStat, Push, Cost, Season, StartDay, Races, Seed, Status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running')", (maker_id, part_type, stat, push, price, season, day, PUSHES[push][1], seed))
    return _rows(con, "ProjectID = last_insert_rowid()")[0]


def _pay(con: sqlite3.Connection, amount: int) -> list[str]:
    """Take money from the player's team (or give it back), as one engine payment in the game's finances."""
    if not amount:
        return []
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    con.execute("UPDATE Finance_TeamBalance SET Balance = Balance - ? WHERE TeamID = ?", (amount, team))
    con.execute("INSERT INTO Finance_Transactions (TeamID, Day, Value, TransactionType, Reference, AffectsCostCap) VALUES (?, ?, ?, ?, -1, 0)",
                (team, _today(con), -amount, ENGINE_PAYMENT))
    return [f"Engine projects: {_money(abs(amount))} {'paid by' if amount > 0 else 'returned to'} your team"]


def _name(project: dict) -> str:
    return f"{STAT_NAMES[(project['PartType'], project['PartStat'])]} ({PUSHES[project['Push']][0].lower()})"


def apply_choices(con: sqlite3.Connection, choices: list[dict]) -> tuple[list[str], list[str]]:
    """Carry out what the player chose, in order. Returns (what was done, what couldn't be and why)."""
    _tables(con)
    if not is_on(con):
        _set(con, "EngineProjects", 1)
        _set(con, "EngineProjectsDay", min([c.get("day", _today(con)) for c in choices] + [_today(con)]))
    mine, done, problems, bill = player_maker(con), [], [], 0
    for c in choices:
        try:
            if c["kind"] == START:
                if mine is None:
                    raise ValueError("only a works team can develop its engine")
                project = _start(con, mine, c["part"], c["stat"], c["push"], min(c["day"], _today(con)), c["seed"])
                bill += project["Cost"]
                done.append(f"Started: {_name(project)}, {project['Races']} races, {_money(project['Cost'])}")
            elif c["kind"] == CANCEL:
                found = _rows(con, "ProjectID = ? AND ManufacturerID = ? AND Status = 'running'", (c["project"], mine))
                if not found:
                    raise ValueError("that project isn't running any more")
                back = refund(con, found[0])
                con.execute("UPDATE F1Mod_EngineProjects SET Status = 'cancelled', Cost = Cost - ?, EndDay = ? WHERE ProjectID = ?", (back, _today(con), c["project"]))
                bill -= back
                done.append(f"Cancelled: {_name(found[0])}, {_money(back)} back")
            elif c["kind"] == ERA:
                if c["era"] == "newregs" and c["season"] <= game_date(_today(con)).year:
                    raise ValueError("an overhaul can only start with a new season")
                done += development.set_era(con, c["season"], c["era"])
            elif c["kind"] == CAP:
                _check("The engine cost cap", c["value"], *CAP_LIMITS)
                if int(c["value"]) != cap(con):
                    done.append(f"Engine cost cap: {_money(cap(con))} → {_money(int(c['value']))}")
                    _set(con, "EngineCostCap", int(c["value"]))
            else:
                raise ValueError("unknown choice")
        except (ValueError, KeyError, TypeError) as e:
            problems.append(str(e))
    return done + _pay(con, bill), problems


def turn_off(con: sqlite3.Connection) -> list[str]:
    """Stop every project. The engines keep what they've gained; the player gets back what running projects cost."""
    if not is_on(con):
        return []
    mine = player_maker(con)
    running = _rows(con, "Status = 'running'")
    back = sum(p["Cost"] for p in running if p["ManufacturerID"] == mine)
    con.execute("UPDATE F1Mod_EngineProjects SET Status = 'cancelled', Cost = 0, EndDay = ? WHERE Status = 'running'", (_today(con),))
    _set(con, "EngineProjects", 0)
    _set(con, "EngineRivalsStarted", "")
    return [f"Engine projects are off. {len(running)} running project{'s' if len(running) != 1 else ''} stopped."] + _pay(con, -back)


def _era(era: str) -> str:
    return "Overhaul" if era == "newregs" else ERAS[era][0]


def _plain(key: tuple[int, int]) -> str:
    return {(0, 14): "thermal resistance", (1, 15): "ERS durability"}.get(key) or STAT_NAMES[key].lower()  # the game's own words


def describe(choice: dict) -> str:
    """A waiting choice in a few words."""
    if choice["kind"] == START:
        return f"Start {_plain((choice['part'], choice['stat']))}, {PUSHES[choice['push']][0].lower()}, {_money(cost(choice['part'], choice['push']))}"
    if choice["kind"] == CANCEL:
        return "Cancel a project"
    if choice["kind"] == ERA:
        return f"{choice['season']} rules: {_era(choice['era']).lower() if choice['era'] else 'carry on'}"
    return f"Cost cap: {_money(choice['value'])}"


def read_choice(con: sqlite3.Connection, raw: dict, seed: int) -> dict:
    """A choice sent by the page in the game, checked and tidied. Raises ValueError if it makes no sense."""
    def whole(key: str) -> int:
        if type(raw.get(key)) is not int:
            raise ValueError(f"{key} is missing")
        return raw[key]

    kind = raw.get("kind")
    if kind == START:
        choice = {"part": whole("part"), "stat": whole("stat"), "push": raw.get("push"), "seed": seed}
        if (choice["part"], choice["stat"]) not in DEV_STATS or choice["push"] not in PUSHES:
            raise ValueError("that isn't a part you can develop")
    elif kind == CANCEL:
        choice = {"project": whole("project")}
    elif kind == ERA:
        choice = {"season": whole("season"), "era": raw.get("era")}
        if choice["era"] is not None and choice["era"] not in ERAS:
            raise ValueError("unknown engine rules")
    elif kind == CAP:
        choice = {"value": whole("value")}
    else:
        raise ValueError("unknown choice")
    choice = {"kind": kind, "day": _today(con), **choice}
    return {**choice, "label": describe(choice)}


# ---- time passing ----

def _steps(con: sqlite3.Connection) -> list[int]:
    """The race days not worked through yet."""
    last = int(_setting(con, "EngineProjectsDay") or _today(con))
    return [d for d, in con.execute("SELECT Day FROM Races WHERE State = 2 AND Day > ? AND Day <= ? ORDER BY Day", (last, _today(con)))]


def due(con: sqlite3.Connection) -> bool:
    """Whether `advance` has anything to do."""
    return is_on(con) and (bool(_steps(con)) or development.reset_due(con) or not _setting(con, "EngineRivalsStarted"))


def _finish(con: sqlite3.Connection, project: dict, era: str, day: int) -> list[dict]:
    """Work out a finished project's result: the changes for the development log."""
    part_type, stat, maker_id = project["PartType"], project["PartStat"], project["ManufacturerID"]
    masters = dict((m, d) for m, _, d in makers(con))[maker_id]
    rng = random.Random(project["Seed"])
    gain, luck = _mean_gain(con, maker_id, part_type, stat, project["Push"], era)
    gain *= max(0.0, rng.gauss(1.0, luck))
    wrong = rng.random() < PUSHES[project["Push"]][4]
    shown, score = _stat(con, masters[part_type], stat)
    note, extra = "", []
    if wrong and part_type != 0:
        gain, note = 0.0, "didn't work"
    after = _to_shown(part_type, stat, shown, score, score + gain)
    if wrong and part_type == 0:
        hit, hit_stat = rng.choice(development.DURABILITY_STATS)
        before, hit_score = _stat(con, masters[hit], hit_stat)
        worse = _to_shown(hit, hit_stat, before, hit_score, hit_score - rng.uniform(*DURABILITY_LOSS))
        if worse != before:
            note = f"cost {STAT_NAMES[(hit, hit_stat)]}"
            extra.append({"part_type": hit, "stat": hit_stat, "label": STAT_NAMES[(hit, hit_stat)], "before": before, "after": worse, "note": f"cost of {STAT_NAMES[(part_type, stat)]}"})
    con.execute("UPDATE F1Mod_EngineProjects SET Status = 'done', EndDay = ?, Before = ?, After = ?, Note = ? WHERE ProjectID = ?",
                (day, shown, after, note, project["ProjectID"]))
    return [{"part_type": part_type, "stat": stat, "label": STAT_NAMES[(part_type, stat)], "before": shown, "after": after, "note": note}, *extra]


def _rival_starts(con: sqlite3.Connection, maker_id: int, day: int, rng: random.Random) -> None:
    """A rival starts a project on every free part it can afford, spreading its money over the season."""
    traits, season = get_traits(con)[maker_id], game_date(day).year
    era = era_for(con, season)
    done, total = con.execute("SELECT SUM(Day <= ?), COUNT(*) FROM Races WHERE SeasonID = ?", (day, season)).fetchone()
    budget = cap(con, season) * (0.5 + 0.05 * traits["Budget"])
    allowed = budget * min(1.0, ((done or 0) / total if total else 0) + 0.3)
    busy = {p["PartType"] for p in _rows(con, "ManufacturerID = ? AND Status = 'running'", (maker_id,))}
    for part_type in PARTS:
        choices = [s for p, s in DEV_STATS if p == part_type and not blocked(con, maker_id, p, s, era)]
        if part_type in busy or not choices:
            continue
        design = dict((m, d) for m, _, d in makers(con))[maker_id][part_type]
        stat = rng.choices(choices, [SCORE_LIMIT[1] - _stat(con, design, s)[1] for s in choices])[0]  # mostly what it's worst at
        push = rng.choices(list(PUSHES), [11 - traits["Risk"], 8, traits["Risk"]])[0]
        for option in dict.fromkeys((push, "normal", "safe")):
            if spent(con, maker_id, season) + cost(part_type, option) <= allowed:
                _start(con, maker_id, part_type, stat, option, day, rng.randrange(2**31))
                break


def advance(con: sqlite3.Connection, seed: int) -> list[dict]:
    """Work through every race since last time: upgrades arrive, projects finish and rivals start new ones."""
    if not is_on(con):
        return []
    _tables(con)
    rng, mine, groups, arrived, bill = random.Random(seed), player_maker(con), [], {}, 0
    names = {m: n for m, n, _ in makers(con)}
    if development.reset_due(con):
        for p in _rows(con, "Status = 'running'"):  # work on the old engine is worth nothing now
            con.execute("UPDATE F1Mod_EngineProjects SET Status = 'cancelled', Cost = 0, EndDay = ? WHERE ProjectID = ?", (_today(con), p["ProjectID"]))
            bill -= p["Cost"] if p["ManufacturerID"] == mine else 0
        groups += development.apply_reset(con, rng.randrange(2**31))
        _set(con, "EngineRivalsStarted", "")
    first = not _setting(con, "EngineRivalsStarted")
    start = int(_setting(con, "EngineProjectsDay") or _today(con))
    for day in ([start] if first else []) + _steps(con):
        era = era_for(con, game_date(day).year)
        if day > start or not first:
            for maker_id, name, masters in makers(con):  # customers get what their supplier had before this race
                for team_id, team in development._customers(con, maker_id):
                    if development._copy_to_customer(con, masters, team_id):
                        arrived[team] = name
        for p in _rows(con, "Status = 'running'"):
            maker_id = p["ManufacturerID"]
            if era == "freeze" and (p["PartType"], p["PartStat"]) in PERFORMANCE_STATS:
                con.execute("UPDATE F1Mod_EngineProjects SET Status = 'cancelled', Cost = 0, EndDay = ?, Note = 'stopped by the freeze' WHERE ProjectID = ?", (day, p["ProjectID"]))
                bill -= p["Cost"] if maker_id == mine else 0
                groups.append({"heading": names[maker_id], "changes": [f"{_name(p)} stopped by the engine freeze, money returned"]})
            elif races_done(con, p, day) >= p["Races"]:
                changes = _finish(con, p, era, day)
                groups += development._apply_plan(con, [{"maker_id": maker_id, "name": names[maker_id], "changes": changes}], day)
        for maker_id in names:
            if maker_id != mine:
                _rival_starts(con, maker_id, day, rng)
    _set(con, "EngineRivalsStarted", 1)
    _set(con, "EngineProjectsDay", max([start, *_steps(con)]))
    if arrived:
        groups.append({"heading": "Customer teams", "changes": [f"{team} now has {name}'s latest engine" for team, name in arrived.items()]})
    paid = _pay(con, bill)
    return groups + ([{"heading": "Money", "changes": paid}] if paid else [])


# ---- what the pages show ----

def view(con: sqlite3.Connection) -> dict:
    today, season = _today(con), con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    mine, era = player_maker(con), era_for(con, season)
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    balance = con.execute("SELECT Balance FROM Finance_TeamBalance WHERE TeamID = ?", (team,)).fetchone()
    parts = []
    for part_type, label in PARTS.items() if mine is not None else ():
        running = _rows(con, "ManufacturerID = ? AND PartType = ? AND Status = 'running'", (mine, part_type))
        stats = []
        for p, s in DEV_STATS:
            if p != part_type:
                continue
            why = blocked(con, mine, p, s, era)
            current = _stat(con, dict((m, d) for m, _, d in makers(con))[mine][p], s)
            stats.append({"stat": s, "key": STAT_NAMES[(p, s)], "value": round(current[0], 1) if current else None, "blocked": why,
                          "gain": {} if why else {push: expected(con, mine, p, s, push, era) for push in PUSHES}})
        project = None
        if running:
            p = running[0]
            done = races_done(con, p, today)
            project = {"id": p["ProjectID"], "stat": p["PartStat"], "push": PUSHES[p["Push"]][0], "done": done, "needed": p["Races"], "cost": p["Cost"],
                       "refund": refund(con, p), "ready": done >= p["Races"]}
        parts.append({"part": part_type, "label": label, "stats": stats, "project": project, "cost": {push: cost(part_type, push) for push in PUSHES}})
    everyone = []
    for maker_id, name, _ in makers(con):
        rows = _rows(con, "ManufacturerID = ?", (maker_id,))
        finished = sorted((p for p in rows if p["Status"] == "done"), key=lambda p: (p["EndDay"], p["ProjectID"]))[-3:][::-1]
        everyone.append({"name": name, "yours": maker_id == mine, "spent": spent(con, maker_id, season),
                         "running": [STAT_NAMES[(p["PartType"], p["PartStat"])] for p in rows if p["Status"] == "running"],
                         "latest": [{"key": STAT_NAMES[(p["PartType"], p["PartStat"])], "change": round(p["After"] - p["Before"], 1), "note": p["Note"] or "",
                                     "date": f"{game_date(p['EndDay']):%d %b}".lstrip("0")} for p in finished]})
    rules = [{"season": r["season"], "era": None if r["era_secret"] else r["era"], "label": "Secret" if r["era_secret"] else _era(r["era"]),
              "set": bool(r["set"]), "current": r["season"] == season} for r in development.timeline(con)[:6]]
    return {"on": is_on(con), "season": season, "cap": cap(con), "cap_real": not _setting(con, "EngineCostCap"), "cap_next": cap(con, season + 1), "cap_limits": CAP_LIMITS, "balance": balance[0] if balance else None, "parts": parts, "everyone": everyone,
            "pushes": [{"key": k, "label": v[0], "races": v[1], "risk": round(v[4] * 100)} for k, v in PUSHES.items()],
            "rules": rules, "eras": [{"key": k, "label": _era(k), "help": ERAS[k][1]} for k in ("freeze", "minor", "development", "catchup", "newregs")]}
