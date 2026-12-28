"""Engine projects: develop one part at a time through the season, under an engine cost cap.

There are three engines to work on, and they can be worked on at the same time with the same money:
  now   this season's engine. The gain goes on the car when the project finishes; customer teams get it a race later.
  next  next season's engine. It gains more, but only arrives when the season changes.
  regs  the all-new engine for an overhaul that has been announced. The research decides where it starts.
Each of them can have one project on the engine, one on the ERS and one on the gearbox. The player runs the projects of
the manufacturer they are the works team of; the others run their own, by the same rules and under the same cap.

How well it goes depends on the works team's facilities and technical chief and on the manufacturer's expertise (see
`workshop`). They also give everyone a start on a new engine, without any projects. But a new engine can be taken in the
wrong direction: the research looks fine, and is worth much less than it seems until someone notices.

How many performance upgrades a manufacturer gets in a season depends on how far its engine is behind the best one,
like Formula 1's ADUO rules. What can be worked on follows the calendar in `rules`.

Projects also use hours on the test bench, and those depend on the engine being tested, as in the real rules. For the two
years before an overhaul the new engine gets a huge allowance and any number of designs, under a lower cost cap. An engine
that's already racing gets few hours and few upgrades, under a higher cap.

The game has no power stat for the ERS, only durability, so electric power is a rating of our own: when it moves, it
moves the engine's power and fuel efficiency in the game with it.

Everything lives in the save, in F1Mod_* tables. Time moves in steps: `advance` works through every race finished since
the last time it ran, in order, so it doesn't matter how many races were played in between.
"""
from __future__ import annotations

import random
import sqlite3

from . import carrules, contracts, development, future, lineup, movers, preseason, programme, report, rules, schedule, supply, workshop
from .development import DEV_STATS, DURABILITY_STATS, FULL_GAIN_BELOW, MAX_GAIN_PER_RUN, PERFORMANCE_STATS, _has_table, _setting, _stat, _to_shown, builders, ensure_tables, get_traits, makers
from .edits import SCORE_LIMIT, STAT_NAMES, _check, _money, match_editor, score_per_point
from .queries import game_date, team_names

PARTS = {0: "Engine", 1: "ERS", 2: "Gearbox"}
POWER, FUEL, THERMAL, ERS_LIFE, GEARBOX_LIFE = DEV_STATS
ELECTRIC = (1, 90)  # our own stat; the game's go up to 15
STATS = [POWER, FUEL, THERMAL, ELECTRIC, ERS_LIFE, GEARBOX_LIFE]
PERFORMANCE = [*PERFORMANCE_STATS, ELECTRIC]
NAMES = {**STAT_NAMES, THERMAL: "Thermal resistance", ELECTRIC: "Electric power"}  # the game's own words
ELECTRIC_START = 500  # score, shown as 50 out of 100
ELECTRIC_TO = {POWER: 0.6, FUEL: 0.4}  # how much of a move in electric power reaches the engine's own stats
# How hard to push: (label, races it takes, usual engine cost, size of the gain, chance it goes wrong)
PUSHES = {
    "safe": ("Safe", 3, programme.PRICES["safe"][1], 0.7, 0.0),
    "normal": ("Normal", 4, programme.PRICES["normal"][1], 1.2, 0.10),
    "aggressive": ("Aggressive", 5, programme.PRICES["aggressive"][1], 2.2, 0.35),
}
SMALL_PART_COST = 0.5  # an ERS or gearbox project costs this share of an engine one
SIDE_LOSS = (40, 120)  # score that a project going the wrong way costs another stat
CANCEL_REFUND = 0.5  # once a race has gone by; before that it's all of it
REAL_CAP = ((2026, 130_000_000), (0, 95_000_000))  # the real one for engine makers, from each season on
BUILD_UP, BUILD_UP_CAP = 2, 95_000_000  # the years before an overhaul when everyone builds the new engine, and the cap in them
# Hours on the test bench in a season, for the engine and for the ERS. From the FIA's 2026 Power Unit Sporting Regulations
# (issue 7, article 3.7 of the testing appendix): 300 and 200 in 2022, 5400 and 3400 over 2023 to 2025, 700 and 500 in 2026, then 400
EARLY_HOURS, BUILD_UP_HOURS, FIRST_YEAR_HOURS, HOURS = (300, 200), (1800, 1130), (700, 500), (400, 400)
BEHIND_HOURS = 1.3  # more engine hours for a manufacturer far enough behind to get extra upgrades
PROJECT_HOURS = {"safe": 60, "normal": 100, "aggressive": 160}  # ours; a gearbox takes half, out of the engine's hours
CAP_LIMITS = (0, 500_000_000)

NOW, NEXT, REGS = "now", "next", "regs"
NEXT_GAIN, REGS_GAIN = 1.3, 1.6  # waiting for a new season pays off
FOCUS_GAIN, FIRST_YEAR_GAIN = 1.5, 1.5  # minor changes to an area, and the first season of a new engine
RESEARCH_FULL = 600  # score of research after which there's nothing left to find for a new engine
FOCUS_STATS = {"power": {POWER}, "ers": {ELECTRIC, ERS_LIFE}, "fuel": {FUEL}, "reliability": {ERS_LIFE, GEARBOX_LIFE}}
# An overhaul: how much of the old order survives, how strongly luck and R&D count, and how strongly research does. A new
# engine's reliability is always the biggest worry. What the rules are about comes next, and an ERS overhaul changes power too
OVERHAUL = {"huge": (0.0, 2.4, 1.2), "big": (0.1, 1.9, 1.0), "medium": (0.75, 0.4, 0.4)}
RELIABILITY = {THERMAL, ERS_LIFE, GEARBOX_LIFE}
OVERHAUL_BIG = {"power": {POWER}, "ers": {ELECTRIC, POWER}, "fuel": {FUEL}, "reliability": set()}
RELIABILITY_WORTH = 0.12  # a rival looks after reliability more than INDEX alone would tell it to
FIRST_ENGINE_WEAR = (80, 180)  # score a maker's very first engine loses on heat and durability
ELECTRIC_LUCK = 1.4  # everyone starts level on electric power, so it takes more to tell them apart
OVERHAUL_LUCK, OVERHAUL_RND, OVERHAUL_WEAR = 110, 20, (50, 130)

SKILL = (0.3, 0.8)  # the share of the full gain without any ability, and what full ability adds
HEAD_START = 0.4  # share of a new engine that full ability finds by itself, without projects
WRONG_WAY = (0.45, 0.35)  # chance that research on a new engine starts in the wrong direction, and how much of that ability takes away
WRONG_WORTH = 0.4  # what research in the wrong direction is really worth
NOTICED = (0.25, 0.5)  # chance of noticing after each project, and what the best test centre adds
FAIL_SCALE = (1.3, 0.6)  # how the chance of failure goes from no test centre to the best one
LEARNED = 60  # expertise from a normal project; failures teach too
WINTER_LIFT = 200  # score that full expertise gives next season's engine by itself, on a stat with everything still to gain
# What suffers when a project on this season's engine goes the wrong way
SIDE_EFFECTS = {POWER: (THERMAL, ERS_LIFE, GEARBOX_LIFE), FUEL: (POWER,), THERMAL: (POWER, FUEL), ELECTRIC: (ERS_LIFE,)}

# Upgrades: what an engine is worth, and how many upgrades a season that gives
INDEX = {POWER: 0.5, FUEL: 0.25, THERMAL: 0.15, ERS_LIFE: 0.05, GEARBOX_LIFE: 0.05}
UPGRADES = ((0.04, 5), (0.02, 4), (0.0, 3))  # (share behind the best engine, upgrades)
CHECK_AFTER = (6, 12, 18)  # races, as in 2026
START, CANCEL, REDIRECT, RULE, ANNOUNCE, CAP = "start", "cancel", "redirect", "rule", "announce", "cap"  # the kinds of choice the player can make
PROGRAMME, STOP, NAME, PRICES = "programme", "stop", "name", "prices"  # about their own engine, see programme.py
DEAL, LEAVE = "deal", "leave"  # with the team's engine supplier, see contracts.py
SUPPLY, MOVE = "supply", "move"  # selling their engine (supply.py), and the FIA's say in who may join (movers.py)
CARS, BALLOT = "cars", "ballot"  # next season's car rules and what the teams vote on, see carrules.py
CALENDAR = "calendar"  # the order of the races, see schedule.py
TEST = "test"  # who drives in the preseason test and what for, see preseason.py
FUTURE = "future"  # what happens with their own engine next season, see future.py


# ---- storage ----

