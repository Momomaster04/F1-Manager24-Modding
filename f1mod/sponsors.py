"""Who sponsors each team, and what they've paid this season. View only."""
from __future__ import annotations

import re
import sqlite3
from datetime import date

from .queries import f1_teams, team_colours, team_names

TITLE, OTHER = 0, 1  # Sponsorship_ActivePackages.SponsorType
UP_FRONT, ENGAGEMENT, RACE_BONUS = 36, 37, 38  # Finance_Enum_TransactionType


def sponsor_name(sponsor_id: str) -> str:
    """The save only has ids like 'EuroWireExchange', so put the spaces back."""
    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", sponsor_id)


def overview(con: sqlite3.Connection) -> dict:
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    names, colours = team_names(con), team_colours(con)
    deals: dict[int, dict] = {}
    for team, sponsor, kind, points in con.execute(
            "SELECT TeamID, SponsorID, SponsorType, Engagement FROM Sponsorship_ActivePackages ORDER BY TeamID, SponsorType, Slot"):
        mine = deals.setdefault(team, {"title": None, "engagement": None, "others": []})
        if kind == TITLE:
            mine["title"], mine["engagement"] = sponsor_name(sponsor), points
        else:
            mine["others"].append(sponsor_name(sponsor))
    first, last = ((date(y, 1, 1) - date(1899, 12, 30)).days for y in (season, season + 1))
    paid = {(team, kind): (total, count) for team, kind, total, count in con.execute(
        "SELECT TeamID, TransactionType, SUM(Value), COUNT(*) FROM Finance_Transactions WHERE TransactionType IN (?, ?, ?) "
        "AND Day >= ? AND Day < ? GROUP BY TeamID, TransactionType", (UP_FRONT, ENGAGEMENT, RACE_BONUS, first, last))}
    races = con.execute("SELECT COUNT(DISTINCT RaceID) FROM Sponsorship_RaceBonuses JOIN Races USING (RaceID) WHERE SeasonID = ?",
                        (season,)).fetchone()[0]
    rows = []
    for t in f1_teams(con):
        up_front, engagement, bonus = (paid.get((t, kind), (0, 0)) for kind in (UP_FRONT, ENGAGEMENT, RACE_BONUS))
        rows.append({"id": t, "name": names[t].strip(), "colour": colours.get(t, "#888888"),
                     **deals.get(t, {"title": None, "engagement": None, "others": []}),
                     "up_front": up_front[0], "engagement_paid": engagement[0], "bonus": bonus[0], "hits": bonus[1],
                     "total": up_front[0] + engagement[0] + bonus[0]})
    rows.sort(key=lambda r: (-r["total"], r["name"]))
    return {"view": "sponsors", "season": season, "teams": rows, "targets": races * 2,  # one target per driver
            "player_team": con.execute("SELECT TeamID FROM Player").fetchone()[0]}