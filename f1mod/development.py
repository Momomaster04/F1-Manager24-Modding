"""Engine development: each manufacturer improves its engine on its own, driven by hidden traits.

The game ignores tables it doesn't know, and keeps them when it re-saves, so the traits and a
log of every development run live inside the save in two tables of our own (F1Mod_*).

A run works in two steps:
  1. Customer teams catch up to their supplier's engine as it was after the previous run.
  2. Each manufacturer's own engine, ERS and gearbox develop. The works team races with that
     straight away; customers get it at the next run.

Runs are seeded, so the preview you see is exactly what gets saved.
"""
from __future__ import annotations

import random
import sqlite3

from .edits import STAT_NAMES, SCORE_LIMIT, _check, _current_season, match_editor, move_stat, score_per_point, shown_value
from .queries import game_date, team_names

TRAITS = ("RnD", "Budget", "Consistency", "Risk")
TRAIT_LABELS = {"RnD": "R&D strength", "Budget": "Budget", "Consistency": "Consistency", "Risk": "Risk-taking"}
TRAIT_HELP = {
    "RnD": "How big their gains are",
    "Budget": "How often they find gains",
    "Consistency": "Steady small steps (high) or up-and-down results (low)",
    "Risk": "Chance of a big jump, which can cost durability",
}
TRAIT_LIMIT = (1, 10)
# Starting traits for the game's four manufacturers, by manufacturer ID. Anything else gets 5s.
DEFAULT_TRAITS = {
    1: {"RnD": 7, "Budget": 8, "Consistency": 6, "Risk": 5},  # Ferrari
    2: {"RnD": 5, "Budget": 6, "Consistency": 6, "Risk": 5},  # Renault
    3: {"RnD": 7, "Budget": 7, "Consistency": 5, "Risk": 7},  # Honda
    4: {"RnD": 8, "Budget": 8, "Consistency": 8, "Risk": 3},  # Mercedes
}
DEV_STATS = [(0, 10), (0, 6), (0, 14), (1, 15), (2, 15)]
PERFORMANCE_STATS = [(0, 10), (0, 6), (0, 14)]
DURABILITY_STATS = [(1, 15), (2, 15)]

# Tuning, in the game's internal score (0-1000; 1000 is a stat's maximum, e.g. power 100 or
# operational range 80). One run is meant to cover roughly 4-6 races.
MAX_GAIN_PER_RUN = 60        # score, for R&D 10 far from the maximum (about 1.2 points of power)
FULL_GAIN_BELOW = 600        # below this score a stat gains in full; above it gains shrink to 0 at 1000
BIG_JUMP_MULTIPLIER = 2.5
BIG_JUMP_DURABILITY_LOSS = (50, 150)

# Regulation eras. An era set for a season lasts until the next one set.
ERAS = {
    "development": ("Development", "Steady gains; the field slowly closes up"),
    "minor": ("Minor changes", "Small gains only, and engines carry over"),
    "freeze": ("Engine freeze", "No performance gains; reliability fixes only"),
    "catchup": ("Catch-up allowance", "Manufacturers far behind the best get extra development"),
    "newregs": ("New regulations", "All-new engines: a reset with big swings, then fast development"),
}
DEFAULT_ERA = "development"
TIMELINE_YEARS = 10                 # seasons shown and planned ahead
NEW_REGS_GAIN_MULTIPLIER = 1.5      # development is quicker while new rules are young
MINOR_GAIN_MULTIPLIER = 0.6         # minor changes leave less to find
CATCH_UP_FROM = 100                 # score behind the best before catch-up starts
CATCH_UP_FULL_AT = 500              # score behind for the full allowance
CATCH_UP_MAX = 2.5                  # the most extra development: 2.5x
RESET_SWING = (100, 300)            # spread of the new-regs reset, from steady to risky manufacturers
RESET_RND_EFFECT = 40               # score per point of R&D above or below average