def _tables(con: sqlite3.Connection) -> None:
    ensure_tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineProjects (ProjectID INTEGER PRIMARY KEY, ManufacturerID INTEGER, PartType INTEGER, "
                "PartStat INTEGER, Push TEXT, Cost INTEGER, Season INTEGER, StartDay INTEGER, Races INTEGER, Seed INTEGER, Status TEXT, "
                "EndDay INTEGER, Before REAL, After REAL, Note TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_ProjectTargets (ProjectID INTEGER PRIMARY KEY, Target TEXT, Season INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineResearch (Season INTEGER, ManufacturerID INTEGER, PartType INTEGER, PartStat INTEGER, "
                "Points REAL, PRIMARY KEY (Season, ManufacturerID, PartType, PartStat))")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineDirections (Season INTEGER, ManufacturerID INTEGER, PartType INTEGER, PartStat INTEGER, "
                "Wrong INTEGER, Known INTEGER, PRIMARY KEY (Season, ManufacturerID, PartType, PartStat))")
    workshop.make_tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_ElectricPower (ManufacturerID INTEGER PRIMARY KEY, Score REAL)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineUpgrades (Season INTEGER, ManufacturerID INTEGER, Upgrades INTEGER, PRIMARY KEY (Season, ManufacturerID))")


def _set(con: sqlite3.Connection, key: str, value) -> None:
    con.execute("INSERT OR REPLACE INTO F1Mod_Settings VALUES (?, ?)", (key, str(value)))


def _today(con: sqlite3.Connection) -> int:
    return con.execute("SELECT Day FROM Player_State").fetchone()[0]


def _season(con: sqlite3.Connection) -> int:
    return con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]


def is_on(con: sqlite3.Connection) -> bool:
    return _setting(con, "EngineProjects") == "1"


def starts_itself(con: sqlite3.Connection) -> bool:
    """Careers that haven't reached 2026 yet follow the calendar without being asked. Later ones wait for a first choice."""
    return _setting(con, "EngineProjects") is None and _season(con) < rules.FIRST_OVERHAUL


def turn_on(con: sqlite3.Connection, day: int | None = None) -> None:
    _tables(con)
    if not is_on(con):
        if _setting(con, "EngineProjects") is None:  # the first time this career is seen
            lineup.plan(con)
        _set(con, "EngineProjects", 1)
        _set(con, "EngineProjectsDay", min(day or _today(con), _today(con)))
        _set(con, "EngineSeason", _season(con))
        _set(con, "EngineRivalsStarted", "")
        match_editor(con)


def cap(con: sqlite3.Connection, season: int | None = None) -> int:
    """The engine cost cap: the player's own, or the real one for that season. It's lower while a new engine is being built."""
    chosen = _setting(con, "EngineCostCap")
    season = season or game_date(_today(con)).year
    if not chosen and building_up(con, season):
        return BUILD_UP_CAP
    return int(chosen) if chosen else next(value for start, value in REAL_CAP if season >= start)


def player_maker(con: sqlite3.Connection) -> int | None:
    """The manufacturer the player is the works team of, or the engine they're building. A customer team has no say in its engine."""
    row = con.execute("SELECT m.Value FROM Parts_Enum_EngineManufacturers m JOIN Player p ON p.TeamID = m.TeamID ORDER BY m.Value").fetchone()
    return row[0] if row else programme.player_builder(con)


def cost(con: sqlite3.Connection, part_type: int, push: str) -> int:
    return int(programme.price(con, push) * (1 if part_type == 0 else SMALL_PART_COST))


def building_up(con: sqlite3.Connection, season: int) -> bool:
    """Whether an overhaul is close enough for the new engine to get its big allowance."""
    overhaul = rules.next_overhaul(con, season)
    return overhaul is not None and overhaul - season <= BUILD_UP


def project_hours(part_type: int, push: str) -> int:
    return PROJECT_HOURS[push] // (2 if part_type == 2 else 1)


def hours(con: sqlite3.Connection, maker_id: int, season: int, target: str, part_type: int) -> tuple[int, int]:
    """(used, allowed) test bench hours in a season. A new engine has its own, and so does the ERS."""
    new, ers = target == REGS, part_type == 1
    used = 0.0
    for p in _rows(con, "ManufacturerID = ? AND Season = ?", (maker_id, season)):
        if (p["Target"] == REGS) == new and (p["PartType"] == 1) == ers:
            share = races_done(con, p, p["EndDay"]) / p["Races"] if p["Status"] == "cancelled" else 1  # unused hours come back
            used += project_hours(p["PartType"], p["Push"]) * share
    if new:
        allowed = (BUILD_UP_HOURS if building_up(con, season) else EARLY_HOURS)[ers]
    else:
        name = rules.rule(con, season)[0]
        allowed = (FIRST_YEAR_HOURS if name == rules.OVERHAUL else HOURS)[ers]
        if not ers and upgrades(con, maker_id, season)[1] > UPGRADES[-1][1] + (name == rules.MINOR):
            allowed = round(allowed * BEHIND_HOURS)
    return round(used), allowed


def _rows(con: sqlite3.Connection, where: str = "1", values: tuple = ()) -> list[dict]:
    if not _has_table(con, "F1Mod_EngineProjects"):
        return []
    found = con.execute(f"SELECT * FROM F1Mod_EngineProjects WHERE {where} ORDER BY ProjectID", values)
    names = [c[0] for c in found.description]
    targets = {p: (t, s) for p, t, s in con.execute("SELECT * FROM F1Mod_ProjectTargets")} if _has_table(con, "F1Mod_ProjectTargets") else {}
    rows = [dict(zip(names, r)) for r in found.fetchall()]
    for r in rows:
        r["Target"], r["For"] = targets.get(r["ProjectID"], (NOW, r["Season"]))
        r["Key"] = (r["PartType"], r["PartStat"])
    return rows


def spent(con: sqlite3.Connection, maker_id: int, season: int) -> int:
    """What a manufacturer has put into projects started in a season. Refunds are already taken off."""
    return sum(p["Cost"] for p in _rows(con, "ManufacturerID = ? AND Season = ?", (maker_id, season)))


def races_done(con: sqlite3.Connection, project: dict, until: int) -> int:
    count = con.execute("SELECT COUNT(*) FROM Races WHERE State = 2 AND Day > ? AND Day <= ?", (project["StartDay"], until)).fetchone()[0]
    return min(count, project["Races"])


def refund(con: sqlite3.Connection, project: dict) -> int:
    return project["Cost"] if not races_done(con, project, _today(con)) else int(project["Cost"] * CANCEL_REFUND)


def _stop(con: sqlite3.Connection, project: dict, back: int, day: int, note: str | None = None) -> None:
    con.execute("UPDATE F1Mod_EngineProjects SET Status = 'cancelled', Cost = Cost - ?, EndDay = ?, Note = ? WHERE ProjectID = ?", (back, day, note, project["ProjectID"]))


# ---- the engines ----

def _design(con: sqlite3.Connection, maker_id: int, part_type: int) -> int | None:
    """A maker's own design, or None if it's still building its first engine."""
    return dict((m, d) for m, _, d in makers(con)).get(maker_id, {}).get(part_type)


def electric(con: sqlite3.Connection, maker_id: int) -> float:
    row = con.execute("SELECT Score FROM F1Mod_ElectricPower WHERE ManufacturerID = ?", (maker_id,)).fetchone() if _has_table(con, "F1Mod_ElectricPower") else None
    return row[0] if row else ELECTRIC_START


def reading(con: sqlite3.Connection, maker_id: int, key: tuple[int, int]) -> tuple[float, float] | None:
    """(shown value, score) of one of the stats, ours or the game's."""
    if key == ELECTRIC:
        score = electric(con, maker_id)
        return round(score / 10, 1), score
    design = _design(con, maker_id, key[0])
    return None if design is None else _stat(con, design, key[1])


def _shown(key: tuple[int, int], shown: float, score: float, new_score: float) -> float:
    if key == ELECTRIC:
        return round(max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], new_score)) / 10, 1)
    return _to_shown(*key, shown, score, new_score)


def _change(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], new_score: float, note: str = "") -> dict | None:
    """A change for the development log. Nothing is written yet."""
    current = reading(con, maker_id, key)
    if current is None:
        return None
    return {"part_type": key[0], "stat": key[1], "label": NAMES[key], "before": current[0], "after": _shown(key, *current, new_score), "note": note}


def _electric_moves(con: sqlite3.Connection, maker_id: int, new_score: float) -> list[dict]:
    """Set the electric power rating, and give the changes it makes to the engine's own stats."""
    old, new = electric(con, maker_id), max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], new_score))
    con.execute("INSERT OR REPLACE INTO F1Mod_ElectricPower VALUES (?, ?)", (maker_id, new))
    moves = [_change(con, maker_id, key, reading(con, maker_id, key)[1] + (new - old) * share, "from electric power") for key, share in ELECTRIC_TO.items()]
    return [m for m in moves if m["after"] != m["before"]]


