"""Next season's car rules, chosen by the FIA instead of the teams' vote.

How the game does it, worked out from real careers. Every April it puts two of its 28 technical changes to the vote, for
the season after. A change says how much of what they know (Parts_TeamExpertise) every team loses, for the whole car, a
part, a stat, or one stat of one part; the most exact one counts. A design for next season starts from:

    this season's expertise x (1 - what's lost) + what has been learned for next season

That fits every design in three careers with three different rules, and one of them shows the game follows edited numbers.
Designs that were started before a choice was carried out still have the old rule in them, so they're worked out again.

The two changes in a vote always come from the game's list of pairs (every vote in our careers did), so choosing them means
filling that list with the FIA's pair. Votes have alternated: small changes in 2024, big in 2025, small in 2026. Only pairs
of the chosen size are filled in, so the game always finds one of the size it's looking for.

A choice is kept in our own tables and carried out once the game has held its vote, because until then there's nothing to
change. It can be changed, or handed back to the teams, until the season it's for begins.
"""
from __future__ import annotations

import sqlite3
from collections import defaultdict

from .cars import _scale, _write
from .development import _has_table, ensure_tables
from .edits import _current_season
from .queries import game_date, group_label
from .rnd import CAR_PARTS, CAR_STATS, DURABILITY

SMALL, BIG = 0, 1  # Regulations_Enum_ChangeType
PASSED, REJECTED = 1, 2  # Regulations_Enum_State
NO_VOTE_AFTER = 5  # the month after which a vote that hasn't come won't any more
ANY = -1  # every part, or every stat
NO_CHANGE = 0
STAND_IN = 17  # the game needs a change to have passed, so "no change" is its smallest one with nothing lost
LOSS_LIMITS = (0, 95)  # percent
PAIRS = "Regulations_ChangeGroups_VotingPairs"
NAMES = {1: "Airflow", 14: "Cooling and tyres", 4: "Whole car", 17: "Whole car, tiny", 32: "Downforce, fast corners", 33: "Downforce, slow corners",
         34: "Sidepods and body", 35: "Body and sidepods", 36: "Wings, fast corners", 37: "Wings, slow corners",
         2: "Whole car", 15: "Whole car, all-new", 28: "Downforce and drag", 29: "Downforce and airflow", 30: "Top speed", 31: "Top speed and corners",
         3: "Front wing", 16: "Front wing and the rest", 18: "Rear wing", 19: "Rear wing and the rest", 20: "Body", 21: "Body and the rest", 22: "Sidepods", 23: "Sidepods and the rest",
         24: "Floor", 25: "Floor and the rest", 26: "Suspension", 27: "Suspension and the rest"}
# Where the game keeps the numbers: (table, column, column with the part, column with the stat)
TABLES = (("Regulations_Technical_SweepingReductions", "SweepingReduction", None, None), ("Regulations_Technical_TypeReductions", "TypeReduction", "PartType", None),
          ("Regulations_Technical_StatReductions", "StatReduction", None, "PartStat"),
          ("Regulations_Technical_TypeStatComboReductions", "ComboReduction", "PartType", "PartStat"))

Losses = dict[tuple[int, int], float]  # {(part or ANY, stat or ANY): share lost}