# What new regulations change, chosen per season. (label, help, settings...)
# Focus: how strongly each stat is mixed up (1 = normal; stats left out keep more of the old order).
REGS_FOCUS = {
    "balanced": ("Balanced", "Every stat is mixed up", {}),
    "power": ("Power", "Power is mixed up most", {(0, 10): 1.5, (0, 6): 0.6, (0, 14): 0.6}),
    "efficiency": ("Efficiency", "Fuel efficiency and operational range are mixed up most, like 2026",
                   {(0, 10): 0.6, (0, 6): 1.5, (0, 14): 1.5}),
    "reliability": ("Reliability", "ERS and gearbox durability are mixed up most",
                    {(0, 10): 0.6, (0, 6): 0.6, (0, 14): 0.6, (1, 15): 1.5, (2, 15): 1.5}),
}
# Shake-up size: (label, help, share of the old order kept, size of the random swings)
REGS_SHAKE_UP = {
    "small": ("Small", "The order mostly survives", 0.6, 0.5),
    "medium": ("Medium", "A real shuffle", 0.3, 1.0),
    "big": ("Big", "Anything can happen", 0.0, 1.6),
}
# Reliability hit: (label, help, durability score lost)
REGS_RELIABILITY = {
    "none": ("None", "New engines are as reliable as the old ones", (0, 0)),
    "some": ("Some", "New engines start a bit fragile", (100, 350)),
    "big": ("Big", "New engines start very fragile", (300, 600)),
}
DEFAULT_REGS_OPTIONS = {"focus": "balanced", "shake_up": "medium", "reliability": "some", "favoured": "none"}
FAVOURED_BONUS = 150                # score head start for a favoured manufacturer
BEHIND_CATCH_UP = 0.6               # share of the gap to the average given back to those behind
PREPARED_BONUS = 100                # score head start for starting work on the new rules early