def index(con: sqlite3.Connection, maker_id: int) -> float:
    """What an engine is worth as one number, on the scale the game shows power on (80 to 100)."""
    return 80 + sum(share * (reading(con, maker_id, key) or (0, 0))[1] for key, share in INDEX.items()) / 50


# ---- upgrades ----

def behind(con: sqlite3.Connection) -> dict[int, float]:
    """How far each manufacturer's engine is behind the best one, as a share."""
    worth = {m: index(con, m) for m, _, _ in makers(con)}
    best = max(worth.values())
    return {m: 1 - w / best for m, w in worth.items()}


def _earned(con: sqlite3.Connection, season: int) -> dict[int, int]:
    extra = 1 if rules.rule(con, season)[0] == rules.MINOR else 0
    return {m: next(n for at_least, n in UPGRADES if gap >= at_least - 1e-9) + extra for m, gap in behind(con).items()}


def _check_upgrades(con: sqlite3.Connection, season: int) -> None:
    """Give each manufacturer its upgrades. A later check can add to them but never takes any away."""
    for maker_id, count in _earned(con, season).items():
        con.execute("INSERT INTO F1Mod_EngineUpgrades VALUES (?, ?, ?) ON CONFLICT (Season, ManufacturerID) DO UPDATE SET Upgrades = MAX(Upgrades, excluded.Upgrades)",
                    (season, maker_id, count))


def upgrades(con: sqlite3.Connection, maker_id: int, season: int) -> tuple[int, int]:
    """(used, allowed) performance upgrades to this season's and next season's engine."""
    row = con.execute("SELECT Upgrades FROM F1Mod_EngineUpgrades WHERE Season = ? AND ManufacturerID = ?", (season, maker_id)).fetchone() \
        if _has_table(con, "F1Mod_EngineUpgrades") else None
    used = sum(p["Target"] != REGS and p["Key"] in PERFORMANCE and p["Status"] != "cancelled" for p in _rows(con, "ManufacturerID = ? AND Season = ?", (maker_id, season)))
    return used, row[0] if row else _earned(con, season)[maker_id]


# ---- what a manufacturer can do ----

def ability(con: sqlite3.Connection, maker_id: int, key: tuple[int, int]) -> float:
    return workshop.ability(con, maker_id, key, (reading(con, maker_id, key) or (0, 0))[1], key in PERFORMANCE)


def risk(con: sqlite3.Connection, maker_id: int, push: str) -> float:
    """The chance that a project goes wrong."""
    return PUSHES[push][4] * (FAIL_SCALE[0] - FAIL_SCALE[1] * workshop.testing(con, maker_id))


def _score(con: sqlite3.Connection, maker_id: int, key: tuple[int, int]) -> float:
    """A stat's score, or 0 for a maker without an engine yet."""
    return (reading(con, maker_id, key) or (0, 0))[1]


def _learn(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], push: str) -> None:
    known = workshop.expertise(con, maker_id, key, _score(con, maker_id, key))
    workshop.set_expertise(con, maker_id, key, known + LEARNED * PUSHES[push][3])


def direction(con: sqlite3.Connection, maker_id: int, season: int, key: tuple[int, int]) -> tuple[bool, bool] | None:
    """(it's the wrong one, they know it is) for research on a new engine, or None if there hasn't been any."""
    row = con.execute("SELECT Wrong, Known FROM F1Mod_EngineDirections WHERE Season = ? AND ManufacturerID = ? AND PartType = ? AND PartStat = ?",
                      (season, maker_id, *key)).fetchone() if _has_table(con, "F1Mod_EngineDirections") else None
    return (bool(row[0]), bool(row[1])) if row else None


def _set_direction(con: sqlite3.Connection, maker_id: int, season: int, key: tuple[int, int], wrong: bool, known: bool) -> None:
    con.execute("INSERT OR REPLACE INTO F1Mod_EngineDirections VALUES (?, ?, ?, ?, ?, ?)", (season, maker_id, *key, wrong, known))


def new_engine(con: sqlite3.Connection, maker_id: int, season: int, key: tuple[int, int], honest: bool = False) -> float:
    """How much of a new engine's stat has been worked out, in score: the head start and the research.

    Research in the wrong direction counts in full until it's noticed. `honest` gives what it's really worth.
    """
    way = direction(con, maker_id, season, key)
    worth = WRONG_WORTH if way and way[0] and (way[1] or honest) else 1.0
    return min(RESEARCH_FULL, HEAD_START * RESEARCH_FULL * ability(con, maker_id, key) + research(con, maker_id, season, key) * worth)


def _redirect(con: sqlite3.Connection, maker_id: int, season: int, key: tuple[int, int]) -> None:
    """Drop the wrong direction and start on the right one, keeping what's still of use."""
    con.execute("UPDATE F1Mod_EngineResearch SET Points = Points * ? WHERE Season = ? AND ManufacturerID = ? AND PartType = ? AND PartStat = ?",
                (WRONG_WORTH, season, maker_id, *key))
    _set_direction(con, maker_id, season, key, False, False)


# ---- what can be worked on ----

def research(con: sqlite3.Connection, maker_id: int, season: int, key: tuple[int, int]) -> float:
    row = con.execute("SELECT Points FROM F1Mod_EngineResearch WHERE Season = ? AND ManufacturerID = ? AND PartType = ? AND PartStat = ?",
                      (season, maker_id, *key)).fetchone() if _has_table(con, "F1Mod_EngineResearch") else None
    return row[0] if row else 0.0


def _add_research(con: sqlite3.Connection, maker_id: int, season: int, key: tuple[int, int], points: float) -> None:
    con.execute("INSERT OR REPLACE INTO F1Mod_EngineResearch VALUES (?, ?, ?, ?, ?)", (season, maker_id, *key, research(con, maker_id, season, key) + points))


def target_season(con: sqlite3.Connection, target: str, season: int) -> int | None:
    return {NOW: season, NEXT: season + 1, REGS: rules.next_overhaul(con, season)}[target]


def closed(con: sqlite3.Connection, target: str, season: int) -> str:
    """Why an engine can't be worked on at all, or an empty string."""
    if target == REGS:
        if target_season(con, REGS, season) is None:
            return "No overhaul has been announced. Research starts once one is"
        return ""
    name = rules.rule(con, target_season(con, target, season))[0]
    if name == rules.LOCKED:
        return f"Engines are frozen in {target_season(con, target, season)}"
    if target == NEXT and name == rules.OVERHAUL:
        return f"{season + 1} brings new engines, so this one ends here. Work on the {season + 1} engine instead"
    return ""


def blocked(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], target: str, season: int) -> str:
    """Why a stat can't be worked on, or an empty string."""
    why = closed(con, target, season)
    if why:
        return why
    if maker_id < 0 and target != REGS:
        return "Your own engine isn't racing yet"
    if target == REGS:
        ready = programme.debut_season(con, maker_id) if maker_id < 0 and programme._row(con, maker_id) else None
        if ready and ready != target_season(con, REGS, season):
            return f"It's too late for {target_season(con, REGS, season)}. Your engine races in {ready}"
        return "Fully researched" if new_engine(con, maker_id, target_season(con, REGS, season), key) > RESEARCH_FULL * 0.95 else ""
    if key in PERFORMANCE and rules.rule(con, target_season(con, target, season))[0] == rules.FREEZE:
        return "Frozen: reliability only"
    current = reading(con, maker_id, key)
    if current is None:
        return "Not on this engine"
    coming = research(con, maker_id, season + 1, key) if target == NEXT else 0
    return "At its maximum" if SCORE_LIMIT[1] - current[1] - coming < 5 else ""


def _mean_gain(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], push: str, target: str, season: int) -> tuple[float, float]:
    """(average gain in score, how much luck moves it) for a project."""
    season_for = target_season(con, target, season)
    gain = MAX_GAIN_PER_RUN * (SKILL[0] + SKILL[1] * ability(con, maker_id, key)) * PUSHES[push][3]
    if target == REGS:
        gain *= REGS_GAIN * max(0.0, 1 - new_engine(con, maker_id, season_for, key) / RESEARCH_FULL)
    else:
        score = reading(con, maker_id, key)[1] + (research(con, maker_id, season_for, key) if target == NEXT else 0)
        gain *= max(0.0, min(1.0, (SCORE_LIMIT[1] - score) / (SCORE_LIMIT[1] - FULL_GAIN_BELOW)))
        name, focus = rules.rule(con, season_for)
        gain *= NEXT_GAIN if target == NEXT else 1
        if name == rules.OVERHAUL:
            gain *= FIRST_YEAR_GAIN
        if name == rules.MINOR and key in FOCUS_STATS[focus]:
            gain *= FOCUS_GAIN
    return gain, (11 - workshop.steadiness(con, maker_id)) * 0.06