def _tables(con: sqlite3.Connection) -> None:
    ensure_tables(con)
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_CarRules (Season INTEGER PRIMARY KEY, GroupID INTEGER, Voted INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_CarRuleLosses (Season INTEGER, PartType INTEGER, PartStat INTEGER, Loss REAL, PRIMARY KEY (Season, PartType, PartStat))")
    if not _has_table(con, "F1Mod_CarRuleDefaults"):  # the game's own numbers, to go back to
        con.execute("CREATE TABLE F1Mod_CarRuleDefaults (GroupID INTEGER, PartType INTEGER, PartStat INTEGER, Loss REAL, PRIMARY KEY (GroupID, PartType, PartStat))")
        for group, losses in _in_the_save(con).items():
            con.executemany("INSERT INTO F1Mod_CarRuleDefaults VALUES (?, ?, ?, ?)", [(group, p, s, v) for (p, s), v in losses.items()])
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_CarVotes (Season INTEGER PRIMARY KEY, Group1 INTEGER, Group2 INTEGER)")
    con.execute("CREATE TABLE IF NOT EXISTS F1Mod_CarVoteLosses (Season INTEGER, GroupID INTEGER, PartType INTEGER, PartStat INTEGER, Loss REAL, PRIMARY KEY (Season, GroupID, PartType, PartStat))")
    if _has_table(con, PAIRS) and not _has_table(con, "F1Mod_CarVotePairs"):
        con.execute(f"CREATE TABLE F1Mod_CarVotePairs AS SELECT VotePairID, ChangeGroup1, ChangeGroup2, DescriptionLocKey FROM {PAIRS}")


# ---- the game's numbers ----

def _in_the_save(con: sqlite3.Connection) -> dict[int, Losses]:
    found: dict[int, Losses] = defaultdict(dict)
    for table, column, part, stat in TABLES:
        for group, p, s, value in con.execute(f"SELECT GroupID, {part or ANY}, {stat or ANY}, {column} FROM {table}"):
            found[group][(p, s)] = value
    return dict(found)


def _defaults(con: sqlite3.Connection) -> dict[int, Losses]:
    if not _has_table(con, "F1Mod_CarRuleDefaults"):
        return _in_the_save(con)
    found: dict[int, Losses] = defaultdict(dict)
    for group, p, s, value in con.execute("SELECT GroupID, PartType, PartStat, Loss FROM F1Mod_CarRuleDefaults"):
        found[group][(p, s)] = value
    return dict(found)


def _put(con: sqlite3.Connection, group: int, losses: Losses) -> None:
    for (p, s), value in losses.items():
        table, column, part, stat = next(t for t in TABLES if (t[2] is not None, t[3] is not None) == (p != ANY, s != ANY))
        where = "".join([f" AND {part} = {int(p)}" if part else "", f" AND {stat} = {int(s)}" if stat else ""])
        con.execute(f"UPDATE {table} SET {column} = ? WHERE GroupID = ?{where}", (value, group))


def lost(losses: Losses, part: int, stat: int) -> float:
    """The share of its expertise every team loses for one stat of one part."""
    return next((losses[k] for k in ((part, stat), (part, ANY), (ANY, stat), (ANY, ANY)) if k in losses), 0.0)


def groups(con: sqlite3.Connection) -> dict[int, int]:
    """{change: small or big}"""
    return dict(con.execute("SELECT GroupID, ChangeType FROM Regulations_ChangeGroups WHERE ChangeType IN (?, ?)", (SMALL, BIG)))


# ---- choosing ----

def _row(con: sqlite3.Connection, season: int) -> tuple[int, int | None] | None:
    """(chosen change, what the teams had voted for) for a season."""
    return con.execute("SELECT GroupID, Voted FROM F1Mod_CarRules WHERE Season = ?", (season,)).fetchone() if _has_table(con, "F1Mod_CarRules") else None


def _on_the_ballot(con: sqlite3.Connection, season: int, group: int) -> Losses:
    """What a change costs in a season's vote: the game's numbers, or the FIA's if it put the change to the vote with its own."""
    losses = dict(_defaults(con)[group])
    if _has_table(con, "F1Mod_CarVoteLosses"):
        losses |= {(p, s): v for p, s, v in con.execute("SELECT PartType, PartStat, Loss FROM F1Mod_CarVoteLosses WHERE Season = ? AND GroupID = ?", (season, group)) if (p, s) in losses}
    return losses


def _losses(con: sqlite3.Connection, season: int, group: int) -> Losses:
    """What a season's chosen change costs, with the FIA's own numbers in it."""
    losses = _on_the_ballot(con, season, STAND_IN if group == NO_CHANGE else group)
    if group == NO_CHANGE:
        return {k: 0.0 for k in losses}
    row = _row(con, season)
    if row and row[0] == group:
        losses |= {(p, s): v for p, s, v in con.execute("SELECT PartType, PartStat, Loss FROM F1Mod_CarRuleLosses WHERE Season = ?", (season,)) if (p, s) in losses}
    return losses


def name(con: sqlite3.Connection, group: int) -> str:
    if group == NO_CHANGE:
        return "No change"
    kind = "big" if groups(con).get(group) == BIG else "small"
    text = NAMES.get(group) or group_label(con.execute("SELECT LocKey FROM Regulations_ChangeGroups WHERE GroupID = ?", (group,)).fetchone()[0])
    return f"{text} ({kind} change)"


def _own_numbers(losses: dict[tuple[int, int], float] | None, usual: Losses) -> Losses:
    """The percentages that differ from the usual ones, as shares. Checks them all."""
    own = {}
    for key, percent in (losses or {}).items():
        if key not in usual:
            raise ValueError("that change has nothing to do with that part")
        if not LOSS_LIMITS[0] <= percent <= LOSS_LIMITS[1]:
            raise ValueError(f"{_label(key, usual)} must be between {LOSS_LIMITS[0]}% and {LOSS_LIMITS[1]}% (got {percent:g}%)")
        if abs(percent / 100 - usual[key]) > 1e-6:
            own[key] = percent / 100
    return own


def choose(con: sqlite3.Connection, season: int, group: int | None, losses: dict[tuple[int, int], float] | None = None) -> list[str]:
    """Choose next season's car rules, with the percentages lost if they're not the usual ones. None leaves it to the teams."""
    if season != _current_season(con) + 1:
        raise ValueError(f"the car rules for {season} can't be changed any more" if season <= _current_season(con) else "only next season's car rules can be chosen")
    if _missed(con, season):
        raise ValueError(f"there was no vote for {season}, so its car rules can't be changed")
    if group is not None and group != NO_CHANGE and group not in groups(con):
        raise ValueError("those aren't car rules you can choose")
    _tables(con)
    before = _row(con, season)
    if group is None:
        if not before:
            return []
        if before[1] is None:  # not carried out yet, so there's nothing to put back
            con.execute("DELETE FROM F1Mod_CarRules WHERE Season = ?", (season,))
        else:
            con.execute("UPDATE F1Mod_CarRules SET GroupID = Voted WHERE Season = ?", (season,))
        con.execute("DELETE FROM F1Mod_CarRuleLosses WHERE Season = ?", (season,))
        return [f"{season} car rules: left to the teams' vote"]
    own = _own_numbers(losses, _on_the_ballot(con, season, group)) if group != NO_CHANGE else {}
    old = (before[0], _losses(con, season, before[0])) if before else None
    con.execute("INSERT INTO F1Mod_CarRules VALUES (?, ?, NULL) ON CONFLICT (Season) DO UPDATE SET GroupID = excluded.GroupID", (season, group))
    con.execute("DELETE FROM F1Mod_CarRuleLosses WHERE Season = ?", (season,))
    con.executemany("INSERT INTO F1Mod_CarRuleLosses VALUES (?, ?, ?, ?)", [(season, *k, v) for k, v in own.items()])
    now = _losses(con, season, group)
    if old == (group, now):
        return []
    return [f"{season} car rules: {name(con, group)}" + (f". Lost: {', '.join(f'{_small(_label(k, now))} {v:.0%}' for k, v in now.items())}" if group != NO_CHANGE else "")]


# ---- what goes to the vote ----

def next_vote(con: sqlite3.Connection) -> int:
    """The season the next vote that hasn't been held yet is for."""
    season = _current_season(con) + 1
    return season + 1 if _vote(con, season) or _missed(con, season) else season


def ballot(con: sqlite3.Connection, season: int) -> tuple[int, int] | None:
    """The two changes the FIA puts to a season's vote."""
    return con.execute("SELECT Group1, Group2 FROM F1Mod_CarVotes WHERE Season = ?", (season,)).fetchone() if _has_table(con, "F1Mod_CarVotes") else None


def put_to_vote(con: sqlite3.Connection, season: int, pair: list[int] | None, losses: dict[int, dict[tuple[int, int], float]] | None = None) -> list[str]:
    """Choose the two changes the teams vote on, with the percentages lost if they're not the usual ones. None leaves it to the game."""
    if season != next_vote(con):
        raise ValueError(f"the teams have already voted on {season}" if season < next_vote(con) else "only the next vote can be chosen")
    kinds = groups(con)
    if pair is not None:
        if len(pair) != 2 or pair[0] == pair[1]:
            raise ValueError("a vote needs two different changes")
        if any(g not in kinds for g in pair):
            raise ValueError("those aren't car rules the teams can vote on")
        if kinds[pair[0]] != kinds[pair[1]]:
            raise ValueError("both changes in a vote have to be small, or both big")
    _tables(con)
    if not _has_table(con, PAIRS):
        raise ValueError("this career has no votes to change")
    old = (ballot(con, season), {g: _on_the_ballot(con, season, g) for g in pair or ()})
    own = {g: _own_numbers((losses or {}).get(g), _defaults(con)[g]) for g in pair or ()}
    con.execute("DELETE FROM F1Mod_CarVotes WHERE Season = ?", (season,))
    con.execute("DELETE FROM F1Mod_CarVoteLosses WHERE Season = ?", (season,))
    if pair is None:
        return [f"{season} vote: left to the game"] if old[0] else []
    con.execute("INSERT INTO F1Mod_CarVotes VALUES (?, ?, ?)", (season, *pair))
    con.executemany("INSERT INTO F1Mod_CarVoteLosses VALUES (?, ?, ?, ?, ?)", [(season, g, *k, v) for g, numbers in own.items() for k, v in numbers.items()])
    if old == (tuple(pair), {g: _on_the_ballot(con, season, g) for g in pair}):
        return []
    return [f"{season} vote: {NAMES.get(pair[0]) or name(con, pair[0])} or {NAMES.get(pair[1]) or name(con, pair[1])}"]


def _wanted_pairs(con: sqlite3.Connection) -> list[tuple]:
    """The game's list of pairs, as it should be now."""
    if not _has_table(con, "F1Mod_CarVotePairs"):
        return []
    rows, kinds, pair = con.execute("SELECT VotePairID, ChangeGroup1, ChangeGroup2, DescriptionLocKey FROM F1Mod_CarVotePairs").fetchall(), groups(con), ballot(con, next_vote(con))
    if not pair:
        return rows
    same = [r for r in rows if set(r[1:3]) == set(pair)] or [r for r in rows if pair[0] in r[1:3]]  # whose text fits best
    text = same[0][3] if same else next(r[3] for r in rows if kinds.get(r[1]) == kinds[pair[0]])
    return [(r[0], *pair, text) if kinds.get(r[1]) == kinds[pair[0]] and r[2] is not None else r for r in rows]


def _open_vote(con: sqlite3.Connection) -> tuple[int, dict[int, int], dict[int, int]] | None:
    """(proposal, {change now in it: the FIA's}, states) of a vote that has started with other changes than the FIA's."""
    season = _current_season(con) + 1
    found, pair = _proposal(con, season), ballot(con, season)
    if not found or not pair or _vote(con, season) or set(found[1]) == set(pair) or len(found[1]) != 2:
        return None
    return found[0], dict(zip(found[1], pair)), found[1]


def _ballot_due(con: sqlite3.Connection) -> bool:
    wanted = _wanted_pairs(con)
    return bool(wanted) and (set(wanted) != set(con.execute(f"SELECT VotePairID, ChangeGroup1, ChangeGroup2, DescriptionLocKey FROM {PAIRS}")) or _open_vote(con) is not None)


def _set_ballot(con: sqlite3.Connection) -> list[str]:
    """Make the game's list of pairs, and a vote that's already open, follow the FIA's choice."""
    if not _ballot_due(con):
        return []
    con.executemany(f"UPDATE {PAIRS} SET ChangeGroup1 = ?, ChangeGroup2 = ?, DescriptionLocKey = ? WHERE VotePairID = ?", [(a, b, text, i) for i, a, b, text in _wanted_pairs(con)])
    season, started = next_vote(con), _open_vote(con)
    if started:
        proposal, becomes, states = started
        con.execute("DELETE FROM Regulations_Proposals_ChangeGroups WHERE ProposalID = ?", (proposal,))
        con.executemany("INSERT INTO Regulations_Proposals_ChangeGroups (ProposalID, GroupID, State) VALUES (?, ?, ?)", [(proposal, becomes[g], s) for g, s in states.items()])
        con.execute("UPDATE Regulations_Proposals SET ChangeType = ? WHERE ProposalID = ?", (groups(con)[next(iter(becomes.values()))], proposal))
        if _has_table(con, "Regulations_TeamVotes"):
            (a, x), (b, y) = becomes.items()
            con.execute("UPDATE Regulations_TeamVotes SET GroupID = CASE GroupID WHEN ? THEN ? WHEN ? THEN ? ELSE GroupID END WHERE ProposalID = ?", (a, x, b, y, proposal))
        return [f"The {season} vote that's open now is between your two changes"]
    return [f"The teams will vote on your two changes for {season}"] if ballot(con, season) else []


# ---- carrying it out ----

def _proposal(con: sqlite3.Connection, season: int) -> tuple[int, dict[int, int]] | None:
    """(proposal, {change: state}) of a season's technical vote, open or held."""
    if not _has_table(con, "Regulations_Proposals"):
        return None
    row = con.execute("SELECT ProposalID FROM Regulations_Proposals WHERE TargetSeason = ? AND ChangeType IN (?, ?) ORDER BY ProposalID DESC LIMIT 1", (season, SMALL, BIG)).fetchone()
    states = dict(con.execute("SELECT GroupID, State FROM Regulations_Proposals_ChangeGroups WHERE ProposalID = ? ORDER BY GroupID", row)) if row else {}
    return (row[0], states) if states else None


def _vote(con: sqlite3.Connection, season: int) -> tuple[int, dict[int, int]] | None:
    """The same, but only once it has been held."""
    found = _proposal(con, season)
    return found if found and all(s in (PASSED, REJECTED) for s in found[1].values()) else None


def _missed(con: sqlite3.Connection, season: int) -> bool:
    """Whether the year's vote never came, which happens when an editor moves a career's date past April."""
    return game_date(con.execute("SELECT Day FROM Player_State").fetchone()[0]).month > NO_VOTE_AFTER and not con.execute(
        "SELECT 1 FROM Regulations_Proposals WHERE TargetSeason = ? AND ChangeType IN (?, ?)", (season, SMALL, BIG)).fetchone()


def _winner(states: dict[int, int]) -> int:
    return next((g for g, s in states.items() if s == PASSED), next(iter(states)))


def _wanted_numbers(con: sqlite3.Connection, season: int) -> dict[int, Losses]:
    """What every change should cost: the game's own numbers, except for the change that was chosen, once it counts."""
    wanted, row = _defaults(con), _row(con, season)
    for group in ballot(con, season) or ():
        wanted[group] = _on_the_ballot(con, season, group)
    if row and _vote(con, season):
        wanted[STAND_IN if row[0] == NO_CHANGE else row[0]] = _losses(con, season, row[0])
    return wanted


def due(con: sqlite3.Connection) -> bool:
    """Whether there's a choice the save doesn't follow yet, or numbers to put back now that a season is over."""
    if not _has_table(con, "F1Mod_CarRules"):
        return False
    season = _current_season(con) + 1
    row, vote = _row(con, season), _vote(con, season)
    if _ballot_due(con):
        return True
    if row and vote and vote[1].get(STAND_IN if row[0] == NO_CHANGE else row[0]) != PASSED:
        return True
    now = _in_the_save(con)
    return any(abs(now.get(g, {}).get(k, v) - v) > 1e-6 for g, losses in _wanted_numbers(con, season).items() for k, v in losses.items())


def carry_out(con: sqlite3.Connection) -> list[dict]:
    """Make the save follow the FIA's choice. Returns what to report."""
    if not due(con):
        return []
    told = _set_ballot(con)
    told = [{"heading": "Car rules", "changes": told}] if told else []
    season = _current_season(con) + 1
    row, vote = _row(con, season), _vote(con, season)
    for group, losses in _wanted_numbers(con, season).items():
        _put(con, group, losses)
    if not row or not vote:
        return told
    proposal, states = vote
    chosen, winner = STAND_IN if row[0] == NO_CHANGE else row[0], _winner(states)
    if row[1] is None:
        con.execute("UPDATE F1Mod_CarRules SET Voted = ? WHERE Season = ?", (winner, season))
    if chosen not in states:  # it takes the winner's place, so there are still two changes to look back on
        con.execute("UPDATE Regulations_Proposals_ChangeGroups SET GroupID = ? WHERE ProposalID = ? AND GroupID = ?", (chosen, proposal, winner))
        if _has_table(con, "Regulations_TeamVotes"):
            con.execute("UPDATE Regulations_TeamVotes SET GroupID = ? WHERE ProposalID = ? AND GroupID = ?", (chosen, proposal, winner))
    con.execute("UPDATE Regulations_Proposals_ChangeGroups SET State = CASE GroupID WHEN ? THEN ? ELSE ? END WHERE ProposalID = ?", (chosen, PASSED, REJECTED, proposal))
    con.execute("UPDATE Regulations_Proposals SET ChangeType = ? WHERE ProposalID = ?", (groups(con)[chosen], proposal))
    count = _rework(con, season, _losses(con, season, row[0]))
    lines = [f"{season}: {name(con, row[0])}"] + ([f"{count} part{'s' if count != 1 else ''} already being designed for {season} now follow{'s' if count == 1 else ''} these rules"] if count else [])
    return told + [{"heading": "Car rules", "changes": lines}]


def _rework(con: sqlite3.Connection, season: int, losses: Losses) -> int:
    """Give next season's designs the start they'd have had under these rules. Returns how many changed."""
    known = {tuple(r[:3]): r[3] for r in con.execute("SELECT TeamID, PartType, PartStat, Expertise FROM Parts_TeamExpertise")}
    learned: dict[tuple, list[tuple[int, float]]] = defaultdict(list)  # {(team, part, stat): [(day it was finished, gain)]}
    found, kept = [], defaultdict(float)
    for design, team, part, created, completed, stat, value, gain, effect in con.execute(
            "SELECT d.DesignID, d.TeamID, d.PartType, d.DayCreated, d.DayCompleted, s.PartStat, s.Value, s.ExpertiseGain, s.ExpertiseEffect FROM Parts_Designs d "
            "JOIN Parts_Designs_StatValues s ON s.DesignID = d.DesignID WHERE d.ValidFrom = ? AND d.PartType BETWEEN 3 AND 8 AND s.PartStat != ? "
            "ORDER BY d.DayCreated, d.DesignID", (season, DURABILITY)).fetchall():
        key = (team, part, stat)
        start = effect * 1000 - sum(g for day, g in learned[key] if day <= created)  # without what earlier designs for that season taught
        if completed > 0:
            learned[key].append((completed, gain))
        found.append((design, part, stat, value, effect, start))
        if known.get(key):  # teams have learned more since, so the highest share is the one the rule gave
            kept[part, stat] = max(kept[part, stat], min(1.0, start / known[key]))
    changed = set()
    for design, part, stat, value, effect, start in found:
        old, new = kept[part, stat], 1 - lost(losses, part, stat)
        if old < 0.01 or abs(old - new) < 0.002:
            continue
        move = start * (new / old - 1)
        con.execute("UPDATE Parts_Designs_StatValues SET ExpertiseEffect = MAX(0, MIN(1, ExpertiseEffect + ?)) WHERE DesignID = ? AND PartStat = ?", (move / 1000, design, stat))
        _write(con, design, stat, max(0.0, min(100.0, (value + move) / 10)), _scale(part, stat) or (0, 100))
        changed.add(design)
    return len(changed)


# ---- what the pages show ----

def _small(text: str) -> str:
    return text if text.isupper() else text[0].lower() + text[1:]


def _label(key: tuple[int, int], losses: Losses) -> str:
    part, stat = key
    if key == (ANY, ANY):
        return "The whole car" if len(losses) == 1 else "Everything else"
    return f"{CAR_PARTS[part]} {_small(CAR_STATS[stat])}" if part != ANY and stat != ANY else CAR_PARTS[part] if part != ANY else CAR_STATS[stat]


def _lines(losses: Losses, usual: Losses) -> list[dict]:
    order = sorted(losses, key=lambda k: (k == (ANY, ANY), -usual[k], k))
    return [{"part": k[0], "stat": k[1], "label": _label(k, losses), "loss": round(losses[k] * 100, 1), "usual": round(usual[k] * 100, 1)} for k in order]


def _vote_view(con: sqlite3.Connection, usual: dict[int, Losses]) -> dict | None:
    """The next vote, and what the FIA has put to it."""
    if not _has_table(con, PAIRS):
        return None
    season = next_vote(con)
    pair, kinds, found = ballot(con, season), groups(con), _proposal(con, season)
    return {"season": season, "year": season - 1, "usually_big": season % 2 == 0, "open": bool(found),
            "pair": [{"group": g, "name": NAMES.get(g) or name(con, g), "big": kinds[g] == BIG, "lines": _lines(_on_the_ballot(con, season, g), usual[g])} for g in pair] if pair else []}


def view(con: sqlite3.Connection) -> dict | None:
    """Next season's car rules, or None for a save without the game's own tables for them."""
    if not all(_has_table(con, t) for t in ("Regulations_Proposals", *(t[0] for t in TABLES))):
        return None
    season, usual, kinds = _current_season(con) + 1, _defaults(con), groups(con)
    row, vote = _row(con, season), _vote(con, season)
    voted = (row[1] if row and row[1] is not None else _winner(vote[1])) if vote else None
    as_voted = not row or row[0] == row[1] and _losses(con, season, row[0]) == _on_the_ballot(con, season, row[0])
    chosen = None if as_voted else row[0]
    options = [{"group": NO_CHANGE, "name": "No change", "big": False, "lines": []}]
    for group in sorted((g for g in kinds if g in usual), key=lambda g: (kinds[g], list(NAMES).index(g) if g in NAMES else 99, g)):
        options.append({"group": group, "name": NAMES.get(group) or name(con, group), "big": kinds[group] == BIG, "lines": _lines(_losses(con, season, group), usual[group])})
    return {"season": season, "chosen": chosen, "voted": voted, "voted_name": name(con, voted) if voted else None, "held": bool(vote), "missed": _missed(con, season),
            "vote": _vote_view(con, usual), "shown": chosen if chosen is not None else voted, "options": options, "limits": LOSS_LIMITS}
