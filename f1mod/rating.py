"""How good a driver has been, with the car taken out of it. Every race gets a grade, and a season is the average of them.

The hard part is that a result is part driver and part car. Two things tell them apart:

* Teammates have the same car, so the gap between them is down to the drivers.
* Drivers change teams. If A beats B in one car and B beats C in another, that says something about A and C too.

So every result is written as: that day's average + the car + the driver, and the values that fit all races best are
found by going round and round (fix the cars, work out the drivers, fix the drivers, work out the cars). Values with
few races behind them are pulled towards average, so one lucky day doesn't make a star.

A fast car with two good drivers looks just like a very fast car. Sharing that credit out favours drivers in top teams,
so the car gets most of it (CAR is small). Using the car's own stats instead was tried and made ratings worse: they are
too rough a measure of real pace, and the drivers got the blame for the difference.

Each race is then judged against two baselines. The car's is what an average driver would do in it. The teammate's is
what an average driver would do against that teammate, so beating a great driver counts for more than beating a weak one,
like strength of schedule in the NFL. The mark is how far above or below the baseline the driver got.
"""
from __future__ import annotations

import math
from collections import defaultdict
from statistics import NormalDist, mean, median, pstdev

from .results import seconds

# How much each part counts. `mate` is the share of race and qualifying judged against the teammate instead of the car.
PARTS = {"race": "Race", "qualifying": "Qualifying", "consistency": "Consistency", "wet": "Wet", "overtaking": "Overtaking", "defending": "Defending"}
WEIGHTS = {"race": 40, "qualifying": 25, "consistency": 10, "wet": 10, "overtaking": 10, "defending": 5}
MATE_SHARE = 50
MISTAKE = 2.0  # what throwing a race away costs that race's grade, in steps of one typical gap between drivers
PENALTY = {"mistake": MISTAKE, "unknown": MISTAKE / 2, "car": 0.0, "contact": 0.0}  # unknown: most turn out to be mistakes
CAR, CAREER, SEASON, UPGRADE = 3, 10, 30, 12  # how many races' worth of doubt each value starts with
BLOCK = 6  # races after which a team's car is allowed to have changed
ENOUGH = 3  # races before a driver is ranked
ROUNDS = 40
QUALI_CUT = 4.0  # further from average than this is a ruined lap, not pace
LAP = 1.5  # turns 1% of a qualifying lap into the same size of step as _spread, so seasons with and without lap times mix


def grade(z: float | None) -> float | None:
    """A distance from the average driver as a mark out of 10. Average is 6.5, and it flattens out towards both ends."""
    return None if z is None else 10 / (1 + math.exp(-(0.62 + 0.62 * z)))


def _mean(values) -> float | None:
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def _spread(place: int, of: int) -> float:
    """A place as a distance from midfield, where first and second are further apart than tenth and eleventh."""
    return NormalDist().inv_cdf(1 - (min(place, of) - 0.5) / of)


def _place(level: float, of: int) -> float:
    """The other way round: a distance from midfield as a place."""
    return max(1.0, min(float(of), (1 - NormalDist().cdf(level)) * of + 0.5))


def _laps(qualifying: list[dict]) -> dict[int, float]:
    """How much faster than the average driver everyone lapped in qualifying, in % of a lap.

    It's the average of their Q1, Q2 and Q3 laps, after taking out how much quicker each part was for the same drivers.
    Without that, reaching Q3 on a faster track would look like skill. Checked on 328 teammate gaps from 30 weekends:
    this matches the drivers' hidden skill better than their places, their best lap or Q1 alone.
    """
    laps = [(q["driver_id"], part, 100 * math.log(t)) for q in qualifying for part, t in enumerate(map(seconds, q.get("times") or [])) if t]
    drivers, parts = ({x[i]: 0.0 for x in laps} for i in (0, 1))
    middle = _mean(x[2] for x in laps)
    for _ in range(ROUNDS if laps else 0):
        for p in parts:
            parts[p] = mean(x - middle - drivers[d] for d, q, x in laps if q == p)
        for d in drivers:
            drivers[d] = mean(x - middle - parts[p] for e, p, x in laps if e == d)
    if len(drivers) < 3:
        return {}
    middle = median(drivers.values())
    return {d: middle - v for d, v in drivers.items()}