def expected(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], push: str, target: str, season: int) -> list[float]:
    """The likely gain, from a poor result to a good one: in the points shown, or for a new engine in % researched."""
    gain, luck = _mean_gain(con, maker_id, key, push, target, season)
    ends = [gain * max(0.0, 1 + side * 1.3 * luck) for side in (-1, 1)]
    if target == REGS:
        if direction(con, maker_id, target_season(con, REGS, season), key) == (True, True):
            ends = [e * WRONG_WORTH for e in ends]
        return [round(e / RESEARCH_FULL * 100, 1) for e in ends]
    shown, score = reading(con, maker_id, key)
    return [round(_shown(key, shown, score, score + e) - shown, 1) for e in ends]


# ---- the player's choices ----

def _start(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], push: str, target: str, day: int, seed: int) -> dict:
    if key not in STATS or push not in PUSHES or target not in (NOW, NEXT, REGS):
        raise ValueError("that isn't something you can develop")
    season = game_date(day).year
    reason = blocked(con, maker_id, key, target, season)
    if reason:
        raise ValueError(f"{NAMES[key]} can't be developed ({reason})")
    if any(p["Target"] == target for p in _rows(con, "ManufacturerID = ? AND PartType = ? AND Status = 'running'", (maker_id, key[0]))):
        raise ValueError(f"the {PARTS[key[0]] if key[0] == 1 else PARTS[key[0]].lower()} is already being worked on")
    if target != REGS and key in PERFORMANCE:
        used, allowed = upgrades(con, maker_id, season)
        if used >= allowed:
            raise ValueError(f"all {allowed} performance upgrades for {season} are used")
    price, left = cost(con, key[0], push), cap(con, season) - spent(con, maker_id, season)
    if price > left:
        raise ValueError(f"that costs {_money(price)}, but only {_money(max(0, left))} is left under the engine cost cap")
    needed, (used, allowed) = project_hours(key[0], push), hours(con, maker_id, season, target, key[0])
    if used + needed > allowed:
        raise ValueError(f"that takes {needed} test hours, but only {max(0, allowed - used)} are left")
    con.execute("INSERT INTO F1Mod_EngineProjects (ManufacturerID, PartType, PartStat, Push, Cost, Season, StartDay, Races, Seed, Status) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'running')", (maker_id, *key, push, price, season, day, PUSHES[push][1], seed))
    number = con.execute("SELECT last_insert_rowid()").fetchone()[0]
    con.execute("INSERT OR REPLACE INTO F1Mod_ProjectTargets VALUES (?, ?, ?)", (number, target, target_season(con, target, season)))
    return _rows(con, "ProjectID = ?", (number,))[0]


def _name(project: dict) -> str:
    return f"{NAMES[project['Key']]}{'' if project['Target'] == NOW else ' for ' + str(project['For'])} ({PUSHES[project['Push']][0].lower()})"


def apply_choices(con: sqlite3.Connection, choices: list[dict]) -> tuple[list[str], list[str]]:
    """Carry out what the player chose, in order. Returns (what was done, what couldn't be and why)."""
    if any(c["kind"] not in (PRICES, NAME, DEAL, LEAVE, CARS, BALLOT, CALENDAR, TEST) for c in choices):
        turn_on(con, min([c.get("day", _today(con)) for c in choices] + [_today(con)]))
    mine, done, problems, bill = player_maker(con), [], [], 0
    for c in sorted(choices, key=lambda c: c["kind"] != PRICES):  # new prices count for everything else that was waiting
        day = min(c.get("day", _today(con)), _today(con))
        try:
            if c["kind"] == START:
                if mine is None:
                    raise ValueError("only a works team can develop its engine")
                project = _start(con, mine, (c["part"], c["stat"]), c["push"], c.get("target", NOW), day, c["seed"])
                bill += programme.team_pays(con, project)
                done.append(f"Started: {_name(project)}, {project['Races']} races, {_money(project['Cost'])}")
            elif c["kind"] == CANCEL:
                found = _rows(con, "ProjectID = ? AND ManufacturerID = ? AND Status = 'running'", (c["project"], mine))
                if not found:
                    raise ValueError("that project isn't running any more")
                back = refund(con, found[0])
                bill -= programme.team_gets(con, found[0], back)
                _stop(con, found[0], back, _today(con))
                done.append(f"Cancelled: {_name(found[0])}, {_money(back)} back")
            elif c["kind"] == REDIRECT:
                key, season = (c["part"], c["stat"]), target_season(con, REGS, game_date(day).year)
                if mine is None or season is None or direction(con, mine, season, key) != (True, True):
                    raise ValueError("there's no wrong direction to turn back from")
                _redirect(con, mine, season, key)
                done.append(f"{NAMES[key]} for {season}: new direction, {WRONG_WORTH:.0%} of the research kept")
            elif c["kind"] == RULE:
                done += rules.set_rule(con, c["season"], c["rule"], c.get("focus"), day)
            elif c["kind"] == ANNOUNCE:
                done += rules.announce(con, c["season"], c.get("focus"), day)
                if c.get("focus") is None:
                    for p in _rows(con, "Status = 'running'"):
                        if p["Target"] == REGS and p["For"] == c["season"]:
                            bill -= programme.team_gets(con, p, p["Cost"]) if p["ManufacturerID"] == mine else 0
                            _stop(con, p, p["Cost"], day, "the overhaul was called off")
            elif c["kind"] == PROGRAMME:
                done += start_programme(con, c["partner"], c["name"], day)
                mine = player_maker(con)
            elif c["kind"] == STOP:
                done += stop_programme(con)
                mine = player_maker(con)
            elif c["kind"] == PRICES:
                done += programme.set_prices(con, c["values"])
            elif c["kind"] == NAME:
                done += programme.rename(con, c["name"])
            elif c["kind"] == DEAL:
                done += contracts.sign(con, c["years"], c["season"])
            elif c["kind"] == FUTURE:
                done += future.plan(con, c["what"], c.get("partner"), c.get("supplier"), c.get("years"), c["season"])
            elif c["kind"] == SUPPLY:
                signed, owed = supply.sign(con, c["team"], c["years"], c["season"])
                done += signed + programme.pay(con, owed, "Buying a team out of its engine deal")
            elif c["kind"] == MOVE:
                done += movers.allow(con, c["move"], c["allowed"])
            elif c["kind"] == CARS:
                done += carrules.choose(con, c["season"], c["group"], None if c.get("losses") is None else {(p, s): v for p, s, v in c["losses"]})
                done += [line for g in carrules.carry_out(con) for line in g["changes"]]
            elif c["kind"] == BALLOT:
                numbers = {}
                for g, p, s, v in c.get("losses") or ():
                    numbers.setdefault(g, {})[p, s] = v
                done += carrules.put_to_vote(con, c["season"], c["pair"], numbers)
                done += [line for g in carrules.carry_out(con) for line in g["changes"]]
            elif c["kind"] == CALENDAR:
                done += schedule.choose(con, c["season"], c["order"], c.get("sprints"), {(t, i): (k, d) for t, i, k, d in c.get("weather") or ()})
            elif c["kind"] == TEST:
                done += preseason.choose(con, c["season"], c["days"], day, c.get("sets"))
            elif c["kind"] == LEAVE:
                left, owed = contracts.leave(con, c["season"])
                done += left + programme.pay(con, owed, "Leaving your supplier")
            elif c["kind"] == CAP:
                _check("The engine cost cap", c["value"], *CAP_LIMITS)
                if int(c["value"]) != cap(con):
                    done.append(f"Engine cost cap: {_money(cap(con))} → {_money(int(c['value']))}")
                    _set(con, "EngineCostCap", int(c["value"]))
            else:
                raise ValueError("unknown choice")
        except (ValueError, KeyError, TypeError) as e:
            problems.append(str(e))
    return done + programme.pay(con, bill), problems


def start_programme(con: sqlite3.Connection, partner: str | None, name: str, day: int | None = None) -> list[str]:
    """The player's team starts its own engine. See programme.py."""
    turn_on(con)
    done, bill = programme.start(con, partner, name, day or _today(con))
    return done + programme.pay(con, bill, "Your engine factory")