def ensure_tables(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_Eras (Season INTEGER PRIMARY KEY, Era TEXT, Hidden INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_Settings (Key TEXT PRIMARY KEY, Value TEXT)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_EngineTraits (ManufacturerID INTEGER PRIMARY KEY, "
                "RnD INTEGER, Budget INTEGER, Consistency INTEGER, Risk INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_DevelopmentLog (RunID INTEGER, Day INTEGER, Season INTEGER, "
                "ManufacturerID INTEGER, PartType INTEGER, PartStat INTEGER, Before REAL, After REAL, Note TEXT)")


def _has_table(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def makers(con: sqlite3.Connection) -> list[tuple[int, str, dict[int, int]]]:
    """(id, name, {part type: master design}) for every engine manufacturer."""
    return [(v, n, {0: e, 1: r, 2: g}) for v, n, e, r, g in con.execute(
        "SELECT Value, Name, EngineDesignID, ErsDesignID, GearboxDesignID "
        "FROM Parts_Enum_EngineManufacturers ORDER BY Value")]


def builders(con: sqlite3.Connection, season: int | None = None) -> list[tuple[int, str, int, int]]:
    """(id, name, works team, first season of work) for makers still building their first engine, or just those at work by a season.

    They aren't in the game's list yet. See lineup.py."""
    if not _has_table(con, "F1Mod_NewMakers"):
        return []
    return con.execute("SELECT MakerID, Name, TeamID, StartSeason FROM F1Mod_NewMakers WHERE State = 'building' AND StartSeason <= ? ORDER BY MakerID DESC",
                       (9999 if season is None else season,)).fetchall()


def get_traits(con: sqlite3.Connection) -> dict[int, dict[str, int]]:
    """Each manufacturer's traits: the saved ones, or the defaults if none are saved yet."""
    saved = {}
    if _has_table(con, "F1Mod_EngineTraits"):
        saved = {r[0]: dict(zip(TRAITS, r[1:])) for r in con.execute(
            "SELECT ManufacturerID, RnD, Budget, Consistency, Risk FROM F1Mod_EngineTraits")}
    return {m: saved.get(m, DEFAULT_TRAITS.get(m, dict.fromkeys(TRAITS, 5))) for m in [*(r[0] for r in makers(con)), *(r[0] for r in builders(con))]}


def set_traits(con: sqlite3.Connection, maker_id: int, values: dict[str, int]) -> list[str]:
    ensure_tables(con)
    current = get_traits(con)
    if maker_id not in current:
        raise ValueError(f"no engine manufacturer {maker_id}")
    new = {**current[maker_id], **values}
    for trait, value in new.items():
        if trait not in TRAITS:
            raise ValueError(f"no trait called {trait}")
        if value != int(value):
            raise ValueError(f"{TRAIT_LABELS[trait]} must be a whole number")
        _check(TRAIT_LABELS[trait], value, *TRAIT_LIMIT)
    changes = [f"{TRAIT_LABELS[t]}: {current[maker_id][t]} → {int(new[t])}" for t in TRAITS
               if int(new[t]) != current[maker_id][t]]
    if changes:
        con.execute("INSERT OR REPLACE INTO F1Mod_EngineTraits VALUES (?, ?, ?, ?, ?)",
                    (maker_id, *(int(new[t]) for t in TRAITS)))
    return changes


def _setting(con: sqlite3.Connection, key: str) -> str | None:
    if not _has_table(con, "F1Mod_Settings"):
        return None
    row = con.execute("SELECT Value FROM F1Mod_Settings WHERE Key = ?", (key,)).fetchone()
    return row[0] if row else None


def timeline(con: sqlite3.Connection) -> list[dict]:
    """The eras set for this season and the ones ahead, earliest first. Hidden ones come from random mode."""
    season = _current_season(con)
    rows = {}
    if _has_table(con, "F1Mod_Eras"):
        rows = {s: (e, bool(h)) for s, e, h in con.execute("SELECT Season, Era, Hidden FROM F1Mod_Eras")}
    earlier = [s for s in rows if s <= season]
    era, from_secret = rows[max(earlier)] if earlier else (DEFAULT_ERA, False)
    out = []
    for year in range(season, season + TIMELINE_YEARS + 1):
        if year in rows:
            era, from_secret = rows[year]
        set_era_, hidden = rows.get(year, (None, False))
        out.append({"season": year,
                    "set": None if hidden else set_era_,  # set by you
                    "secret": hidden and year > season,   # planned by random mode, not yet started
                    "era": era, "era_secret": from_secret and year > season})
    return out


def era_for(con: sqlite3.Connection, season: int) -> str:
    """The era in force in a season: the most recent one set at or before it."""
    if not _has_table(con, "F1Mod_Eras"):
        return DEFAULT_ERA
    row = con.execute("SELECT Era FROM F1Mod_Eras WHERE Season <= ? ORDER BY Season DESC LIMIT 1", (season,)).fetchone()
    return row[0] if row else DEFAULT_ERA


def current_era(con: sqlite3.Connection) -> str:
    return era_for(con, _current_season(con))


def random_mode(con: sqlite3.Connection) -> bool:
    return _setting(con, "RandomEras") == "1"


def set_era(con: sqlite3.Connection, season: int, era: str | None) -> list[str]:
    """Set (or with None, clear) the era starting in a season."""
    current = _current_season(con)
    if not current <= season <= current + TIMELINE_YEARS:
        raise ValueError(f"eras can be set from {current} to {current + TIMELINE_YEARS}")
    if era is not None and era not in ERAS:
        raise ValueError(f"no era called {era}")
    ensure_tables(con)
    row = con.execute("SELECT Era, Hidden FROM F1Mod_Eras WHERE Season = ?", (season,)).fetchone()
    old = row[0] if row and not row[1] else None
    if old == era and not (row and row[1]):
        return []
    if era is None:
        con.execute("DELETE FROM F1Mod_Eras WHERE Season = ?", (season,))
    else:
        con.execute("INSERT OR REPLACE INTO F1Mod_Eras VALUES (?, ?, 0)", (season, era))
    label = lambda e: ERAS[e][0] if e else "carry on"
    return [f"{season}: {label(old)} → {label(era)}"]


def set_random_mode(con: sqlite3.Connection, on: bool, seed: int) -> list[str]:
    """Random mode plans the eras for the seasons ahead and keeps them secret.

    Only seasons after the current one with nothing set by you are filled in. Turning it off
    removes the secret eras and keeps yours.
    """
    if on == random_mode(con):
        return []
    ensure_tables(con)
    con.execute("INSERT OR REPLACE INTO F1Mod_Settings VALUES ('RandomEras', ?)", ("1" if on else "0",))
    if not on:
        con.execute("DELETE FROM F1Mod_Eras WHERE Hidden = 1")
        return ["Random eras: off (the secret future eras were removed)"]
    rng = random.Random(seed)
    season = _current_season(con)
    taken = {s for (s,) in con.execute("SELECT Season FROM F1Mod_Eras")}
    year = season + rng.randint(2, 4)  # the next new rules
    while year <= season + TIMELINE_YEARS:
        plan = [(year, "newregs")]
        if rng.random() < 0.6:
            plan.append((year + rng.randint(1, 2), "catchup"))
        cycle = rng.randint(4, 6)
        if rng.random() < 0.7:
            plan.append((year + cycle - rng.randint(1, 2), "freeze"))
        for y, era in sorted(set(plan)):
            if y not in taken and y <= season + TIMELINE_YEARS:
                con.execute("INSERT OR REPLACE INTO F1Mod_Eras VALUES (?, ?, 1)", (y, era))
        year += cycle
    return ["Random eras: on. The eras ahead are planned and kept secret until they start."]


def reset_due(con: sqlite3.Connection) -> bool:
    """Whether this season's new rules still need their reset."""
    if current_era(con) != "newregs":
        return False
    season = _current_season(con)
    started = con.execute("SELECT 1 FROM F1Mod_Eras WHERE Season = ? AND Era = 'newregs'", (season,)).fetchone() \
        if _has_table(con, "F1Mod_Eras") else None
    if not started:
        return False  # new rules from an earlier season: already reset then
    done = con.execute("SELECT 1 FROM F1Mod_DevelopmentLog WHERE Season = ? AND Note = 'new regulations'",
                       (season,)).fetchone() if _has_table(con, "F1Mod_DevelopmentLog") else None
    return not done


def _options_table(con: sqlite3.Connection) -> None:
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_RegsOptions (Season INTEGER PRIMARY KEY, Focus TEXT, "
                "ShakeUp TEXT, Reliability TEXT, Favoured TEXT, Prepared TEXT)")


def regs_options(con: sqlite3.Connection, season: int) -> dict:
    """What the new regulations starting in a season change. Defaults if none were chosen."""
    row = None
    if _has_table(con, "F1Mod_RegsOptions"):
        row = con.execute("SELECT Focus, ShakeUp, Reliability, Favoured, Prepared FROM F1Mod_RegsOptions "
                          "WHERE Season = ?", (season,)).fetchone()
    if row is None:
        return dict(DEFAULT_REGS_OPTIONS, prepared=[])
    focus, shake, reliability, favoured, prepared = row
    return {"focus": focus, "shake_up": shake, "reliability": reliability, "favoured": favoured,
            "prepared": [int(p) for p in prepared.split(",") if p]}


def set_regs_options(con: sqlite3.Connection, season: int, focus: str, shake_up: str, reliability: str,
                     favoured: str, prepared: list[int]) -> list[str]:
    """Choose what the new regulations starting in a season change."""
    names = {m: n for m, n, _ in makers(con)}
    for value, choices, what in ((focus, REGS_FOCUS, "focus"), (shake_up, REGS_SHAKE_UP, "shake-up size"),
                                 (reliability, REGS_RELIABILITY, "reliability hit")):
        if value not in choices:
            raise ValueError(f"no {what} called {value}")
    if favoured not in ("none", "behind") and not (favoured.isdigit() and int(favoured) in names):
        raise ValueError(f"can't favour {favoured}")
    if any(p not in names for p in prepared):
        raise ValueError("unknown manufacturer in 'prepared early'")
    old = regs_options(con, season)
    new = {"focus": focus, "shake_up": shake_up, "reliability": reliability, "favoured": favoured,
           "prepared": sorted(set(prepared))}
    if new == {**old, "prepared": sorted(old["prepared"])}:
        return []

    def favour_label(f):
        return {"none": "nobody", "behind": "whoever is behind"}.get(f) or names.get(int(f), f)

    def prepared_label(p):
        return ", ".join(names[m] for m in p) or "nobody"

    lines = []
    for key, label, show in (("focus", "focus", lambda v: REGS_FOCUS[v][0]),
                             ("shake_up", "shake-up", lambda v: REGS_SHAKE_UP[v][0]),
                             ("reliability", "reliability hit", lambda v: REGS_RELIABILITY[v][0]),
                             ("favoured", "favoured", favour_label),
                             ("prepared", "prepared early", prepared_label)):
        if new[key] != (sorted(old[key]) if key == "prepared" else old[key]):
            lines.append(f"{season} new regulations {label}: {show(old[key])} → {show(new[key])}")
    _options_table(con)
    con.execute("INSERT OR REPLACE INTO F1Mod_RegsOptions VALUES (?, ?, ?, ?, ?, ?)",
                (season, focus, shake_up, reliability, favoured, ",".join(map(str, new["prepared"]))))
    return lines


def plan_reset(con: sqlite3.Connection, seed: int) -> list[dict]:
    """New regulations: every manufacturer gets an all-new engine. Reads only.

    Stats land around the field's current average, shaped by the options chosen for the
    season: the focus decides which stats are mixed up most, the shake-up size how much of the
    old order survives. Stronger R&D lands higher, risk-takers swing further either way,
    favoured and well-prepared manufacturers get a head start, and new engines lose reliability.
    """
    rng = random.Random(seed)
    traits = get_traits(con)
    all_makers = makers(con)
    options = regs_options(con, _current_season(con))
    keep_base, swing_scale = REGS_SHAKE_UP[options["shake_up"]][2:]
    loss = REGS_RELIABILITY[options["reliability"]][2]
    weights = REGS_FOCUS[options["focus"]][2]
    average = {}
    for key in DEV_STATS:
        scores = [s[1] for _, _, m in all_makers if (s := _stat(con, m[key[0]], key[1])) is not None]
        average[key] = sum(scores) / len(scores)
    performance_average = sum(average[k] for k in PERFORMANCE_STATS) / len(PERFORMANCE_STATS)
    plan = []
    for maker_id, name, masters in all_makers:
        t = traits[maker_id]
        swing = RESET_SWING[0] + (RESET_SWING[1] - RESET_SWING[0]) * (t["Risk"] - 1) / 9
        mine = [s[1] for k in PERFORMANCE_STATS if (s := _stat(con, masters[k[0]], k[1])) is not None]
        behind_by = performance_average - sum(mine) / len(mine) if mine else 0
        head_start = 0.0
        if options["favoured"] == str(maker_id):
            head_start += FAVOURED_BONUS
        if options["favoured"] == "behind" and behind_by > 0:
            head_start += behind_by * BEHIND_CATCH_UP
        prepared = maker_id in options["prepared"]
        if prepared:
            head_start += PREPARED_BONUS
        rows = []
        for part_type, stat in DEV_STATS:
            current = _stat(con, masters[part_type], stat)
            if current is None:
                continue
            shown, score = current
            weight = weights.get((part_type, stat), 1.0)
            keep = max(0.0, min(1.0, keep_base + (1 - weight) * 0.5))  # stats outside the focus change less
            base = average[(part_type, stat)] + keep * (score - average[(part_type, stat)])
            if (part_type, stat) in PERFORMANCE_STATS:
                new_score = (base + (t["RnD"] - 5.5) * RESET_RND_EFFECT * weight + head_start * weight
                             + rng.gauss(0, swing * swing_scale * weight))
            else:  # durability: reshuffled only when the rules focus on it; new engines start less reliable
                new_score = (score if weight <= 1 else base) - rng.uniform(*loss) * (0.5 if prepared else 1) \
                    + (t["Consistency"] - 5.5) * 20 + (rng.gauss(0, swing * swing_scale * 0.5) if weight > 1 else 0)
            rows.append({"part_type": part_type, "stat": stat, "label": STAT_NAMES[(part_type, stat)],
                         "before": shown, "after": _to_shown(part_type, stat, shown, score, new_score),
                         "note": "new regulations"})
        plan.append({"maker_id": maker_id, "name": name, "traits": t, "changes": rows})
    return plan


def _to_shown(part_type: int, stat: int, shown: float, score: float, new_score: float) -> float:
    """The shown value for a new score, kept inside the game's 0-1000 range and rounded to 0.1."""
    new_score = max(SCORE_LIMIT[0], min(SCORE_LIMIT[1], new_score))
    per_point = score_per_point(part_type, stat)
    low, high = shown - (score - SCORE_LIMIT[0]) / per_point, shown + (SCORE_LIMIT[1] - score) / per_point
    return max(low, min(high, round(shown + (new_score - score) / per_point, 1)))


def apply_reset(con: sqlite3.Connection, seed: int) -> list[dict]:
    """Apply the new-regulations reset. Customers get their new engines straight away."""
    if not reset_due(con):
        raise ValueError("there's no new-regulations reset due this season")
    plan = plan_reset(con, seed)
    groups = _apply_plan(con, plan)
    for maker_id, name, masters in makers(con):
        for team_id, _ in _customers(con, maker_id):
            _copy_to_customer(con, masters, team_id)
    groups.append({"heading": "Customer teams", "changes": ["Every customer team has its supplier's new engine"]})
    return groups


def _unit(con: sqlite3.Connection, design: int, stat: int) -> float | None:
    row = _stat(con, design, stat)
    return row[0] if row else None


def _stat(con: sqlite3.Connection, design: int, stat: int) -> tuple[float, float] | None:
    """(shown value, internal score) of a part's stat."""
    row = con.execute("SELECT Value FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?", (design, stat)).fetchone()
    return (shown_value(stat, row[0]), row[0]) if row else None


def _gain(rng: random.Random, traits: dict[str, int], score: float) -> float:
    """One stat's gain in score this run, before any big jump."""
    if rng.random() > 0.35 + 0.05 * traits["Budget"]:
        return 0.0
    room = max(0.0, min(1.0, (SCORE_LIMIT[1] - score) / (SCORE_LIMIT[1] - FULL_GAIN_BELOW)))
    spread = (11 - traits["Consistency"]) * 0.06
    luck = max(0.0, rng.gauss(1.0, spread))
    return MAX_GAIN_PER_RUN * traits["RnD"] / 10 * room * luck


def _field_best(con: sqlite3.Connection) -> dict[tuple[int, int], float]:
    """The best score of each performance stat among the manufacturers."""
    best = {}
    for _, _, masters in makers(con):
        for part_type, stat in PERFORMANCE_STATS:
            current = _stat(con, masters[part_type], stat)
            if current is not None:
                best[(part_type, stat)] = max(best.get((part_type, stat), current[1]), current[1])
    return best


def catch_up_multiplier(gap: float) -> float:
    """Extra development for a stat this much score behind the best manufacturer."""
    if gap < CATCH_UP_FROM:
        return 1.0
    return 1 + min(gap, CATCH_UP_FULL_AT) / CATCH_UP_FULL_AT * (CATCH_UP_MAX - 1)


def plan_run(con: sqlite3.Connection, seed: int) -> list[dict]:
    """What a development run with this seed would change, under the current era. Reads only."""
    rng = random.Random(seed)
    traits = get_traits(con)
    era = current_era(con)
    best = _field_best(con)
    plan = []
    for maker_id, name, masters in makers(con):
        t = traits[maker_id]
        changes = {}
        for part_type, stat in DEV_STATS:
            current = _stat(con, masters[part_type], stat)
            if current is None:
                continue
            shown, score = current
            gain, note = _gain(rng, t, score), ""
            performance = (part_type, stat) in PERFORMANCE_STATS
            if era == "newregs":
                gain *= NEW_REGS_GAIN_MULTIPLIER
            if era == "minor":
                gain *= MINOR_GAIN_MULTIPLIER
            if era == "freeze" and performance:
                gain = 0.0
            if era == "catchup" and performance:
                boost = catch_up_multiplier(best[(part_type, stat)] - score)
                if boost > 1 and gain > 0:
                    gain *= boost
                    note = f"catch-up ×{boost:.1f}"
            changes[(part_type, stat)] = {"before": shown, "score": score, "new_score": score + gain, "note": note}
        if era != "freeze" and rng.random() < t["Risk"] * 0.04:
            jump = rng.choice([k for k in PERFORMANCE_STATS if k in changes])
            c = changes[jump]
            extra = _gain(random.Random(rng.random()), {**t, "Budget": 13}, c["score"]) * (BIG_JUMP_MULTIPLIER - 1)
            c["new_score"] += extra
            c["note"] = "big jump"
            hit = rng.choice([k for k in DURABILITY_STATS if k in changes])
            changes[hit]["new_score"] -= rng.uniform(*BIG_JUMP_DURABILITY_LOSS)
            changes[hit]["note"] = "cost of the big jump"
        rows = []
        for (part_type, stat), c in changes.items():
            after = _to_shown(part_type, stat, c["before"], c["score"], c["new_score"])
            if after != round(c["before"], 1) or c["note"]:
                rows.append({"part_type": part_type, "stat": stat, "label": STAT_NAMES[(part_type, stat)],
                             "before": c["before"], "after": after, "note": c["note"]})
        plan.append({"maker_id": maker_id, "name": name, "traits": t, "changes": rows})
    return plan


def _customers(con: sqlite3.Connection, maker_id: int) -> list[tuple[int, str]]:
    season = _current_season(con)
    works = {r[0] for r in con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers")}
    names = team_names(con)
    return [(t, names.get(t, str(t))) for (t,) in con.execute(
        "SELECT TeamID FROM Parts_TeamHistory WHERE SeasonID = ? AND EngineManufacturer = ? ORDER BY TeamID",
        (season, maker_id)) if t not in works]


def _team_design(con: sqlite3.Connection, team_id: int, part_type: int) -> int | None:
    return con.execute("SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = ?",
                       (team_id, part_type)).fetchone()[0]


def customers_behind(con: sqlite3.Connection) -> list[dict]:
    """Customer teams whose engine stats are behind their supplier's (waiting for the last upgrade)."""
    behind = []
    for maker_id, name, masters in makers(con):
        for team_id, team in _customers(con, maker_id):
            for part_type, stat in DEV_STATS:
                design = _team_design(con, team_id, part_type)
                if design is None:
                    continue
                mine, theirs = _unit(con, design, stat), _unit(con, masters[part_type], stat)
                if mine is not None and theirs is not None and abs(mine - theirs) > 1e-9:
                    behind.append({"team": team, "maker": name})
                    break
    return behind


def _copy_to_customer(con: sqlite3.Connection, masters: dict[int, int], team_id: int) -> bool:
    """Give a customer team an exact copy of its supplier's parts, like the game's own customer parts."""
    moved = False
    for part_type, stat in DEV_STATS:
        design = _team_design(con, team_id, part_type)
        target = con.execute("SELECT UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ? "
                             "AND PartStat = ?", (masters[part_type], stat)).fetchone()
        if design is None or target is None or _unit(con, design, stat) is None:
            continue
        if abs(_unit(con, design, stat) - shown_value(stat, target[1])) > 1e-9:
            con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = ?, Value = ? "
                        "WHERE DesignID = ? AND PartStat = ?", (*target, design, stat))
            moved = True
    return moved


def apply_run(con: sqlite3.Connection, seed: int) -> list[dict]:
    """Run development: customers catch up, then every manufacturer develops. Returns summary groups."""
    ensure_tables(con)
    plan = plan_run(con, seed)  # before anything changes, so it matches the preview
    caught_up = [f"{team} now has {name}'s upgrade from the last run"
                 for maker_id, name, masters in makers(con)
                 for team_id, team in _customers(con, maker_id) if _copy_to_customer(con, masters, team_id)]
    groups = [{"heading": "Customer teams", "changes": caught_up}] if caught_up else []
    return groups + _apply_plan(con, plan)


def _apply_plan(con: sqlite3.Connection, plan: list[dict], on_day: int | None = None) -> list[dict]:
    """Write a planned run to the manufacturers' own parts and log it (as of an earlier day, if given)."""
    ensure_tables(con)
    day, season = con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()
    if on_day is not None:
        day, season = on_day, game_date(on_day).year
    run_id = (con.execute("SELECT MAX(RunID) FROM F1Mod_DevelopmentLog").fetchone()[0] or 0) + 1
    groups = []
    masters_of = {m: masters for m, _, masters in makers(con)}
    for maker in plan:
        masters = masters_of[maker["maker_id"]]
        lines = []
        for c in maker["changes"]:
            if round(c["after"], 6) != round(c["before"], 6):
                move_stat(con, masters[c["part_type"]], c["part_type"], c["stat"], c["after"])
            con.execute("INSERT INTO F1Mod_DevelopmentLog VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (run_id, day, season, maker["maker_id"], c["part_type"], c["stat"],
                         c["before"], c["after"], c["note"]))
            note = f" ({c['note']})" if c["note"] else ""
            lines.append(f"{c['label']}: {c['before']:g} → {c['after']:g}{note}")
        if not maker["changes"]:
            con.execute("INSERT INTO F1Mod_DevelopmentLog VALUES (?, ?, ?, ?, NULL, NULL, NULL, NULL, ?)",
                        (run_id, day, season, maker["maker_id"], "no gains this run"))
        if maker["changes"] and all(c["note"] == "new regulations" for c in maker["changes"]):
            lines.insert(0, "All-new engine for the new regulations")
            lines = [lines[0]] + [line.replace(" (new regulations)", "") for line in lines[1:]]
        groups.append({"heading": maker["name"], "changes": lines or ["No gains this run"]})
    for maker_id, traits in get_traits(con).items():  # keep the traits that produced this run
        con.execute("INSERT OR IGNORE INTO F1Mod_EngineTraits VALUES (?, ?, ?, ?, ?)",
                    (maker_id, *(traits[t] for t in TRAITS)))
    match_editor(con)
    return groups


def races_since_last_run(con: sqlite3.Connection) -> tuple[int, int | None]:
    """(completed races this season since the last run, day of the last run or None)."""
    season = _current_season(con)
    last = None
    if _has_table(con, "F1Mod_DevelopmentLog"):
        last = con.execute("SELECT MAX(Day) FROM F1Mod_DevelopmentLog").fetchone()[0]
    count = con.execute("SELECT COUNT(*) FROM Races WHERE SeasonID = ? AND State = 2 AND Day > ?",
                        (season, last if last is not None else -1)).fetchone()[0]
    return count, last


def history(con: sqlite3.Connection, limit_runs: int = 10) -> list[dict]:
    """The most recent development runs, newest first."""
    if not _has_table(con, "F1Mod_DevelopmentLog"):
        return []
    names = {m: n for m, n, _ in makers(con)}
    runs = []
    for run_id, day, season in con.execute("SELECT DISTINCT RunID, Day, Season FROM F1Mod_DevelopmentLog "
                                           "ORDER BY RunID DESC LIMIT ?", (limit_runs,)).fetchall():
        rows = con.execute("SELECT ManufacturerID, PartType, PartStat, Before, After, Note FROM F1Mod_DevelopmentLog "
                           "WHERE RunID = ? ORDER BY ManufacturerID, PartType, PartStat", (run_id,)).fetchall()
        runs.append({"run": run_id, "day": day, "season": season, "rows": [
            {"maker": names.get(m, m), "label": STAT_NAMES.get((p, s), "—"), "before": b, "after": a, "note": n}
            for m, p, s, b, a, n in rows]})
    return runs
