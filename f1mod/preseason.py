"""The preseason test, simulated: three days of eight hours, one car per team.

The game has the test in its calendar but nothing happens in it. A session can't be stretched to a real test day either
(cars stop going out after an hour and the game crashes at about two), so the test is worked out here, lap by lap, from
what's in the save: each team's car and engine, how reliable that engine is, and the drivers.

A day is a list of events in time order, one for every lap finished. That way a car stopping on track can bring out a red
flag that sends everybody else back to the garage, as it would in real life.

Tyres are as in the real tests: 35 sets for each car over the three days, in a mix of compounds the team picked itself.
Every set is followed from new to worn out, and a session can only use its share of them.

The engine can run at five levels. More power is quicker and shows more about how long the engine lasts, but it breaks
more often. Test engines are separate: nothing here wears out or counts towards the parts for the season.

The other teams have the same choices as the player. They decide day by day, looking at how the last day went. Nobody drives more than a day and a half.

The player can run the test live: the clock stops wherever they like, and they tell their own car what to do next. Only
what it started with and the orders are kept, because the same orders at the same times always give the same test.

Until the first race, how good the other cars really are can be kept secret. All there is to go on then is what everyone
could see at the test, and a team running little power or a lot of fuel looks slower than it is.

The player picks who drives each half of a day and what the day is for. When the test is over it is run once, kept in
the save, and every team is paid for what it did:
  long runs    the parts on the car become better known (the game's own part knowledge)
  fast laps    the team learns about its car, which helps the next designs (the game's own expertise)
  reliability  the engine lasts longer, for every team that uses it
"""
from __future__ import annotations

import heapq
import json
import random
import sqlite3
import zlib
from math import tanh

from . import development, rules
from .edits import SCORE_LIMIT, STAT_NAMES, score_per_point
from .queries import career_id, f1_teams, game_date, team_colours, team_names
from .rnd import _score, car_snapshot, engine_state