def stop_programme(con: sqlite3.Connection) -> list[str]:
    number = programme.player_builder(con)
    back = sum(programme.team_gets(con, p, refund(con, p)) for p in _rows(con, "ManufacturerID = ? AND Status = 'running'", (number,))) if number is not None else 0
    done, sold = programme.stop(con, _today(con))
    return done + programme.pay(con, -back) + programme.pay(con, -sold, "Your engine factory", "paid to")


def turn_off(con: sqlite3.Connection) -> list[str]:
    """Stop every project. The engines keep what they've gained; the player gets back what running projects cost."""
    if not is_on(con):
        return []
    mine, running = player_maker(con), _rows(con, "Status = 'running'")
    back = sum(programme.team_gets(con, p, p["Cost"]) for p in running if p["ManufacturerID"] == mine)
    for p in running:
        _stop(con, p, p["Cost"], _today(con))
    workshop.undo_car(con)
    _set(con, "EngineProjects", 0)
    return [f"Engine projects are off. {len(running)} running project{'s' if len(running) != 1 else ''} stopped."] + \
        programme.pay(con, -back)


def describe(con: sqlite3.Connection, choice: dict) -> str:
    """A waiting choice in a few words."""
    if choice["kind"] == START:
        name = NAMES[(choice["part"], choice["stat"])]
        return f"{name}{'' if choice['target'] == NOW else ' (next season)' if choice['target'] == NEXT else ' (new engine)'}, " \
               f"{PUSHES[choice['push']][0].lower()}, {_money(cost(con, choice['part'], choice['push']))}"
    if choice["kind"] == CANCEL:
        return "Cancel a project"
    if choice["kind"] == REDIRECT:
        return f"{NAMES[(choice['part'], choice['stat'])]}: change direction"
    if choice["kind"] == RULE:
        return f"{choice['season']} rules: {rules.describe(choice['rule'], choice['focus'])}"
    if choice["kind"] == ANNOUNCE:
        return f"{choice['season']} overhaul: {rules.FOCUS[choice['focus']] if choice['focus'] else 'call it off'}"
    if choice["kind"] == PROGRAMME:
        return f"Your own engine{' with ' + choice['partner'] if choice['partner'] else ''}"
    if choice["kind"] == STOP:
        return "Give up on your engine"
    if choice["kind"] == PRICES:
        return "New engine prices"
    if choice["kind"] == SUPPLY:
        team = team_names(con).get(choice["team"], "A team")
        return f"{team} buy your engine for {choice['years']} seasons" if choice["years"] else f"Take back your offer to {team}"
    if choice["kind"] == MOVE:
        return f"{'Approve' if choice['allowed'] else 'Block'}: {choice['about']}"
    if choice["kind"] == CARS:
        return f"{choice['season']} car rules: {'the teams decide' if choice['group'] is None else carrules.name(con, choice['group'])}"
    if choice["kind"] == BALLOT:
        return f"{choice['season']} vote: " + (" or ".join(carrules.NAMES.get(g, str(g)) for g in choice["pair"]) if choice["pair"] else "the game decides")
    if choice["kind"] == CALENDAR:
        return f"{choice['season']} calendar" + (": left to the game" if choice["order"] is None else "")
    if choice["kind"] == TEST:
        return f"{choice['season']} preseason test plan"
    if choice["kind"] == FUTURE:
        text = future.describe(choice["what"], choice.get("partner"), choice.get("supplier"), choice.get("years"))
        return f"{choice['season']}: {text}"
    if choice["kind"] == DEAL:
        return f"Engine supply deal for {choice['years']} seasons"
    if choice["kind"] == LEAVE:
        return "Leave your engine supplier"
    if choice["kind"] == NAME:
        return f"New name: {choice['name']}"
    return f"Cost cap: {_money(choice['value'])}"


def _check_rows(rows: object, width: int) -> None:
    """Numbers from the game's page: nothing, or a list of rows of plain numbers."""
    if rows is not None and not (isinstance(rows, list) and all(isinstance(r, list) and len(r) == width and all(type(v) in (int, float) for v in r) for r in rows)):
        raise ValueError("those numbers can't be used")


def read_choice(con: sqlite3.Connection, raw: dict, seed: int) -> dict:
    """A choice sent by the page in the game, checked and tidied. Raises ValueError if it makes no sense."""
    def whole(key: str) -> int:
        if type(raw.get(key)) is not int:
            raise ValueError(f"{key} is missing")
        return raw[key]

    kind, focus = raw.get("kind"), raw.get("focus")
    if focus is not None and focus not in rules.FOCUS:
        raise ValueError("that isn't something the rules can focus on")
    if kind == START:
        choice = {"part": whole("part"), "stat": whole("stat"), "push": raw.get("push"), "target": raw.get("target", NOW), "seed": seed}
        if (choice["part"], choice["stat"]) not in STATS or choice["push"] not in PUSHES or choice["target"] not in (NOW, NEXT, REGS):
            raise ValueError("that isn't something you can develop")
    elif kind == CANCEL:
        choice = {"project": whole("project")}
    elif kind == REDIRECT:
        choice = {"part": whole("part"), "stat": whole("stat")}
        if (choice["part"], choice["stat"]) not in STATS:
            raise ValueError("that isn't something you can develop")
    elif kind == RULE:
        choice = {"season": whole("season"), "rule": raw.get("rule"), "focus": focus}
        if choice["rule"] not in rules.RULES:
            raise ValueError("those aren't rules you can choose")
    elif kind == ANNOUNCE:
        choice = {"season": whole("season"), "focus": focus}
    elif kind == CAP:
        choice = {"value": whole("value")}
    elif kind == PROGRAMME:
        choice = {"partner": raw.get("partner"), "name": ""}
        if choice["partner"] not in (None, *programme.PARTNERS):
            raise ValueError("that isn't a partner you can choose")
    elif kind == SUPPLY:
        choice = {"team": whole("team"), "years": raw.get("years"), "season": future.season_for(con)}
        if choice["years"] not in (None, *contracts.YEARS):
            raise ValueError("that isn't how long a deal can be")
    elif kind == MOVE:
        choice = {"move": whole("move"), "allowed": raw.get("allowed")}
        found = next((m for m in movers._planned(con) if m["id"] == choice["move"]), None)
        if type(choice["allowed"]) is not bool or not found:
            raise ValueError("that isn't up to you any more")
        choice["about"] = found["name"] + (" joining" if found["kind"] == movers.JOIN else " taking over")
    elif kind == CARS:
        choice = {"season": whole("season"), "group": raw.get("group"), "losses": raw.get("losses")}
        if choice["group"] is not None and (type(choice["group"]) is not int or choice["group"] != carrules.NO_CHANGE and choice["group"] not in carrules.groups(con)):
            raise ValueError("those aren't car rules you can choose")
        _check_rows(choice["losses"], 3)
    elif kind == BALLOT:
        choice = {"season": whole("season"), "pair": raw.get("pair"), "losses": raw.get("losses")}
        if choice["pair"] is not None and not (isinstance(choice["pair"], list) and len(choice["pair"]) == 2 and all(type(g) is int and g in carrules.groups(con) for g in choice["pair"])):
            raise ValueError("a vote needs two of the game's own changes")
        _check_rows(choice["losses"], 4)
    elif kind == TEST:
        choice = {"season": whole("season"), "days": preseason.read_days(con, raw.get("days")), "sets": preseason.read_sets(raw.get("sets"))}
    elif kind == FUTURE:
        choice = {"what": raw.get("what"), "partner": raw.get("partner"), "supplier": raw.get("supplier"), "years": raw.get("years"), "season": future.season_for(con)}
        if choice["what"] not in (future.KEEP, future.PARTNER, future.ALONE, future.CUSTOMER, future.RETURN) or choice["years"] not in (None, *contracts.YEARS):
            raise ValueError("that isn't something you can do with your engine")
    else:
        raise ValueError("unknown choice")
    choice = {"kind": kind, "day": _today(con), **choice}
    return {**choice, "label": describe(con, choice)}


# ---- time passing ----

def _steps(con: sqlite3.Connection) -> list[tuple[int, int]]:
    """(day, season) of the races not worked through yet."""
    last = int(_setting(con, "EngineProjectsDay") or _today(con))
    return con.execute("SELECT Day, SeasonID FROM Races WHERE State = 2 AND Day > ? AND Day <= ? ORDER BY Day", (last, _today(con))).fetchall()


def _reached(con: sqlite3.Connection) -> int:
    """The season `advance` has got to. Saves from before that was noted down go by the last day it worked through."""
    return int(_setting(con, "EngineSeason") or game_date(int(_setting(con, "EngineProjectsDay") or _today(con))).year)


def unseen(con: sqlite3.Connection) -> bool:
    """Whether this is a new career that nothing here has touched yet."""
    return _setting(con, "EngineProjects") is None and _season(con) == lineup.START