def _rows(weekends: list[dict]) -> list[dict]:
    """One row for every driver in every race, with how well both days went. Higher is better."""
    out, block = [], defaultdict(int)
    for w in weekends:
        pace = {r["driver_id"]: r["seconds"] / r["laps"] for r in w["race"] if not r["retired"] and r.get("laps") and r.get("seconds")}
        middle = median(pace.values()) if pace else None
        places = {q["driver_id"]: q["position"] for q in w["qualifying"]}
        cars, laps = max(len(w["race"]), len(places)), _laps(w["qualifying"])
        for r in w["race"]:
            d = r["driver_id"]
            start = places.get(d) or r["grid"]
            out.append({
                "race_id": w["id"], "driver": d, "season": w["season"], "team": (w["season"], r["team_id"]), "row": r, "weekend": w,
                "car": (w["season"], r["team_id"], block[w["season"]] // BLOCK), "start": start, "cars": cars,
                "finish": None if r["retired"] else _spread(r["position"], cars),
                "race": max(-2.0, min(2.0, (1 - pace[d] / middle) * 100)) if d in pace else None,
                "pace": pace.get(d), "timed": bool(laps),
                "qualifying": max(-QUALI_CUT, min(QUALI_CUT, laps[d] * LAP)) if d in laps else _spread(start, cars) if start else None})
        block[w["season"]] += 1
    return out


def _fit(rows: list[dict], key: str) -> dict:
    """Split one kind of result into car and driver. See the top of the file."""
    rows = [r for r in rows if r[key] is not None]
    if not rows:
        return {"base": 0.0, "car": {}, "driver": {}}
    base = mean(r[key] for r in rows)
    values = {"team": defaultdict(float), "car": defaultdict(float), "driver": defaultdict(float), "form": defaultdict(float)}
    names = {"team": lambda r: r["team"], "car": lambda r: r["car"], "driver": lambda r: r["driver"], "form": lambda r: (r["season"], r["driver"])}
    doubt = {"team": CAR, "car": UPGRADE, "driver": CAREER, "form": SEASON}
    groups = {}
    for part, name in names.items():
        groups[part] = defaultdict(list)
        for i, r in enumerate(rows):
            groups[part][name(r)].append(i)
    left = [r[key] - base for r in rows]  # what isn't explained yet
    for _ in range(ROUNDS):
        for part, found in groups.items():
            for name, members in found.items():
                old = values[part][name]
                new = sum(left[i] + old for i in members) / (len(members) + doubt[part])
                values[part][name] = new
                for i in members:
                    left[i] += old - new
    return {"base": base, "car": {r["car"]: values["team"][r["team"]] + values["car"][r["car"]] for r in rows},
            "driver": {k: values["driver"][k[1]] + v for k, v in values["form"].items()}}


def _scale(levels: list[float]) -> tuple[float, float]:
    return (mean(levels), pstdev(levels) or 1.0) if levels else (0.0, 1.0)


def _judge(rows: list[dict], fits: dict[str, dict], share: float) -> None:
    """Mark every race: against the car, against the teammate, and the two together. In typical gaps between drivers."""
    by_team = defaultdict(list)
    seasons = defaultdict(set)
    for r in rows:
        by_team[r["race_id"], r["team"]].append(r)
        seasons[r["season"]].add(r["driver"])
    scales = {(key, s): _scale([fit["driver"][s, d] for d in ds if (s, d) in fit["driver"]]) for key, fit in fits.items() for s, ds in seasons.items()}
    for r in rows:
        mate = next((m for m in by_team[r["race_id"], r["team"]] if m["driver"] != r["driver"]), None)
        r["mate"], r["marks"], par = mate, {}, fits["finish"]
        r["par"] = _place(par["base"] + par["car"][r["car"]] + scales["finish", r["season"]][0], r["cars"]) if r["car"] in par["car"] else None
        for key in ("race", "qualifying"):
            fit = fits[key]
            middle, step = scales[key, r["season"]]
            strength = lambda x: fit["driver"].get((x["season"], x["driver"]))
            car = mates = None
            if r[key] is not None:
                if r["car"] in fit["car"]:
                    car = (r[key] - fit["base"] - fit["car"][r["car"]] - middle) / step
                if mate and mate[key] is not None and strength(mate) is not None:
                    mates = (r[key] - mate[key] + strength(mate) - middle) / step
            both = car if mates is None else mates if car is None else car * (1 - share) + mates * share
            limit = lambda z: None if z is None else max(-4.0, min(4.0, z))
            r["marks"][key] = {"car": limit(car), "mate": limit(mates), "both": limit(both),
                               "mate_level": (strength(mate) - middle) / step if mate and strength(mate) is not None else None}
        if r["row"]["retired"]:  # no result to judge, so qualifying shows how good the day could have been
            cost = PENALTY[r["row"].get("cause") or "unknown"]
            day = r["marks"]["qualifying"]["both"]
            r["marks"]["race"] = {**r["marks"]["race"], "both": None if day is None else max(-4.0, day - cost)}


def _worth(rows: list[dict]) -> dict[int, float]:
    """The points a car starting from each place usually scores when it finishes. Neighbouring places are averaged in."""
    points = defaultdict(list)
    for r in rows:
        if not r["row"]["retired"]:
            for near in (-1, 0, 1):
                points[r["row"]["grid"] + near].append(r["row"]["points"])
    return {place: mean(v) for place, v in points.items()}


def _skill(rows: list[dict], good: str, bad: str, average: float, doubt: float = 20) -> float | None:
    """How often a move works, with the average mixed in while there are few of them."""
    won = sum(r["row"].get(good) or 0 for r in rows)
    lost = sum(r["row"].get(bad) or 0 for r in rows)
    return (won + doubt * average) / (won + lost + doubt) if won + lost else None


def _standard(values: dict[int, float | None]) -> dict[int, float]:
    known = [v for v in values.values() if v is not None]
    if len(known) < 3:
        return {}
    middle, step = _scale(known)
    return {d: max(-2.5, min(2.5, (v - middle) / step)) for d, v in values.items() if v is not None}


def ratings(weekends: list[dict], season: int | None = None, weights: dict[str, float] | None = None, mate_share: float = MATE_SHARE) -> dict:
    """Every driver's rating for one season, or for the whole career without one.

    A season is worked out from everything up to its end, so later seasons never change it.
    """
    weights = {k: max(0.0, (weights or WEIGHTS).get(k, WEIGHTS[k])) for k in PARTS}
    if not sum(weights.values()):
        weights = dict(WEIGHTS)
    rows = _rows([w for w in weekends if season is None or w["season"] <= season])
    fits = {key: _fit(rows, key) for key in ("race", "qualifying", "finish")}
    rows = [r for r in rows if season is None or r["season"] == season]
    _judge(rows, fits, max(0, min(100, mate_share)) / 100)
    worth = _worth(rows)
    of = defaultdict(list)
    for r in rows:
        of[r["driver"]].append(r)
    enough = [d for d in of if len(of[d]) >= min(ENOUGH, max(map(len, of.values())))]

    def part(r: dict, key: str) -> float | None:
        return r["marks"][key]["both"]

    marks = {key: {d: _mean(part(r, key) for r in of[d]) for d in enough} for key in ("race", "qualifying")}
    spread, wet = {}, {}
    for d in enough:
        run = [part(r, "race") for r in of[d] if not r["row"]["retired"] and part(r, "race") is not None]
        spread[d] = -math.sqrt((sum((z - mean(run)) ** 2 for z in run) + 4) / (len(run) + 4)) if len(run) >= ENOUGH else None
        rain = [part(r, "race") for r in of[d] if r["weekend"].get("wet") and part(r, "race") is not None]
        wet[d] = (sum(rain) + 3 * marks["race"][d]) / (len(rain) + 3) if rain and marks["race"][d] is not None else None
    moves = {}
    for name, good, bad in (("overtaking", "overtakes", "failed_overtakes"), ("defending", "defends", "failed_defends")):
        won, lost = (sum(r["row"].get(k) or 0 for r in rows) for k in (good, bad))
        moves[name] = {d: _skill(of[d], good, bad, won / (won + lost)) if won + lost else None for d in enough}
    parts = {**marks, "consistency": _standard(spread), "wet": _standard(wet), **{k: _standard(v) for k, v in moves.items()}}

    found = []
    for d in enough:
        known = {k: parts[k].get(d) for k in PARTS}
        used = {k: weights[k] for k, v in known.items() if v is not None and weights[k]}
        total = sum(known[k] * w for k, w in used.items()) / sum(used.values()) if used else 0.0
        last, out = of[d][-1]["row"], [r for r in of[d] if r["row"]["retired"]]
        mates = [_mean(r["marks"][k]["mate_level"] for k in r["marks"]) for r in of[d]]
        lost = {c: sum(worth.get(r["row"]["grid"], 0) for r in out if (r["row"].get("cause") or "unknown") in c) for c in (("car", "contact"), ("mistake",))}
        found.append({
            "id": d, "name": last["driver"], "team": last["team"], "team_id": last["team_id"], "colour": last["colour"], "races": len(of[d]),
            "z": total, "rating": grade(total), "parts": {k: grade(v) for k, v in known.items()},
            "car": grade(_mean(r["marks"][k]["car"] for r in of[d] for k in r["marks"])), "mate": grade(_mean(r["marks"][k]["mate"] for r in of[d] for k in r["marks"])),
            "par": _mean(r["par"] for r in of[d] if _beat(r) is not None), "beat": _mean(_beat(r) for r in of[d]), "faster": _mean(_faster(r) for r in of[d]),
            "mate_level": grade(_mean(mates)), "wet_races": sum(bool(r["weekend"].get("wet")) for r in of[d]),
            "causes": {c: sum((r["row"].get("cause") or "unknown") == c for r in out) for c in PENALTY}, "dnfs": len(out),
            "unlucky": lost["car", "contact"], "thrown": lost["mistake",]})
    found.sort(key=lambda r: -r["z"])
    for i, r in enumerate(found, 1):
        r["place"] = i
    return {"drivers": found, "races": {d: [_race(r, weights) for r in of[d]] for d in of}, "weights": weights, "mate_share": mate_share,
            "wet_races": len({r["race_id"] for r in rows if r["weekend"].get("wet")}),
            "races_run": len({r["race_id"] for r in rows}), "lap_races": len({r["race_id"] for r in rows if r["timed"]})}


def _beat(r: dict) -> float | None:
    """Places finished above the car's baseline, or below it if negative."""
    return None if r["row"]["retired"] or r["par"] is None else r["par"] - r["row"]["position"]


def _faster(r: dict) -> float | None:
    """Seconds a lap quicker than the teammate over the whole race, if both finished."""
    mate = r["mate"]
    return mate["pace"] - r["pace"] if mate and mate["pace"] and r["pace"] else None


def _race(r: dict, weights: dict[str, float]) -> dict:
    """One race of one driver, ready to show."""
    row, w, marks = r["row"], r["weekend"], r["marks"]
    both = {k: marks[k]["both"] for k in marks if marks[k]["both"] is not None}
    heavy = {k: weights[k] or 1e-9 for k in both}
    z = sum(both[k] * heavy[k] for k in both) / sum(heavy.values()) if both else None
    mate = r["mate"]["row"] if r["mate"] else None
    return {"race": f"{w['name']} {w['season']}", "code": w["code"], "race_id": w["id"], "season": w["season"], "wet": w.get("wet", False), "team": row["team"],
            "colour": row["colour"], "start": r["start"], "finish": None if row["retired"] else row["position"], "cause": (row.get("cause") or "unknown") if row["retired"] else None,
            "par": r["par"], "beat": _beat(r), "faster": _faster(r),
            "grade": grade(z), "race_grade": grade(marks["race"]["both"]), "qualifying_grade": grade(marks["qualifying"]["both"]),
            "car": grade(_mean(m["car"] for m in marks.values())), "versus": grade(_mean(m["mate"] for m in marks.values())),
            "mate": mate["driver"] if mate else None, "mate_level": grade(_mean(m["mate_level"] for m in marks.values())),
            "mate_finish": None if not mate else "DNF" if mate["retired"] else f"P{mate['position']}", "mate_start": r["mate"]["start"] if mate else None}