START_DEADLINE, END_DEADLINE = 11, 12  # Seasons_Deadlines: PreSeasonTestingStart and End
DAYS, HALF = 3, 4 * 3600  # seconds of running before and after lunch
CLOCK = (10, 15)  # when each half starts
LATEST = 3  # races into the season after which a test that was missed isn't made up any more
LONG, FAST, RELIABLE = "long", "fast", "reliability"
FOCUS = {LONG: ("Long runs", "Learn the parts on your car"), FAST: ("Fast laps", "Learn for your next car parts"), RELIABLE: ("Reliability", "Make your engine last longer")}
MOST_HALVES = 3  # half days for one driver: a day and a half
VERSION = 4  # of how a test is worked out. One that isn't in a save yet is run again if this has gone up
TYRES = {"C5": (0.0, 0.10, 14), "C4": (0.25, 0.08, 20), "C3": (0.55, 0.055, 32), "C2": (0.95, 0.04, 40), "C1": (1.35, 0.03, 46)}  # seconds slower, seconds lost per lap, laps in a set
WORN_OUT = 0.15  # more seconds per lap once a set is past its life
# name, seconds slower, how many times as likely to break, how much is learned about how long it lasts
POWER = {"lowest": ("Lowest", 0.9, 0.4, 0.7), "low": ("Low", 0.4, 0.65, 0.85), "normal": ("Normal", 0.0, 1.0, 1.0), "high": ("High", -0.2, 1.6, 1.15), "highest": ("Highest", -0.4, 2.6, 1.3)}
NORMAL = "normal"
# name, seconds slower, how fast the tyres wear, how many times as likely to spin, and to break
PUSH = {"easy": ("Easy", 0.9, 0.7, 0.4, 0.8), "normal": ("Normal", 0.35, 1.0, 1.0, 1.0), "flat": ("Flat out", 0.0, 1.3, 2.0, 1.25)}
MOST_LAPS = max(life for _, _, life in TYRES.values()) - 2  # at speed in one run, on the tyres that last longest
SPARE, FUEL_KG = 4, 1.9  # laps of fuel on top of those, for going out, coming back and a little over, and what a lap's worth weighs
STINT = MOST_HALVES * HALF  # a day and a half in seconds, for one driver
LEAST_LIFE = 3  # laps a used set needs to have left to go out again
SECRECY = {"race": "Until race 1 is over", "season": "All season", "off": "Never"}  # how long the other cars stay secret
CLOSE, BEHIND = 0.4, 1.0  # seconds a lap off the best at the test to look like a front runner, or like the midfield
SETS, WET = 35, "Intermediate"  # for each car over the whole test. One of them is a set of intermediates
LAP = 90.2  # a good lap of Bahrain for an average team on the softest tyre
FUEL = 0.032  # seconds per lap of fuel on board
OUT_LAP, IN_LAP = 24, 17  # seconds slower
CAR_PACE, ENGINE_PACE, MOST_APART = 0.055, 1.0, 1.6  # seconds per point of car, for the whole range of engines, and the most a team can be off the average
DRIVER_PACE = 0.022  # seconds per point of rating
FAILS, FAILS_NEW_RULES = 0.0011, 2.5  # chance per lap for an average engine, and how many times more in the first year of new ones
SPIN = 0.0004
KNOWN_PER_LAP, MOST_KNOWN = {LONG: 0.0018, FAST: 0.0006, RELIABLE: 0.0010}, 0.7
EXPERTISE_PER_LAP, RELIABILITY_PER_LAP = 0.045, 0.16  # in the game's score, for each lap of a day with that focus
DURABILITY = 15  # Parts_Enum_Stats
LASTS = ((0, 14), (1, 15), (2, 15))  # the engine's heat resistance, and the ERS and gearbox durability
FAULTS = ("Engine problem", "ERS problem", "Gearbox problem", "Overheating", "Hydraulic leak", "Electrical problem")


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def _tables(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_PreseasonPlan (Season INTEGER PRIMARY KEY, Days TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_PreseasonTests (Season INTEGER PRIMARY KEY, Data BLOB)")


def _now(con: sqlite3.Connection) -> tuple[int, int]:
    return con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()


def dates(con: sqlite3.Connection, season: int) -> tuple[int, int] | None:
    """(first day, last day) of a season's test."""
    if not _has_table(con, "Seasons_Deadlines") or not _has_table(con, "Staff_PerformanceStats"):
        return None
    found = dict(con.execute("SELECT DeadlineType, Day FROM Seasons_Deadlines WHERE SeasonID = ? AND DeadlineType IN (?, ?)", (season, START_DEADLINE, END_DEADLINE)))
    return (found[START_DEADLINE], found[END_DEADLINE]) if len(found) == 2 else None


# ---- who drives and what for ----

def _drivers(con: sqlite3.Connection) -> dict[int, list[dict]]:
    """{team: its race drivers and reserve, in that order}."""
    from .people import OVERALL_WEIGHTS, _person_name, overall
    teams: dict[int, list[dict]] = {t: [] for t in f1_teams(con)}
    if not _has_table(con, "Staff_PerformanceStats"):
        return teams
    skills: dict[int, dict[int, float]] = {}
    for staff, stat, value in con.execute("SELECT StaffID, StatID, Val FROM Staff_PerformanceStats"):
        skills.setdefault(staff, {})[stat] = value
    for staff, team, seat, first, last in con.execute("SELECT c.StaffID, c.TeamID, c.PosInTeam, b.FirstName, b.LastName FROM Staff_Contracts c JOIN Staff_GameData g ON g.StaffID = c.StaffID AND g.StaffType = 0 "
                                                      "JOIN Staff_BasicData b ON b.StaffID = c.StaffID WHERE c.ContractType = 0 AND c.PosInTeam BETWEEN 1 AND 3"):
        mine = skills.get(staff, {})
        if team in teams and all(s in mine for s in OVERALL_WEIGHTS):
            teams[team].append({"id": staff, "name": f"{_person_name(first)} {_person_name(last)}", "seat": seat, "rating": overall(mine), "control": mine[5]})
    return {t: sorted(d, key=lambda d: d["seat"]) for t, d in teams.items()}


def _usual(drivers: list[dict], day: int) -> list[int]:
    """Half a day each for the two race drivers, taking turns to go first."""
    pair = [d["id"] for d in drivers[:2]]
    return [] if not pair else [pair[day % len(pair)], pair[(day + 1) % len(pair)]]


def read_days(con: sqlite3.Connection, raw: object) -> list[dict]:
    """The player's plan as it was sent, checked. Raises ValueError if it can't be used."""
    mine = {d["id"] for d in _drivers(con).get(con.execute("SELECT TeamID FROM Player").fetchone()[0], [])}
    if not isinstance(raw, list) or len(raw) != DAYS:
        raise ValueError("the test has three days")
    days = []
    for d in raw:
        who = d.get("drivers") if isinstance(d, dict) else None
        if not isinstance(who, list) or len(who) != 2 or d.get("focus") not in FOCUS or not all(type(w) is int and w in mine for w in who):
            raise ValueError("every half day needs one of your drivers, and every day something to work on")
        if d.get("power", NORMAL) not in tuple(POWER):
            raise ValueError("that isn't an engine power you can choose")
        days.append({"focus": d["focus"], "power": d.get("power", NORMAL), "drivers": who})
    if len(mine) > 1 and _too_much(days):
        raise ValueError("a driver can do a day and a half at most")
    return days


def _too_much(days: list[dict]) -> bool:
    halves = [w for d in days for w in d["drivers"]]
    return any(halves.count(w) > MOST_HALVES for w in halves)


def read_sets(raw: object) -> dict[str, int] | None:
    """The tyres the player picked, checked, or None to leave it to the team. The intermediates always come with them."""
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != set(TYRES) or not all(type(n) is int and n >= 0 for n in raw.values()):
        raise ValueError("those aren't tyres you can pick")
    if sum(raw.values()) != SETS - 1:
        raise ValueError(f"you get {SETS - 1} sets of dry tyres, and that's {sum(raw.values())}")
    return {c: raw[c] for c in sorted(TYRES)}


def usual_sets(fast: int) -> dict[str, int]:
    """What the player's team orders if it's left to them, for this many days of fast laps."""
    mix = {"C1": 4 - fast, "C2": 7 - fast, "C4": 2 + 2 * fast, "C5": 1 + (fast > 0) + (fast > 2)}
    return {**{c: mix.get(c, SETS - 1 - sum(mix.values())) for c in sorted(TYRES)}}


def choose(con: sqlite3.Connection, season: int, days: list[dict], on_day: int, sets: dict[str, int] | None = None) -> list[str]:
    """Note the player's plan for the test. It has to be made before the test starts."""
    when = dates(con, season)
    if not when or season != _now(con)[1]:
        raise ValueError("there's no preseason test to plan")
    if on_day >= when[0]:
        raise ValueError("the test has started, so the plan can't change")
    _tables(con)
    text = json.dumps({"days": days, "sets": sets})
    old = con.execute("SELECT Days FROM F1Mod_PreseasonPlan WHERE Season = ?", (season,)).fetchone()
    if old and old[0] == text:
        return []
    con.execute("INSERT OR REPLACE INTO F1Mod_PreseasonPlan VALUES (?, ?)", (season, text))
    names = {d["id"]: d["name"] for team in _drivers(con).values() for d in team}
    tyres = ["Preseason tyres: " + (", ".join(f"{n} {c}" for c, n in sets.items() if n) if sets else "the team picks")]
    return tyres + [f"Preseason day {i}: {FOCUS[d['focus']][0].lower()}, {POWER[d.get('power', NORMAL)][0].lower()} engine power, " + (f"{names.get(d['drivers'][0], '?')} all day" if len(set(d["drivers"])) == 1 else " then ".join(names.get(w, "?") for w in d["drivers"]))
            for i, d in enumerate(days, 1)]


def _plan(con: sqlite3.Connection, season: int, mine: list[dict]) -> tuple[list[dict], bool, dict[str, int] | None]:
    """(the three days, whether the player chose them, the tyres they picked). A driver who has left since is replaced by the usual one."""
    row = con.execute("SELECT Days FROM F1Mod_PreseasonPlan WHERE Season = ?", (season,)).fetchone() if _has_table(con, "F1Mod_PreseasonPlan") else None
    plan = json.loads(row[0]) if row else None
    plan = {"days": plan, "sets": None} if isinstance(plan, list) else plan  # from before the tyres could be picked
    days = plan["days"] if plan else [{"focus": f, "drivers": _usual(mine, i)} for i, f in enumerate((RELIABLE, LONG, FAST))]
    here = {d["id"] for d in mine}
    days = [{"focus": d["focus"], "power": d.get("power", NORMAL), "drivers": [w if w in here else u for w, u in zip(d["drivers"] or _usual(mine, i), _usual(mine, i))]} for i, d in enumerate(days)]
    if len(mine) > 1 and _too_much(days):  # after someone has left
        days = [{**d, "drivers": _usual(mine, i)} for i, d in enumerate(days)]
    return days, bool(row), plan["sets"] if plan else None


def _rival_day(i: int, drivers: list[dict], team: dict, before: list[dict], new_rules: bool, rng: random.Random) -> dict:
    """What another team does with a day, decided the evening before. `before` has its earlier days, with what came of them."""
    weigh = dict(zip((RELIABLE, LONG, FAST), ((5, 3, 1), (2, 5, 2), (1, 3, 5))[i]))
    why = {RELIABLE: "Checking everything works", LONG: "Getting to know the car", FAST: "Looking for speed"}
    if team["lasts"] < 0.45:
        weigh[RELIABLE] *= 1.8
        why[RELIABLE] = "Worried about the engine"
    if new_rules:
        weigh[RELIABLE] *= 1.5
    if team["pace"] > 0.25:
        weigh[FAST] *= 1.6
        why[FAST] = "Slow so far, so working on speed"
    if before and before[-1]["lost"] > 60:
        weigh[RELIABLE] *= 3
        weigh[LONG] *= 1.5
        why |= {RELIABLE: "Lost time the day before, so making sure it lasts", LONG: "Catching up on laps after a bad day"}
    for d in before:
        weigh[d["focus"]] *= 0.55  # there's more to learn from something new
    focus = rng.choices(list(weigh), list(weigh.values()))[0]

    likes = dict(zip(POWER, {RELIABLE: (1, 2, 4, 2, 1), LONG: (0.5, 3, 5, 1.5, 0.5), FAST: (0.2, 1, 3, 4, 2)}[focus]))
    careful = (team["lasts"] < 0.45) + bool(before and before[-1]["lost"] > 60) - (team["lasts"] > 0.7) - (i == DAYS - 1)
    for step, level in enumerate(POWER):  # an engine that might not last is looked after, and a strong one is used
        likes[level] *= 1.5 ** ((2 - step) * careful)
    power = rng.choices(list(likes), list(likes.values()))[0]

    pair, had = [d["id"] for d in drivers[:2]], [w for d in before for w in d["drivers"]]
    if len(pair) < 2:
        return {"focus": focus, "power": power, "drivers": pair * 2, "why": why[focus]}
    laps = {w: sum(d["laps"].get(w, 0) for d in before) for w in pair}
    options, chances = [], []
    for first in pair + ([d["id"] for d in drivers[2:3]] if i < DAYS - 1 else []):
        for second in pair:
            used = had + [first, second]
            room = sum(MOST_HALVES - used.count(w) for w in pair)
            if any(used.count(w) > MOST_HALVES for w in used) or room < 2 * (DAYS - 1 - i):
                continue
            chance = 0.04 if first not in pair else 0.4 if first == second else 1.0
            for w in (first, second):  # whoever is behind on laps gets more of them
                if w in laps:
                    chance *= 2 ** ((sum(laps.values()) / 2 - laps[w]) / 50)
            options.append([first, second])
            chances.append(chance)
    return {"focus": focus, "power": power, "drivers": rng.choices(options, chances)[0], "why": why[focus]}


# ---- tyres ----

def _pick_tyres(team: dict, rng: random.Random) -> dict[str, int]:
    """The 35 sets another team orders before the test. In real life it's mostly the C3, so it is here too.

    A slow team wants soft tyres to work on speed, and one that needs laps on its engine wants hard ones that last."""
    fast, laps = 1 + (team["pace"] > 0.25), 2 * (team["lasts"] < 0.45)
    mix = {"C5": rng.randint(1, 2), "C4": rng.randint(1, 3) + 2 * fast, "C2": rng.randint(2, 6) + laps, "C1": rng.randint(0, 4) + laps}
    mix["C3"] = SETS - 1 - sum(mix.values())
    return {**{c: mix[c] for c in sorted(TYRES)}, WET: 1}


def _take_set(garage: dict, half: int, wanted: tuple[str, ...], laps: int, fresh: bool) -> dict:
    """The set of tyres for a run: a new one if this session still has some to use, else one with enough life left."""
    share = -(-sum(s["laps"] == 0 for s in garage["sets"]) // (2 * DAYS - half))  # what's left, split over the sessions to come
    if garage["half"] != half:
        garage.update(half=half, allowed=share)
    used = lambda c: [s for s in garage["sets"] if s["tyre"] == c and s["laps"] and s["laps"] + laps + 2 <= TYRES[c][2]]
    new = lambda c: [s for s in garage["sets"] if s["tyre"] == c and not s["laps"]] if garage["allowed"] > 0 else []
    for look in (new, used) if fresh else (used, new):
        for c in wanted:
            if look(c):
                found = look(c)[0]
                garage["allowed"] -= not found["laps"]
                return found
    # Nothing they wanted is left. A new set is better than one that's finished, even if it was meant for later
    life = lambda s: TYRES[s["tyre"]][2] - s["laps"]
    unused, longest = [s for s in garage["sets"] if not s["laps"]], max(garage["sets"], key=life)
    found = longest if life(longest) >= 6 and longest["laps"] or not unused else max(unused, key=life)
    garage["allowed"] -= not found["laps"]
    return found


# ---- how fast and how reliable everyone is ----

def _teams(con: sqlite3.Connection, season: int) -> dict[int, dict]:
    """{team: how far off the average it is in seconds, how likely its engine is to last (0 to 1), who makes the engine}."""
    newest: dict[tuple[int, int], dict] = {}
    for d in car_snapshot(con)["designs"]:
        newest[d["team"], d["part"]] = d
    engines = {m["id"]: m["stats"] for m in engine_state(con)}
    makers = dict(con.execute("SELECT TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ?", (season,)))
    share = lambda value, low, high: max(0.0, min(1.0, (value - low) / (high - low)))
    teams = {}
    for t in f1_teams(con):
        scores = [_score(d, None) for (team, _), d in newest.items() if team == t]
        s = engines.get(makers.get(t), {})
        heat = share(s.get("0-14", 70), 60, 80)
        teams[t] = {"car": sum(scores) / len(scores) if scores else None, "maker": makers.get(t),
                    "engine": 0.5 * share(s.get("0-10", 90), 80, 100) + 0.25 * share(s.get("0-6", 75), 50, 100) + 0.25 * heat,
                    "lasts": 0.35 * share(s.get("1-15", 60), 45, 75) + 0.35 * share(s.get("2-15", 60), 45, 75) + 0.3 * heat}
    known = [t["car"] for t in teams.values() if t["car"] is not None]
    car, engine = sum(known) / len(known) if known else 0, sum(t["engine"] for t in teams.values()) / len(teams)
    for t in teams.values():
        off = -((t["car"] - car if t["car"] is not None else 0) * CAR_PACE + (t["engine"] - engine) * ENGINE_PACE)
        t["pace"] = MOST_APART * tanh(off / MOST_APART)  # a car far off the scale is still only a car
    return teams


# ---- one day ----

def _next_run(focus: str, left: float, rng: random.Random) -> dict:
    """What a car goes out to do: laps at speed, the tyres it would like, fuel in laps, and how much the driver holds back."""
    if left < 3600 and rng.random() < 0.5:  # cooler track, low fuel: everyone has a go before the lights go out
        return {"laps": rng.randint(1, 3), "wants": ("C5", "C4", "C3"), "fresh": True, "fuel": rng.randint(4, 9), "easy": 0.0}
    if focus == LONG:
        if rng.random() < 0.75:
            laps = rng.randint(13, 22)
            return {"laps": laps, "wants": rng.choice((("C3", "C2", "C1"), ("C2", "C3", "C1"), ("C1", "C2", "C3"))), "fresh": True, "fuel": laps + rng.randint(5, 35), "easy": rng.uniform(0.7, 1.2)}
        return {"laps": rng.randint(4, 7), "wants": ("C3", "C2"), "fresh": False, "fuel": rng.randint(10, 20), "easy": 0.3}
    if focus == FAST:
        if rng.random() < 0.6:
            return {"laps": rng.randint(2, 4), "wants": rng.choice((("C4", "C3"), ("C3", "C4"), ("C3", "C4"))), "fresh": True, "fuel": rng.randint(5, 13), "easy": 0.0}
        return {"laps": rng.randint(7, 12), "wants": ("C3", "C2"), "fresh": rng.random() < 0.5, "fuel": rng.randint(14, 28), "easy": 0.4}
    return {"laps": rng.randint(9, 15), "wants": rng.choice((("C3", "C2"), ("C2", "C1", "C3"), ("C1", "C2", "C3"))), "fresh": rng.random() < 0.6, "fuel": rng.randint(20, 40), "easy": rng.uniform(0.9, 1.4)}


GARAGE = {LONG: (17, 34), FAST: (15, 30), RELIABLE: (15, 30)}  # minutes between runs


class Test:
    """A test as it goes. It can stop at any moment, take an order for the player's car and carry on.

    Every team has its own dice, so what the player does changes nothing for the others except the red flags."""

    def __init__(self, start: dict):
        numbered = lambda d: {int(k): v for k, v in d.items()}
        self.start, self.mine = start, start["mine"]
        self.teams, self.seats = numbered(start["cars"]), numbered(start["seats"])
        self.drivers = {d["id"]: d for seats in self.seats.values() for d in seats}
        self.rng = {t: random.Random(f"{start['seed']}-{t}") for t in self.seats}
        self.plans = {t: [dict(d) for d in start["plan"]] if t == self.mine else [] for t in self.seats}
        self.ordered = {t: {**start["sets"], WET: 1} if t == self.mine else _pick_tyres(self.teams[t], self.rng[t]) for t in self.seats}
        self.garages = {t: {"half": -1, "allowed": 0, "sets": [{"tyre": c, "laps": 0} for c, n in o.items() if c in TYRES for _ in range(n)]} for t, o in self.ordered.items()}
        self.past: dict[int, list[dict]] = {t: [] for t in self.seats}
        self.shy = {t: 0.0 if t == self.mine else self.rng[t].uniform(0.0, 0.6) for t in self.seats}  # how much the other teams hide by carrying fuel they don't need
        self.token = dict.fromkeys(self.seats, 0)  # only the newest thing planned for a car counts
        self.days: list[dict] = []
        self.orders: list[list] = []
        self.used = {d["id"]: 0.0 for d in self.seats.get(self.mine, [])}  # how long each of the player's drivers has had the car
        self.hands = bool(start.get("hands"))  # whether the player sends the car out, or the team does
        self.number = -1
        self.next_day()

    # ---- the days ----

    def next_day(self) -> None:
        self.number += 1
        self.at, self.closed, self.rest = 0.0, False, False
        self.runs, self.events, self.flags, self.now, self.queue, self.flag_ends = [], [], [], {}, [], 0.0
        self.wait, self.ready, self.calmed = None, 0.0, set()
        i = self.number
        self.hidden = {t: self.shy[t] * (1.0, 0.8, 0.45)[i] + self.rng[t].uniform(0, 0.15) for t in self.seats}
        for t, plan in self.plans.items():
            if t != self.mine:
                plan.append(_rival_day(i, self.seats[t], self.teams[t], self.past[t], self.start["new_rules"], self.rng[t]))
        self.driver, self.since = None, 0.0
        if self.used:
            self.driver = self._someone(self.plans[self.mine][i]["drivers"][0])
        for t in self.seats:
            if t != self.mine or not self.hands:
                self._next(t, self.rng[t].uniform(0, 900))

    def close_day(self) -> None:
        """Everybody comes in, and the day is written down."""
        while self.queue:
            self._step()
        self.at, self.closed, self.wait = 2.0 * HALF, True, None
        self._charge(self.at)
        runs = sorted(self.runs, key=lambda r: r[3])
        if self.mine in self.plans:
            self._what_we_did([r for r in runs if r[0] == self.mine])
        for t, plan in self.plans.items():
            done: dict[int, int] = {}
            for r in runs:
                if r[0] == t:
                    done[r[1]] = done.get(r[1], 0) + len(r[4])
            self.past[t].append({**plan[self.number], "laps": done, "lost": sum(e[4] for e in self.events if e[1] == t)})
        self.days.append({"runs": runs, "events": sorted(self.events), "flags": self.flags, "date": self.start["dates"][self.number], "table": _table(runs), "laps": {t: sum(len(r[4]) for r in runs if r[0] == t) for t in self.seats}})

    def _what_we_did(self, runs: list[list]) -> None:
        """The player's plan for the day becomes what the car really did."""
        if not runs or not self.hands:
            return
        most = lambda place: max({r[place] for r in runs}, key=lambda x: sum(len(r[4]) for r in runs if r[place] == x))
        self.plans[self.mine][self.number] = {"focus": most(7), "power": most(9), "drivers": list(dict.fromkeys(r[1] for r in runs))}

    @property
    def over(self) -> bool:
        return self.closed and self.number == DAYS - 1

    def finish(self) -> "Test":
        """The team runs whatever is left."""
        while True:
            if not self.closed:
                self.order({"do": "rest"})
                self.close_day()
            if self.over:
                return self
            self.next_day()

    # ---- what happens next ----

    def _next(self, team: int, t: float) -> None:
        self.token[team] += 1
        heapq.heappush(self.queue, (t, team, self.token[team]))

    def advance(self, t: float, halt: bool = False) -> bool:
        """Move the clock on. With `halt` it stops when the player's car comes back in, and returns True."""
        while self.queue and self.queue[0][0] <= t:
            before = self.now.get(self.mine)
            at = self._step()
            if halt and before and not self.now.get(self.mine):
                self.at = max(self.at, at)
                return True
        self.at = t
        return False

    def _step(self) -> float:
        t, team, token = heapq.heappop(self.queue)
        if token == self.token[team]:
            if self.now.get(team):
                self._lap_done(t, team, self.now[team])
            else:
                self._garage(t, team)
        return t

    @property
    def hands_on(self) -> bool:
        return self.hands and not self.rest

    def _garage(self, t: float, team: int) -> None:
        """A car that's due to go out."""
        rng, half, own = self.rng[team], 0 if t < HALF else 1, team == self.mine and self.hands_on
        ends = (half + 1) * HALF
        if own and not self.wait:
            return
        if t < self.flag_ends:
            return self._next(team, self.flag_ends + (5 if own else rng.uniform(5, 240)))
        if ends - t < (240 if own else 420):
            if half == 0:
                self._next(team, HALF + (5 if own else rng.uniform(5, 700)))
            else:
                self.wait = None if own else self.wait
            return
        if own:
            run, self.wait = self.wait, None
            self._swap(run["driver"], t)
            tyres = self._set(run["tyre"], run["new"])
            run = {"laps": min(run["laps"], self._reach(tyres)), "fuel": run["laps"] + SPARE, "easy": PUSH[run["push"]][1], "push": run["push"], "power": run["power"], "focus": run["focus"], "driver": run["driver"]}
        else:
            if half and team != self.mine and team not in self.calmed:
                self._after_lunch(team)
            plan = self.plans[team][self.number]
            run = _next_run(plan["focus"], 2 * HALF - t, rng)
            run |= {"driver": plan["drivers"][half], "push": NORMAL, "power": plan.get("power", NORMAL), "focus": plan["focus"]}
            if team == self.mine:
                if self.since < HALF <= t:
                    self._charge(HALF)
                run["driver"] = self._someone(run["driver"])
                self.driver = run["driver"]
            tyres = _take_set(self.garages[team], 2 * self.number + half, run["wants"], run["laps"], run["fresh"])
            run["laps"] = max(2, min(run["laps"], TYRES[tyres["tyre"]][2] - tyres["laps"] - 2))  # no further than the tyres go
        run |= {"start": round(t, 1), "done": [], "ends": ends, "part": "out", "left": run["laps"], "age": 0, "wear": 0.0, "learned": 0.0, "set": tyres, "tyre": tyres["tyre"], "worn": tyres["laps"]}
        self.now[team] = run
        self._lap(t, team, run)

    def _after_lunch(self, team: int) -> None:
        """Another team looks at its morning, and takes it easier or goes faster if it has to."""
        self.calmed.add(team)
        plan, levels = self.plans[team][self.number], list(POWER)
        lost, level = sum(e[4] for e in self.events if e[1] == team), levels.index(plan["power"])
        best = {r["team"]: r["best"] for r in reversed(_table(self.runs)) if r["best"]}
        if lost > 45 and level > 0:
            plan["power"], plan["why"] = levels[level - 1], plan["why"] + ", then easier on the engine after a bad morning"
        elif plan["focus"] == FAST and level < len(levels) - 1 and best and best.get(team, 1e9) - min(best.values()) > 1500:
            plan["power"], plan["why"] = levels[level + 1], plan["why"] + ", then more power after a slow morning"

    def _lap(self, t: float, team: int, run: dict) -> None:
        run["next"] = _lap(run, team, t, self.teams, self.drivers, self.hidden, self.rng[team])
        self._next(team, t + run["next"])

    def _stop(self, t: float, team: int, text: str, minutes: float, on_track: bool) -> float:
        """A car in trouble. Returns when it can go again."""
        self.events.append([round(t), team, self.now[team]["driver"], text, round(minutes)])
        if on_track and t > self.flag_ends:
            self.flag_ends = t + self.rng[team].uniform(6, 14) * 60
            self.flags.append([round(t), round(self.flag_ends)])
        return t + minutes * 60

    def _lap_done(self, t: float, team: int, run: dict) -> None:
        rng, push = self.rng[team], PUSH[run["push"]]
        run["done"].append(round(run["next"] * 1000))
        run["learned"] += POWER[run["power"]][3]
        back, ready = True, None
        if rng.random() < self.start["fails"] * POWER[run["power"]][2] * push[4] * (1.75 - 1.5 * self.teams[team]["lasts"]):
            on_track = run["part"] != "in" and rng.random() < 0.55
            back, ready = not on_track, self._stop(t, team, rng.choice(FAULTS), rng.uniform(35, 170), on_track)
        elif run["part"] == "timed" and rng.random() < SPIN * push[3] * (1.6 - self.drivers[run["driver"]]["control"] / 100):
            back, ready = False, self._stop(t, team, "Spun off", rng.uniform(20, 90), True)
        if ready is None and run["part"] != "in":
            if run["part"] == "timed":
                run["left"], run["age"], run["wear"] = max(0, run["left"] - 1), run["age"] + 1, run["wear"] + push[2]
            if team == self.mine and self.left(run["driver"], t) <= 0 and t < run["ends"] - 600:
                run["left"] = 0  # a day and a half is the most
            run["part"] = "timed" if run["left"] > 0 and t >= self.flag_ends and t < run["ends"] - 60 else "in"
            return self._lap(t, team, run)
        self.runs.append([team, run["driver"], run["tyre"], run["start"], run["done"], back, run["worn"], run["focus"], round(run["learned"], 2), run["power"]])
        run["set"]["laps"] += len(run["done"])
        self.now[team] = None
        if team == self.mine:
            self.ready = ready if ready is not None else t + rng.uniform(5, 9) * 60
            if self.hands_on:
                return
        self._next(team, ready if ready is not None else t + rng.uniform(*GARAGE[run["focus"]]) * 60)

    # ---- the player's car ----

    def _charge(self, t: float) -> None:
        if self.driver is not None:
            self.used[self.driver] += max(0.0, min(t, 2 * HALF) - self.since)
        self.since = t

    def _swap(self, driver: int, t: float) -> None:
        if driver != self.driver:
            self._charge(t)
            self.driver = driver

    def left(self, driver: int, t: float | None = None) -> float:
        """How many seconds of the test a driver can still have the car for."""
        if len(self.used) < 2:
            return float(DAYS * 2 * HALF)
        now = min(self.at if t is None else t, 2 * HALF)
        return max(0.0, STINT - self.used[driver] - (max(0.0, now - self.since) if driver == self.driver and not self.closed else 0))

    def _someone(self, wanted: int) -> int:
        """The driver asked for, or whoever has the most time left if theirs is up."""
        return wanted if self.left(wanted) > 300 else max(self.used, key=self.left)

    def _reach(self, tyres: dict) -> int:
        """The longest run a set is good for, with the laps out and in."""
        return max(1, TYRES[tyres["tyre"]][2] - tyres["laps"] - 2)

    def _set(self, tyre: str, new: bool) -> dict | None:
        found = [s for s in self.garages[self.mine]["sets"] if s["tyre"] == tyre and (s["laps"] == 0) == new and TYRES[tyre][2] - s["laps"] >= LEAST_LIFE + 2]
        return min(found, key=lambda s: s["laps"], default=None)

    def order(self, raw: dict, again: bool = False) -> None:
        """Do what the player says, now. Raises ValueError if it can't be done. `again` is for an order that was fine when it was given."""
        what, run = raw.get("do"), self.now.get(self.mine)
        if self.closed:
            raise ValueError("the day is over")
        if what == "send":
            order = {k: raw.get(k) for k in ("driver", "tyre", "new", "laps", "power", "push", "focus")}
            if type(order["driver"]) is not int or order["driver"] not in self.used or order["tyre"] not in tuple(TYRES) or type(order["new"]) is not bool or type(order["laps"]) is not int or not 1 <= order["laps"] <= MOST_LAPS \
                    or order["power"] not in tuple(POWER) or order["push"] not in tuple(PUSH) or order["focus"] not in tuple(FOCUS):
                raise ValueError("that isn't a run the car can do")
            if run:
                raise ValueError("the car is still out")
            if self.left(order["driver"]) <= 300:
                raise ValueError(f"{self.drivers[order['driver']]['name']} has had the car for a day and a half, which is the most")
            tyres = self._set(order["tyre"], order["new"])
            if not tyres:
                raise ValueError(f"there's no {'new' if order['new'] else 'used'} set of {order['tyre']} left to use")
            if order["laps"] > self._reach(tyres) and not again:
                raise ValueError(f"that's fuel for {order['laps']} laps, and those {order['tyre']} tyres only last {self._reach(tyres)}")
            if 2 * HALF - max(self.at, self.ready, self.flag_ends) < 240:
                raise ValueError("there isn't enough time left today")
            self.hands, self.rest, self.wait = True, False, order
            self._next(self.mine, max(self.at + 1, self.ready, self.flag_ends + 5))
            raw = {"do": what, **order}
        elif what == "hold":
            self.wait = None
        elif what == "in":
            if not run:
                raise ValueError("the car isn't out")
            run["left"] = 0
        elif what == "set":
            if not run:
                raise ValueError("the car isn't out")
            if raw.get("power", NORMAL) not in tuple(POWER) or raw.get("push", NORMAL) not in tuple(PUSH):
                raise ValueError("the car can't do that")
            run["power"] = raw.get("power", run["power"])
            if "push" in raw:
                run["push"], run["easy"] = raw["push"], PUSH[raw["push"]][1]
            raw = {k: raw[k] for k in ("do", "power", "push") if k in raw}
        elif what in ("rest", "hands"):  # the team takes over for today, or until it's told otherwise
            if what == "hands":
                if type(raw.get("on")) is not bool:
                    raise ValueError("that isn't something the car can do")
                self.hands, self.rest = raw["on"], False
            else:
                self.rest = True
            self.wait = None
            if self.mine in self.seats and not run:
                if self.hands_on:
                    self.token[self.mine] += 1
                else:
                    self._next(self.mine, max(self.at, self.ready) + self.rng[self.mine].uniform(30, 300))
            raw = {k: raw[k] for k in ("do", "on") if k in raw}
        else:
            raise ValueError("that isn't something the car can do")
        self.orders.append([self.number, self.at, raw])

    @classmethod
    def again(cls, start: dict, orders: list[list], day: int, at: float, closed: bool) -> "Test":
        """A test as it was left, worked out again from its orders."""
        test = cls(start)

        def go_to(number: int) -> None:
            while test.number < number:
                if not test.closed:
                    test.close_day()
                test.next_day()
        for number, t, order in orders:
            go_to(number)
            test.advance(t)
            test.order(order, again=True)
        go_to(day)
        if closed:
            test.close_day()
        else:
            test.advance(at)
        return test

    # ---- showing it ----

    def _out(self) -> list[list]:
        """The runs going on now, written like the finished ones."""
        return [[t, r["driver"], r["tyre"], r["start"], r["done"], False, r["worn"], r["focus"], r["learned"], r["power"]] for t, r in self.now.items() if r]

    def look(self) -> dict:
        """What the live timing screen shows. Nothing here gives away what is still to come, or another team's settings."""
        runs, t, mine = self.runs + self._out(), self.at, self.mine
        out = {r["driver"] for r in self.now.values() if r}
        rows, run, info = _table(runs), self.now.get(mine), self.start["teams"]
        best = rows[0]["best"] if rows else None
        name = lambda team: info[str(team)]["name"]
        state = "over" if self.closed else "track" if run else "waiting" if self.wait else "repair" if any(e[1] == mine for e in self.events) and self.ready - t > 540 else "garage"
        car = {"state": state, "driver": self.drivers[run["driver"] if run else self.driver]["name"], "ready": clock(min(self.ready, 2 * HALF)) if self.ready > t else ""}
        if run:
            car |= {"tyre": run["tyre"], "lap": run["age"] + (run["part"] == "timed"), "of": run["age"] + run["left"], "part": run["part"], "power": run["power"], "push": run["push"], "focus": FOCUS[run["focus"]][0], "worn": run["worn"] + len(run["done"]),
                    "life": TYRES[run["tyre"]][2], "tyre_left": life_left(run["tyre"], run["worn"] + len(run["done"])), "times": [lap_time(ms) for ms in run["done"][1:][-6:]], "coming": run["left"] == 0}
        done = [r for r in self.runs if r[0] == mine][-4:]
        plans = {k: p[:self.number + 1] for k, p in self.plans.items()}
        got = _rewards([*self.days, *([] if self.closed else [{"runs": runs}])], plans, self.teams)
        return {"day": self.number + 1, "days": DAYS, "date": self.start["dates"][self.number], "clock": clock(t), "half": "Morning" if t < HALF else "Afternoon", "part": round(t / 2 / HALF, 4), "closed": self.closed, "over": self.over,
                "flag": t < self.flag_ends and not self.closed, "hands": self.hands_on, "car": car,
                "news": [{"at": clock(e[0]), "team": name(e[1]), "colour": info[str(e[1])]["colour"], "yours": e[1] == mine, "text": f"{self.drivers[e[2]]['name']}: {e[3].lower()}"} for e in sorted(self.events)[-3:][::-1]],
                "rows": [{"driver": self.drivers[r["driver"]]["name"], "team": name(r["team"]), "colour": info[str(r["team"])]["colour"], "yours": r["team"] == mine, "time": lap_time(r["best"]), "gap": f"+{(r['best'] - best) / 1000:.3f}" if i and r["best"] else "",
                          "tyre": r["tyre"], "laps": r["laps"], "out": r["driver"] in out} for i, r in enumerate(rows)],
                "drivers": [{"id": d["id"], "name": d["name"], "left": round(self.left(d["id"]) / 60), "laps": sum(len(r[4]) for day in [*self.days, *([] if self.closed else [{"runs": runs}])] for r in day["runs"] if r[1] == d["id"])} for d in self.seats[mine]],
                "sets": {c: {"new": sum(s["tyre"] == c and not s["laps"] for s in self.garages[mine]["sets"]), "used": sum(s["tyre"] == c and s["laps"] > 0 and TYRES[c][2] - s["laps"] >= LEAST_LIFE + 2 for s in self.garages[mine]["sets"]),
                             "life": TYRES[c][2], "best": self._reach(self._set(c, False)) if self._set(c, False) else 0,
                             "worn": [{"left": life_left(c, s["laps"]), "ok": TYRES[c][2] - s["laps"] >= LEAST_LIFE + 2} for s in sorted(self.garages[mine]["sets"], key=lambda s: s["laps"]) if s["tyre"] == c and s["laps"]]} for c in sorted(TYRES)},
                "recent": [{"driver": self.drivers[r[1]]["name"], "tyre": r[2], "laps": len(r[4]), "tyre_left": life_left(r[2], r[6] + len(r[4])), "best": lap_time(min(_fast_laps(r), default=None)), "average": lap_time(round(sum(_fast_laps(r)) / len(_fast_laps(r)))) if _fast_laps(r) else "No time"} for r in done[::-1]],
                "gains": gains(json.loads(json.dumps({"mine": mine, "rewards": got, "teams": info, "makers": self.start["makers"]})))}

    def result(self) -> dict:
        """The finished test."""
        plans, days = self.plans, self.days
        ran = {r[1] for d in days for r in d["runs"]} | {w for p in plans.values() for d in p for w in d["drivers"]}
        found = {"version": VERSION, "season": self.start["season"], "mine": self.mine, "days": days, "plans": plans, "ordered": self.ordered, "plan": plans.get(self.mine, []), "teams": self.start["teams"],
                 "drivers": {i: self.drivers[i]["name"] for i in ran}, "makers": self.start["makers"], "table": _table([r for d in days for r in d["runs"]]), "long": _long_runs(days),
                 "laps": {t: sum(d["laps"][t] for d in days) for t in plans}, "rewards": _rewards(days, plans, self.teams)}
        return json.loads(json.dumps(found))  # as it will be after it has been stored


def life_left(tyre: str, laps: int) -> int:
    """How much of a set's life is left, in percent: 100 for a new one."""
    return max(0, round(100 * (1 - laps / TYRES[tyre][2])))


def _lap(run: dict, team: int, t: float, teams: dict, drivers: dict, hidden: dict, rng: random.Random) -> float:
    if run["part"] != "timed":
        return LAP + (OUT_LAP if run["part"] == "out" else IN_LAP) + rng.uniform(-2, 5)
    slower, wears, life = TYRES[run["tyre"]]
    age, worn = run["age"], run["wear"] + run["worn"]
    heat = 0.45 * (1 - abs(t - HALF) / HALF) + 0.35 * (1 - t / HALF / 2)  # hot around lunch, dusty in the morning, best in the last hour
    lap = LAP + teams[team]["pace"] - (drivers[run["driver"]]["rating"] - 85) * DRIVER_PACE + slower + wears * worn + WORN_OUT * max(0, worn - life) + POWER[run["power"]][1] + max(0, run["fuel"] - age) * FUEL + run["easy"] + hidden[team] + heat
    lap += abs(rng.gauss(0, 0.22))
    return lap + (rng.uniform(0.4, 2.5) if rng.random() < 0.06 else 0)  # held up


# ---- the whole test ----

def _fast_laps(run: list) -> list[int]:
    """A run's laps at speed: without the one out of the pits, and the one back in if it got there."""
    return run[4][1:-1] if run[5] else run[4][1:]


def _table(runs: list[list]) -> list[dict]:
    """Every driver's best lap and number of laps, fastest first."""
    rows: dict[int, dict] = {}
    for team, driver, tyre, _, laps, back, *_ in runs:
        row = rows.setdefault(driver, {"driver": driver, "team": team, "best": None, "tyre": "", "laps": 0})
        row["laps"] += len(laps)
        best = min(_fast_laps([0, 0, 0, 0, laps, back]), default=None)
        if best is not None and (row["best"] is None or best < row["best"]):
            row["best"], row["tyre"] = best, tyre
    return sorted(rows.values(), key=lambda r: (r["best"] is None, r["best"] or 0, -r["laps"]))


def _long_runs(days: list[dict]) -> list[dict]:
    """Each team's race pace: the average of its longest runs, as if they were all on new C3s."""
    found: dict[int, list[float]] = {}
    longest: dict[int, int] = {}
    for r in (r for d in days for r in d["runs"]):
        longest[r[0]] = max(longest.get(r[0], 0), len(_fast_laps(r)))
    for team, _, tyre, _, laps, back, worn, *_ in (r for d in days for r in d["runs"]):
        quick = _fast_laps([0, 0, 0, 0, laps, back])
        if len(quick) >= min(12, max(8, longest[team])):  # shorter runs are done with less fuel
            middle = sorted(quick)[:max(6, len(quick) * 3 // 4)]  # leaves out traffic
            found.setdefault(team, []).append(sum(middle) / len(middle) / 1000 - TYRES[tyre][0] - TYRES[tyre][1] * worn + TYRES["C3"][0])
    rows = [{"team": t, "pace": round(sum(sorted(p)[:max(1, len(p) // 2)]) / max(1, len(p) // 2), 3), "runs": len(p)} for t, p in found.items()]
    return sorted(rows, key=lambda r: r["pace"])


def _rewards(days: list[dict], plans: dict[int, list[dict]], teams: dict[int, dict]) -> dict:
    """What every team gets: {"known": {team: share}, "expertise": {team: points}, "lasts": {maker: points}}."""
    known, learned, lasts, users = {}, {}, {}, {}
    for t, plan in plans.items():
        # What each lap was for. The player can change that from run to run; a run without a note follows the day's plan
        runs = [(len(r[4]), *(r[7:9] if len(r) > 8 else (p["focus"], len(r[4]) * POWER[p.get("power", NORMAL)][3]))) for d, p in zip(days, plan) for r in d["runs"] if r[0] == t]
        known[t] = round(min(MOST_KNOWN, sum(n * KNOWN_PER_LAP[focus] for n, focus, _ in runs)), 3)
        learned[t] = round(sum(n for n, focus, _ in runs if focus == FAST) * EXPERTISE_PER_LAP, 1)
        users.setdefault(teams[t]["maker"], []).append(sum(worth for _, focus, worth in runs if focus == RELIABLE) * RELIABILITY_PER_LAP)
    for maker, points in users.items():
        if maker is not None:
            lasts[maker] = round(sum(points) / len(points) / 2 + max(points) / 2, 1)  # a team alone with its engine learns as much as four that share one
    return {"known": known, "expertise": learned, "lasts": lasts}


def begin(con: sqlite3.Connection, days: list[dict] | None = None, sets: dict[str, int] | None = None, hands: bool = False) -> dict:
    """Everything a test starts from, taken from the save once so nothing that changes there later matters."""
    season = _now(con)[1]
    first, _ = dates(con, season)
    teams, everyone = _teams(con, season), {t: d for t, d in _drivers(con).items() if d}
    mine = con.execute("SELECT TeamID FROM Player").fetchone()[0]
    names, colours, makers = team_names(con), team_colours(con), {m: n for m, n, _ in development.makers(con)}
    new_rules = rules.rule(con, season)[0] == rules.OVERHAUL
    if days is None:
        days, _, sets = _plan(con, season, everyone.get(mine, []))
    start = {"season": season, "seed": f"{career_id(con)}-{season}", "mine": mine, "hands": hands, "new_rules": new_rules, "fails": FAILS * (FAILS_NEW_RULES if new_rules else 1), "plan": days,
             "sets": sets or usual_sets(sum(d["focus"] == FAST for d in days)), "cars": teams, "seats": everyone, "makers": makers, "dates": [f"{game_date(first + i):%d %b}".lstrip("0") for i in range(DAYS)],
             "teams": {t: {"name": names[t].strip(), "colour": colours.get(t, "#888888"), "maker": makers.get(teams[t]["maker"], "")} for t in everyone}}
    return json.loads(json.dumps(start))


def run(con: sqlite3.Connection) -> dict:
    """The test of the season the save is in, run by the team. The same save always gives the same test."""
    return Test(begin(con)).finish().result()


# ---- keeping it ----

def stored(con: sqlite3.Connection, season: int) -> dict | None:
    row = con.execute("SELECT Data FROM F1Mod_PreseasonTests WHERE Season = ?", (season,)).fetchone() if _has_table(con, "F1Mod_PreseasonTests") else None
    return json.loads(zlib.decompress(row[0])) if row else None


def seasons(con: sqlite3.Connection) -> list[int]:
    return [s for (s,) in con.execute("SELECT Season FROM F1Mod_PreseasonTests ORDER BY Season DESC")] if _has_table(con, "F1Mod_PreseasonTests") else []


def state(con: sqlite3.Connection) -> str:
    """plan (before the test), running, due (over, not in the save yet), done, or none."""
    day, season = _now(con)
    when = dates(con, season)
    if season in seasons(con):
        return "done"
    if not when:
        return "none"
    if day < when[0]:
        return "plan"
    if day <= when[1]:
        return "running"
    return "due" if _raced(con) < LATEST else "none"


def phase(con: sqlite3.Connection) -> str:
    """What's known about the other cars: nothing (before the test), the test (after), what the races showed (season), or none.
    A save can't tell that a test has been run live until it's put in there, so "before" can turn out to be "after"."""
    now = state(con)
    return "none" if now == "none" else "season" if _raced(con) else "after" if now == "done" else "before"


def _raced(con: sqlite3.Connection) -> int:
    return con.execute("SELECT COUNT(*) FROM Races WHERE SeasonID = ? AND State = 2", (_now(con)[1],)).fetchone()[0]


def can_run(con: sqlite3.Connection) -> bool:
    """Whether the player can still run this season's test: until the first race, or until it's in the save."""
    return state(con) in ("plan", "running", "due") and not _raced(con)


def too_late(con: sqlite3.Connection) -> bool:
    """The first race is over and the test isn't in the save, so the team has to have run it."""
    return due(con) and _raced(con) > 0


def secret(phase: str, mode: str) -> bool:
    """Whether the other cars are secret now, for what the player chose."""
    return mode != "off" and (phase in ("before", "after") or mode == "season" and phase == "season")


def due(con: sqlite3.Connection) -> bool:
    return state(con) == "due"


def _learn_parts(con: sqlite3.Connection, known: dict[int, float]) -> None:
    for team, share in known.items():
        con.execute("UPDATE Parts_Designs SET PartKnowledge = MAX(PartKnowledge, ?) WHERE PartType BETWEEN 3 AND 8 AND DesignID IN (SELECT DesignID FROM Parts_CarLoadout WHERE TeamID = ?)", (share, team))


def _learn_car(con: sqlite3.Connection, learned: dict[int, float]) -> None:
    for team, points in learned.items():
        con.execute("UPDATE Parts_TeamExpertise SET Expertise = Expertise + ? WHERE TeamID = ? AND PartType BETWEEN 3 AND 8 AND PartStat != ?", (points, team, DURABILITY))


def _lasts_longer(con: sqlite3.Connection, lasts: dict[int, float]) -> list[dict]:
    plan = []
    for maker, name, masters in development.makers(con):
        points, changes = lasts.get(maker, 0), []
        for part, stat in LASTS if points else ():
            shown, score = development._stat(con, masters[part], stat)
            if score <= SCORE_LIMIT[0]:
                continue  # below the bottom of the game's scale, where any gain would jump to its start
            after = development._to_shown(part, stat, shown, score, score + points)
            if after > shown:
                changes.append({"part_type": part, "stat": stat, "label": "Thermal resistance" if part == 0 else STAT_NAMES[part, stat], "before": shown, "after": after, "note": "preseason test"})
        if changes:
            plan.append({"maker_id": maker, "name": name, "changes": changes})
    if not plan:
        return []
    groups = development._apply_plan(con, plan)
    masters_of = {m: masters for m, _, masters in development.makers(con)}
    for p in plan:
        for team, _ in development._customers(con, p["maker_id"]):
            development._copy_to_customer(con, masters_of[p["maker_id"]], team)
    return groups


def carry_out(con: sqlite3.Connection, kept: dict | None = None) -> list[dict]:
    """Put a finished test in the save and hand out what was learned. `kept` is the test as the player already saw it."""
    if not due(con):
        return []
    season = _now(con)[1]
    result = kept if kept and kept["season"] == season else run(con)
    _tables(con)
    got = {k: {int(i): v for i, v in values.items()} for k, values in result["rewards"].items()}
    if _has_table(con, "Parts_CarLoadout"):
        _learn_parts(con, got["known"])
    if _has_table(con, "Parts_TeamExpertise"):
        _learn_car(con, got["expertise"])
    engines = _lasts_longer(con, got["lasts"])
    con.execute("INSERT OR REPLACE INTO F1Mod_PreseasonTests VALUES (?, ?)", (season, zlib.compress(json.dumps(result, separators=(",", ":")).encode(), 9)))
    con.execute("DELETE FROM F1Mod_PreseasonPlan WHERE Season <= ?", (season,))
    return [{"heading": f"{season} preseason test", "changes": gains(result)}, *engines]


# ---- showing it ----

def gains(result: dict) -> list[str]:
    """What the player's team got, in words."""
    mine, got = str(result["mine"]), result["rewards"]
    if mine not in result["teams"]:
        return []
    maker = result["teams"][mine]["maker"]
    points = next((got["lasts"].get(i, 0) for i, n in result["makers"].items() if n == maker), 0)
    lines = [f"You know {got['known'][mine]:.0%} about the parts on your car"]
    if got["expertise"][mine]:
        lines.append(f"+{got['expertise'][mine]:g} expertise for every part of your next designs")
    if points / score_per_point(1, DURABILITY) >= 0.05:
        lines.append(f"The {maker} engine lasts longer: about +{points / score_per_point(1, DURABILITY):.1f} ERS and gearbox durability")
    return lines


def summary(result: dict, hush: bool = False) -> dict:
    """Everything but the laps themselves, ready to show. With `hush`, only what could be seen from outside the garages."""
    team = lambda t: {"name": result["teams"][str(t)]["name"], "colour": result["teams"][str(t)]["colour"], "yours": t == result["mine"]}

    def table(rows: list[dict]) -> list[dict]:
        best = rows[0]["best"] if rows else None
        return [{**team(r["team"]), "driver": result["drivers"][str(r["driver"])], "time": lap_time(r["best"]), "gap": f"+{(r['best'] - best) / 1000:.3f}" if i and r["best"] else "", "tyre": r["tyre"], "laps": r["laps"]}
                for i, r in enumerate(rows)]
    days = [{"date": d["date"], "table": table(d["table"]), "stops": [{"at": clock(e[0]), **team(e[1]), "driver": result["drivers"][str(e[2])], "what": e[3], "lost": e[4]} for e in d["events"]], "flags": len(d["flags"])}
            for d in result["days"]]
    most = sorted(result["laps"].items(), key=lambda x: -x[1])
    who = lambda d: [result["drivers"].get(str(w), "?") for w in dict.fromkeys(d["drivers"])]
    return {"season": result["season"], "days": days, "tyres": _tyres_used(result), "teams": [{**team(int(t)), "days": [{"focus": FOCUS[d["focus"]][0], "power": "" if hush and int(t) != result["mine"] else POWER[d.get("power", NORMAL)][0], "drivers": who(d), "why": "" if hush else d.get("why", "")} for d in plan]} for t, plan in result["plans"].items()], "table": table(result["table"]), "looks": [{**team(r.pop("team")), **r} for r in _looks(result)],
            "laps": [{**team(int(t)), "laps": n, "each": [d["laps"][t] for d in result["days"]]} for t, n in most], "gains": gains(result),
            "plan": [{"focus": FOCUS[d["focus"]][0], "power": POWER[d.get("power", NORMAL)][0], "drivers": who(d)} for d in result["plan"]]}


def _looks(result: dict) -> list[dict]:
    """How good every car looked at the test, best first: race pace from its longest runs, and its fastest lap."""
    best: dict[int, float] = {}
    for r in result["table"]:
        if r["best"]:
            best[r["team"]] = min(best.get(r["team"], 1e9), r["best"] / 1000)
    pace = {r["team"]: r["pace"] for r in result["long"]}
    quick, steady = min(best.values(), default=0), min(pace.values(), default=0)
    rows = []
    for t in map(int, result["teams"]):
        lap, race = best[t] - quick if t in best else None, pace[t] - steady if t in pace else None
        known = [(w, g) for w, g in ((0.4, lap), (0.6, race)) if g is not None]  # points are won in races, so that counts more
        rows.append({"team": t, "lap": None if lap is None else round(lap, 2), "race": None if race is None else round(race, 2), "off": sum(w * g for w, g in known) / sum(w for w, _ in known) if known else 1e9,
                     "laps": result["laps"][str(t)], "lost": sum(e[4] for d in result["days"] for e in d["events"] if e[1] == t)})
    rows.sort(key=lambda r: r["off"])
    first = rows[0]["off"] if rows else 0
    for r in rows:
        off = r.pop("off") - first
        r["place"] = "Front runner" if off < CLOSE else "Midfield" if off < BEHIND else "Back of the grid"
    return rows


def _tyres_used(result: dict) -> list[dict]:
    """The sets each team ordered, and how many new ones went on in each session."""
    rows = []
    for t, ordered in result["ordered"].items():
        new = [[sum(r[0] == int(t) and r[6] == 0 and (r[3] >= HALF) == bool(half) for r in d["runs"]) for half in (0, 1)] for d in result["days"]]
        rows.append({"name": result["teams"][t]["name"], "colour": result["teams"][t]["colour"], "yours": int(t) == result["mine"], "ordered": ordered, "new": new, "left": sum(ordered.values()) - sum(map(sum, new))})
    return sorted(rows, key=lambda r: not r["yours"])


def lap_time(ms: int | None) -> str:
    return "No time" if ms is None else f"{ms // 60000}:{ms % 60000 / 1000:06.3f}"


def clock(seconds: float) -> str:
    half = 0 if seconds < HALF else 1
    minutes = int(seconds - half * HALF) // 60
    return f"{CLOCK[half] + minutes // 60}:{minutes % 60:02d}"


def replay(result: dict) -> dict:
    """What the live timing screen needs."""
    return {"season": result["season"], "mine": result["mine"], "half": HALF, "clock": CLOCK, "teams": result["teams"], "drivers": result["drivers"],
            "days": [{**{k: d[k] for k in ("date", "events", "flags")}, "runs": [r[:7] for r in d["runs"]]} for d in result["days"]]}


def latest(con: sqlite3.Connection, kept: dict | None = None, season: int | None = None) -> dict | None:
    """The test to show: the one asked for, else this season's if it's been run, else the last one there was."""
    current, had = _now(con)[1], seasons(con)
    if kept and kept["season"] == current and current not in had and season in (None, current):
        return kept
    wanted = season if season in had else had[0] if had else None
    return stored(con, wanted) if wanted is not None else None


def view(con: sqlite3.Connection, kept: dict | None = None, season: int | None = None, mode: str = "off", live: bool = False) -> dict:
    """The preseason page: the plan before the test, and the results after it. `live` means one is going on now."""
    current, now = _now(con)[1], state(con)
    when = dates(con, current)
    mine = _drivers(con).get(con.execute("SELECT TeamID FROM Player").fetchone()[0], [])
    days, chosen, sets = _plan(con, current, mine)
    result = latest(con, kept, season)
    had = seasons(con)
    fresh = bool(kept and kept["season"] == current and current not in had)  # run, but not in the save yet
    return {"state": now, "live": live, "open": bool(mine) and can_run(con) and not fresh and not live, "again": fresh and can_run(con), "fresh": fresh, "season": current, "dates": [f"{game_date(d):%d %b %Y}".lstrip("0") for d in when] if when else [], "chosen": chosen, "days": days, "sets": sets, "usual": [usual_sets(n) for n in range(DAYS + 1)], "dry": SETS - 1,
            "power": [{"key": k, "name": v[0], "about": "" if k == NORMAL else f"{abs(v[1]):.1f}s a lap {'slower' if v[1] > 0 else 'quicker'}, breaks {'less' if v[2] < 1 else 'more'} often"} for k, v in POWER.items()], "most": MOST_HALVES if len(mine) > 1 else 2 * DAYS,
            "drivers": [{"id": d["id"], "name": d["name"], "role": "Reserve" if d["seat"] == 3 else "Driver"} for d in mine],
            "focus": [{"key": k, "name": n, "about": a} for k, (n, a) in FOCUS.items()],
            "seasons": ([current] if fresh else []) + had, "result": summary(result, result["season"] == current and secret(phase(con), mode)) if result else None,
            "secret": {"mode": mode, "modes": [{"key": k, "name": n} for k, n in SECRECY.items()], "on": secret(phase(con), mode)}}