def due(con: sqlite3.Connection) -> bool:
    """Whether `advance` has anything to do."""
    return schedule.due(con) or carrules.due(con) or starts_itself(con) or is_on(con) and (bool(lineup.lost(con)) or bool(_steps(con)) or not _setting(con, "EngineRivalsStarted") or _reached(con) < _season(con)
                                          or bool(_frozen(con, _season(con))) or future.due(con) or supply.due(con) or movers.due(con) or workshop.car_due(con)) or (is_on(con) or contracts.in_use(con)) and contracts.due(con)


def _frozen(con: sqlite3.Connection, season: int) -> list[dict]:
    """Running projects that the rules no longer allow."""
    return [p for p in _rows(con, "Status = 'running'") if p["Target"] != REGS
            and blocked(con, p["ManufacturerID"], p["Key"], p["Target"], season).startswith(("Frozen", "Engines are frozen"))]


def _stop_frozen(con: sqlite3.Connection, season: int, day: int) -> tuple[list[dict], int]:
    mine, names, groups, back = player_maker(con), {m: n for m, n, _ in makers(con)}, [], 0
    for p in _frozen(con, season):
        back += programme.team_gets(con, p, p["Cost"]) if p["ManufacturerID"] == mine else 0
        _stop(con, p, p["Cost"], day, "stopped by the freeze")
        groups.append({"heading": names[p["ManufacturerID"]], "changes": [f"{_name(p)} stopped by the engine freeze, money returned"]})
    return groups, back


def _finish(con: sqlite3.Connection, project: dict, season: int, day: int, share: float = 1.0) -> list[dict]:
    """Work out a finished project's result. Returns the changes to this season's engine, if any."""
    key, maker_id, target = project["Key"], project["ManufacturerID"], project["Target"]
    rng = random.Random(project["Seed"])
    gain, luck = _mean_gain(con, maker_id, key, project["Push"], target, season)
    gain *= max(0.0, rng.gauss(1.0, luck)) * share
    wrong, side_effects = rng.random() < risk(con, maker_id, project["Push"]), SIDE_EFFECTS.get(key) if target == NOW else None
    note, changes = "", []
    if wrong and not side_effects:
        gain, note = 0.0, "didn't work"
    if target == NOW:
        before, score = reading(con, maker_id, key)
        after = _shown(key, before, score, score + gain)
        changes = _electric_moves(con, maker_id, score + gain) if key == ELECTRIC else [_change(con, maker_id, key, score + gain, note)]
        if wrong and side_effects:
            hit = rng.choice(side_effects)
            worse = _change(con, maker_id, hit, reading(con, maker_id, hit)[1] - rng.uniform(*SIDE_LOSS), f"cost of {NAMES[key]}")
            if worse["after"] != worse["before"]:
                note = f"cost {NAMES[hit]}"
                changes = [c for c in changes if (c["part_type"], c["stat"]) != hit] + [worse]
    elif target == NEXT:
        scale = 1 / (10 if key == ELECTRIC else score_per_point(*key))
        before = research(con, maker_id, project["For"], key) * scale
        _add_research(con, maker_id, project["For"], key, gain)
        after = before + gain * scale
    else:
        way, scale = direction(con, maker_id, project["For"], key), 100 / RESEARCH_FULL
        if way is None:
            way = (rng.random() < WRONG_WAY[0] - WRONG_WAY[1] * ability(con, maker_id, key), False)
        before = new_engine(con, maker_id, project["For"], key) * scale
        _add_research(con, maker_id, project["For"], key, gain)
        if way[0] and not way[1] and rng.random() < NOTICED[0] + NOTICED[1] * workshop.testing(con, maker_id):
            way, note = (True, True), "wrong direction"
        _set_direction(con, maker_id, project["For"], key, *way)
        after = new_engine(con, maker_id, project["For"], key) * scale
    _learn(con, maker_id, key, project["Push"])
    con.execute("UPDATE F1Mod_EngineProjects SET Status = 'done', EndDay = ?, Before = ?, After = ?, Note = ? WHERE ProjectID = ?",
                (day, round(before, 2), round(after, 2), note, project["ProjectID"]))
    return changes


def overhaul_size(key: tuple[int, int], focus: str) -> str:
    """How much an overhaul changes a stat: huge, big or medium."""
    return "huge" if key in RELIABILITY else "big" if key in OVERHAUL_BIG[focus] else "medium"


def _overhaul_plan(con: sqlite3.Connection, season: int, focus: str, rng: random.Random) -> list[dict]:
    """Everyone's new engine. Reliability changes most, then the focus. The bigger the change, the more research matters."""
    everyone, traits = makers(con), get_traits(con)
    # f1dbeditor.com can leave a score far above the game's limit, which would lift everyone's new engine
    olds = {(m, k): max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], reading(con, m, k)[1])) for m, _, _ in everyone for k in STATS}
    average = {k: sum(olds[m, k] for m, _, _ in everyone) / len(everyone) for k in STATS}
    known = {k: sum(new_engine(con, m, season, k, honest=True) for m, _, _ in everyone) / len(everyone) for k in STATS}
    new: dict[int, dict] = {}
    beginners = lineup.first_engines(con, season)
    for maker_id, _, _ in everyone:
        t, scores = traits[maker_id], {}
        for key in STATS:
            (keep, weight, researched), old = OVERHAUL[overhaul_size(key, focus)], olds[maker_id, key]
            score = average[key] + keep * (old - average[key]) + rng.gauss(0, OVERHAUL_LUCK * weight * (ELECTRIC_LUCK if key == ELECTRIC else 1))
            score += (new_engine(con, maker_id, season, key, honest=True) - known[key]) * researched + (t["RnD"] - 5.5) * OVERHAUL_RND * weight
            if key in RELIABILITY:  # new engines break more
                score -= rng.uniform(*OVERHAUL_WEAR) * weight
            if maker_id in beginners and key in (THERMAL, *DURABILITY_STATS):
                score -= rng.uniform(*FIRST_ENGINE_WEAR)
            scores[key] = score
        new[maker_id] = scores
    level = sum(s[ELECTRIC] for s in new.values()) / len(new)
    plan = []
    for maker_id, name, _ in everyone:
        scores = new[maker_id]
        for key, share in ELECTRIC_TO.items():
            scores[key] += (scores[ELECTRIC] - level) * share
        con.execute("INSERT OR REPLACE INTO F1Mod_ElectricPower VALUES (?, ?)", (maker_id, max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], scores[ELECTRIC]))))
        plan.append({"maker_id": maker_id, "name": name, "changes": [_change(con, maker_id, k, scores[k], "new regulations") for k in DEV_STATS]})
    return plan


def winter_lift(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], season: int) -> float:
    """How much better a stat starts this season because of what its maker knows, in score. The closer it is to the best possible, the less.

    Frozen engines can't change, and an overhaul counts expertise in its own way.
    """
    if rules.rule(con, season)[0] not in (rules.SAME, rules.MINOR):
        return 0.0
    score = max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], reading(con, maker_id, key)[1]))
    return WINTER_LIFT * workshop.expertise(con, maker_id, key, score) / workshop.EXPERTISE_LIMIT * (SCORE_LIMIT[1] - score) / SCORE_LIMIT[1]


def _new_season(con: sqlite3.Connection, season: int, day: int, rng: random.Random) -> tuple[list[dict], int]:
    """What happens to the engines when a season starts. Returns (summary groups, money back to the player)."""
    name, focus = rules.rule(con, season)
    report.ended(con, season - 1)
    groups, back = lineup.debut(con, season), 0
    if name == rules.OVERHAUL:
        arrived, owed = programme.debut(con, season)
        groups, back = groups + movers.arrive(con, season) + arrived, -owed
    mine, everyone = player_maker(con), makers(con)
    running = _rows(con, "Status = 'running'")
    for p in [p for p in running if p["Target"] != NOW and p["For"] == season and not races_done(con, p, day)]:
        back += programme.team_gets(con, p, p["Cost"]) if p["ManufacturerID"] == mine else 0
        _stop(con, p, p["Cost"], day, "the season changed before it got going")
        running.remove(p)
    if name == rules.OVERHAUL:
        for p in running:
            if p["Target"] == REGS and p["For"] == season:  # what's been done so far still counts
                _finish(con, p, season - 1, day, races_done(con, p, day) / p["Races"])
            elif p["Target"] != REGS:
                back += programme.team_gets(con, p, p["Cost"]) if p["ManufacturerID"] == mine else 0
                _stop(con, p, p["Cost"], day, "the old engine is finished with")
        plan = _overhaul_plan(con, season, focus, rng)
        lost = {m: [NAMES[k] for k in STATS if direction(con, m, season, k) == (True, False)] for m, _, _ in everyone}
        for maker_id, _, _ in everyone:
            for key in STATS:  # what they knew about the old engine only partly helps with the new one
                known = workshop.expertise(con, maker_id, key, reading(con, maker_id, key)[1])
                workshop.set_expertise(con, maker_id, key, known * workshop.EXPERTISE_KEPT[overhaul_size(key, focus) != "medium"])
        groups += development._apply_plan(con, plan, day)
        groups += [{"heading": name, "changes": [f"Went the wrong way without noticing: {', '.join(lost[m])}"]} for m, name, _ in everyone if lost[m]]
        groups.append({"heading": f"{season} overhaul", "changes": [f"Every manufacturer has a new engine. The focus was {rules.FOCUS[focus]}"]})
    else:
        for p in running:
            if p["Target"] == NEXT and p["For"] == season:  # not ready in time: the work done so far goes on the car
                _finish(con, p, season - 1, day, races_done(con, p, day) / p["Races"])
        stopped = future.leaving(con, season)  # nobody works on an engine that's going on hold
        for maker_id, maker, _ in everyone:
            changes, lifts = [], {key: 0.0 if maker_id == stopped else winter_lift(con, maker_id, key, season) for key in STATS}
            for key in (ELECTRIC, *DEV_STATS):  # first, because it moves power and fuel
                points = research(con, maker_id, season, key)
                if not points and not lifts[key]:
                    continue
                score = reading(con, maker_id, key)[1] + points + lifts[key]
                note = " and ".join([*(["worked on last season"] if points else []), *(["expertise"] if lifts[key] else [])])
                changes += _electric_moves(con, maker_id, score) if key == ELECTRIC else [_change(con, maker_id, key, score, note)]
                if key == ELECTRIC and changes:
                    groups += development._apply_plan(con, [{"maker_id": maker_id, "name": maker, "changes": changes}], day)
                    changes = []
            if changes:
                groups += development._apply_plan(con, [{"maker_id": maker_id, "name": maker, "changes": changes}], day)
    for maker_id, _, masters in everyone:
        for team_id, _ in development._customers(con, maker_id):
            development._copy_to_customer(con, masters, team_id)
    con.execute("DELETE FROM F1Mod_EngineResearch WHERE Season <= ?", (season,))
    con.execute("DELETE FROM F1Mod_EngineDirections WHERE Season <= ?", (season,))
    _check_upgrades(con, season)
    report.started(con, season)
    _set(con, "EngineSeason", season)
    return groups, back


def _value(con: sqlite3.Connection, maker_id: int, key: tuple[int, int], target: str, season: int) -> float:
    """What a rival expects from working on a stat: the likely gain, times how much that stat matters to an engine."""
    worth = sum(INDEX[k] * share for k, share in ELECTRIC_TO.items()) if key == ELECTRIC else max(INDEX[key], RELIABILITY_WORTH)
    gain = _mean_gain(con, maker_id, key, "normal", target, season)[0]
    if target == REGS:
        gain *= OVERHAUL[overhaul_size(key, rules.rule(con, target_season(con, REGS, season))[1])][2]
    return gain * worth


def _rival_starts(con: sqlite3.Connection, maker_id: int, day: int, season: int, rng: random.Random) -> None:
    """A rival starts a project on every free part it can afford, spreading its money over the season."""
    traits = get_traits(con)[maker_id]
    done, total = con.execute("SELECT SUM(Day <= ?), COUNT(*) FROM Races WHERE SeasonID = ?", (day, season)).fetchone()
    progress = (done or 0) / total if total else 0
    allowed = cap(con, season) * (0.5 + 0.05 * traits["Budget"]) * min(1.0, progress + 0.3)
    busy = {(p["Target"], p["PartType"]) for p in _rows(con, "ManufacturerID = ? AND Status = 'running'", (maker_id,))}
    overhaul = target_season(con, REGS, season)
    first = REGS if overhaul and rng.random() < (0.9 if overhaul == season + 1 else 0.6) else NOW  # the closer it is, the more it matters
    for key in STATS if overhaul else ():
        if direction(con, maker_id, overhaul, key) == (True, True):
            _redirect(con, maker_id, overhaul, key)
    for target in dict.fromkeys((first, NOW, REGS, NEXT)):
        if closed(con, target, season) or (target == NEXT and progress < 0.5) or (maker_id < 0 and target != REGS):  # a builder has no engine to upgrade yet
            continue
        for part_type in PARTS:
            keys = [k for k in STATS if k[0] == part_type and not blocked(con, maker_id, k, target, season)]
            if target != REGS:
                used, limit = upgrades(con, maker_id, season)
                keys = [k for k in keys if k not in PERFORMANCE or used < limit]
            if (target, part_type) in busy or not keys:
                continue
            # The better its R&D, the more often it finds the best choice. It's never certain, so nobody is perfect
            key = rng.choices(keys, [max(0.01, _value(con, maker_id, k, target, season)) ** (0.5 + traits["RnD"] / 8) for k in keys])[0]
            spare = 1 - spent(con, maker_id, season) / allowed if allowed else 0  # money left over is wasted, so it pushes harder
            push = rng.choices(list(PUSHES), [(11 - traits["Risk"]) * (1 - spare), 8, traits["Risk"] * (1 + spare)])[0]
            used, limit = hours(con, maker_id, season, target, part_type)
            limit *= min(1.0, progress + 0.4)
            for option in dict.fromkeys((push, "normal", "safe")):
                if spent(con, maker_id, season) + cost(con, part_type, option) <= allowed and used + project_hours(part_type, option) <= limit:
                    _start(con, maker_id, key, option, target, day, rng.randrange(2**31))
                    break


def _next_engine(con: sqlite3.Connection) -> tuple[list[dict], int]:
    """What the player planned for their own engine this season. If it's put on hold, its projects stop. Returns (what to report, money back)."""
    number, back = future.racing(con), 0
    groups = future.carry_out(con)
    if number is not None and future.on_hold(con):
        for p in _rows(con, "ManufacturerID = ? AND Status = 'running'", (number,)):
            back += programme.team_gets(con, p, refund(con, p))
            _stop(con, p, refund(con, p), _today(con), "the engine was put on hold")
        for table in ("F1Mod_EngineResearch", "F1Mod_EngineDirections"):
            con.execute(f"DELETE FROM {table} WHERE ManufacturerID = ?", (number,))
        back += supply.drop(con)
    return groups, back


def advance(con: sqlite3.Connection, seed: int) -> list[dict]:
    """Work through every race since last time: upgrades arrive, projects finish, rivals start new ones and seasons change."""
    cars = schedule.carry_out(con) + carrules.carry_out(con)
    if starts_itself(con):
        turn_on(con)
    if not is_on(con):
        return cars + (contracts.advance(con) if contracts.in_use(con) else [])
    _tables(con)
    put_back = lineup.repair(con)
    rng, mine, arrived, bill = random.Random(seed), player_maker(con), {}, 0
    factory = income = 0
    first = not _setting(con, "EngineRivalsStarted")
    start = int(_setting(con, "EngineProjectsDay") or _today(con))
    current = _reached(con)
    if first:
        _check_upgrades(con, current)
    groups, back = _stop_frozen(con, current, start)
    groups, bill = cars + put_back + groups, bill - back
    report.started(con, current)  # for a career that only just turned this on
    steps = _steps(con)
    for day, season in ([(start, current)] if first else []) + steps:
        while current < season:
            current += 1
            more, back = _new_season(con, current, day, rng)
            groups, bill = groups + more, bill - back
        mine = player_maker(con)  # a new season can bring new makers
        names = {m: n for m, n, _ in makers(con)} | {m: n for m, n, _, _ in builders(con, season)}
        name = rules.rule(con, season)[0]
        if day > start:
            factory += programme.instalment(con, season, day)
            income += supply.income(con, season)
            for maker_id, maker, masters in makers(con):  # customers get what their supplier had before this race
                for team_id, team in development._customers(con, maker_id):
                    if name != rules.LOCKED and development._copy_to_customer(con, masters, team_id):
                        arrived[team] = maker
            if con.execute("SELECT COUNT(*) FROM Races WHERE State = 2 AND SeasonID = ? AND Day <= ?", (season, day)).fetchone()[0] in CHECK_AFTER:
                _check_upgrades(con, season)
        more, back = _stop_frozen(con, season, day)
        groups, bill = groups + more, bill - back
        for p in _rows(con, "Status = 'running'"):
            maker_id = p["ManufacturerID"]
            if races_done(con, p, day) >= p["Races"]:
                changes = _finish(con, p, season, day)
                if maker_id == mine and p["Target"] == REGS and direction(con, mine, p["For"], p["Key"]) == (True, True):
                    groups.append({"heading": names[maker_id], "changes": [f"{NAMES[p['Key']]} for {p['For']} is going in the wrong direction"]})
                if changes:
                    groups += development._apply_plan(con, [{"maker_id": maker_id, "name": names[maker_id], "changes": changes}], day)
                elif maker_id == mine:
                    groups.append({"heading": names[maker_id], "changes": [f"Finished: {_name(p)}"]})
        for maker_id in names:
            if maker_id != mine:
                _rival_starts(con, maker_id, day, season, rng)
    while current < _season(con):
        current += 1
        more, back = _new_season(con, current, _today(con), rng)
        groups, bill = groups + more, bill - back
    more, back = _stop_frozen(con, current, _today(con))
    groups, bill = groups + more, bill - back
    _set(con, "EngineSeason", current)
    more, back = _next_engine(con)
    groups, bill = groups + more, bill - back
    groups += supply.carry_out(con) + movers.consider(con) + contracts.advance(con)
    report.started(con, current)
    match_editor(con)
    if workshop.match_car(con):
        groups.append({"heading": "Engines and cars", "changes": ["Every car's top speed and cooling now match its engine"]})
    lineup.keep(con)
    _set(con, "EngineRivalsStarted", 1)
    _set(con, "EngineProjectsDay", max([start, *(d for d, _ in steps)]))
    if arrived:
        groups.append({"heading": "Customer teams", "changes": [f"{team} now has {name}'s latest engine" for team, name in arrived.items()]})
    paid = programme.pay(con, bill) + programme.pay(con, factory, "Your engine factory") + programme.pay(con, -income, "Teams racing with your engine", "paid to")
    return groups + ([{"heading": "Money", "changes": paid}] if paid else [])


# ---- what the pages show ----

def _part_view(con: sqlite3.Connection, mine: int, part_type: int, target: str, season: int, today: int) -> dict:
    stats, project = [], None
    for key in STATS:
        if key[0] != part_type:
            continue
        why, current = blocked(con, mine, key, target, season), reading(con, mine, key)
        value = current[0] if current else None
        if target == REGS and not why.startswith("No overhaul"):
            value = new_engine(con, mine, target_season(con, REGS, season), key) / RESEARCH_FULL * 100
        stats.append({"stat": key[1], "key": NAMES[key], "value": None if value is None else round(value, 1), "blocked": why, "upgrade": target != REGS and key in PERFORMANCE,
                      "expertise": round(workshop.expertise(con, mine, key, current[1] if current else 0) / 10),
                      "lift": 0 if target == REGS or not current else round(winter_lift(con, mine, key, season + 1) / (10 if key == ELECTRIC else score_per_point(*key)), 1),
                      "wrong_way": target == REGS and not why.startswith("No overhaul") and direction(con, mine, target_season(con, REGS, season), key) == (True, True),
                      "side": ", ".join(NAMES[k].replace(" durability", "") for k in SIDE_EFFECTS[key]) if target == NOW and key in SIDE_EFFECTS else "",
                      "gain": {} if why else {push: expected(con, mine, key, push, target, season) for push in PUSHES}})
    for p in _rows(con, "ManufacturerID = ? AND PartType = ? AND Status = 'running'", (mine, part_type)):
        if p["Target"] == target:
            done = races_done(con, p, today)
            project = {"id": p["ProjectID"], "stat": p["PartStat"], "push": PUSHES[p["Push"]][0], "done": done, "needed": p["Races"], "cost": p["Cost"],
                       "refund": programme.team_part(con, p, refund(con, p)), "ready": done >= p["Races"]}
    return {"part": part_type, "label": PARTS[part_type], "stats": stats, "project": project, "cost": {push: cost(con, part_type, push) for push in PUSHES},
            "hours": {push: project_hours(part_type, push) for push in PUSHES}, "bench": hours(con, mine, season, target, part_type)}


def _result(p: dict) -> dict:
    return {"key": NAMES[p["Key"]] + ("" if p["Target"] == NOW else f" ({p['For']})"), "change": round(p["After"] - p["Before"], 1),
            "unit": "%" if p["Target"] == REGS else "", "note": p["Note"] or "", "date": f"{game_date(p['EndDay']):%d %b}".lstrip("0")}


def view(con: sqlite3.Connection) -> dict:
    today, season, mine = _today(con), _season(con), player_maker(con)
    team = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    balance = con.execute("SELECT Balance FROM Finance_TeamBalance WHERE TeamID = ?", (team,)).fetchone()
    cars, moves = workshop.on_the_car(con), movers.view(con)
    overhaul, gaps = target_season(con, REGS, season), behind(con)
    labels = {NOW: f"{season} engine", NEXT: f"{season + 1} engine", REGS: f"{overhaul} new engine" if overhaul else "New engine"}
    targets = [{"key": t, "label": labels[t], "closed": closed(con, t, season),
                "parts": [_part_view(con, mine, p, t, season, today) for p in PARTS] if mine is not None and not closed(con, t, season) else []} for t in (NOW, NEXT, REGS)
               if t != NEXT or overhaul != season + 1]
    everyone = []
    for maker_id, name, _ in makers(con):
        rows = _rows(con, "ManufacturerID = ?", (maker_id,))
        finished = sorted((p for p in rows if p["Status"] == "done"), key=lambda p: (p["EndDay"], p["ProjectID"]))[-3:][::-1]
        used, allowed = upgrades(con, maker_id, season)
        everyone.append({"name": name, "yours": maker_id == mine, "spent": spent(con, maker_id, season), "used": used, "allowed": allowed,
                         "hours": sum(hours(con, maker_id, season, t, p)[0] for t in (NOW, REGS) for p in (0, 1)), **cars.get(workshop.works_team(con, maker_id), {"top_speed": 0, "cooling": 0}),
                         "index": round(index(con, maker_id), 1), "behind": round(gaps[maker_id] * 100, 1),
                         "research": round(sum(new_engine(con, maker_id, overhaul, k) for k in STATS) / len(STATS) / RESEARCH_FULL * 100) if overhaul else None,
                         "running": [NAMES[p["Key"]] + ("" if p["Target"] == NOW else f" ({p['For']})") for p in rows if p["Status"] == "running"],
                         "latest": [_result(p) for p in finished]})
    if mine is not None and mine < 0:  # it isn't racing, so there's no engine to compare yet
        rows = _rows(con, "ManufacturerID = ?", (mine,))
        finished = sorted((p for p in rows if p["Status"] == "done"), key=lambda p: (p["EndDay"], p["ProjectID"]))[-3:][::-1]
        everyone.append({"name": workshop._maker(con, mine)[0], "yours": True, "building": programme.debut_season(con, mine) or "later", "spent": spent(con, mine, season), "used": 0, "allowed": 0,
                         "hours": sum(hours(con, mine, season, REGS, p)[0] for p in (0, 1)), "top_speed": 0, "cooling": 0, "index": None, "behind": 0,
                         "research": round(sum(new_engine(con, mine, overhaul, k) for k in STATS) / len(STATS) / RESEARCH_FULL * 100) if overhaul else None,
                         "running": [NAMES[p["Key"]] + f" ({p['For']})" for p in rows if p["Status"] == "running"], "latest": [_result(p) for p in finished]})
    return {"on": is_on(con), "own": programme.view(con), "behind_engine": [] if mine is None else workshop.summary(con, mine), "automatic": is_on(con) or starts_itself(con), "season": season, "cap": cap(con), "cap_real": not _setting(con, "EngineCostCap"), "cap_next": cap(con, season + 1), "building_up": building_up(con, season),
            "bench": {"build_up": BUILD_UP_HOURS, "first_year": FIRST_YEAR_HOURS, "later": HOURS}, "cap_limits": CAP_LIMITS,
            "balance": balance[0] if balance else None, "targets": targets, "everyone": everyone, "overhaul": overhaul, "locked": rules.rule(con, season)[0] == rules.LOCKED,
            "pushes": [{"key": k, "label": v[0], "races": v[1], "risk": round((v[4] if mine is None else risk(con, mine, k)) * 100)} for k, v in PUSHES.items()],
            "calendar": [{**r, "moves": moves.get(r["season"], [])} for r in rules.calendar(con, today)], "report": report.view(con) if is_on(con) else None, "rules": [{"key": k, "label": rules.RULES[k][0], "help": rules.RULES[k][1]} for k in (rules.SAME, rules.MINOR, rules.FREEZE, rules.OVERHAUL)],
            "focus": [{"key": k, "label": v} for k, v in rules.FOCUS.items()], "car_rules": carrules.view(con)}
