"""Racing heritage: what an engine maker brings that isn't in any team's factory.

A team builds the car, and the maker builds the engine somewhere else, with its own people and history. So a maker gets a
fixed rating from 0 to 100 from its real record:
  60%  Formula 1 engines: races won (60 of the 100) and constructors' titles (40)
  20%  Le Mans: overall wins
  20%  everything else (GT and touring cars, rallying, IndyCar, motorbikes). There's no fair way to count that, so it's a judgement
Wins count by their square root: the first few say more about a maker than going from 200 to 210.

Records checked on 26 December 2026:
  https://en.wikipedia.org/wiki/List_of_Formula_One_engine_manufacturers
  https://en.wikipedia.org/wiki/List_of_24_Hours_of_Le_Mans_winners
Badged engines go to whoever built them: TAG's to Porsche, and Red Bull's of 2022 to 2025 to Honda.
"""
from __future__ import annotations

# name: (F1 wins, constructors' titles, Le Mans wins, everything else from 0 to 1)
RECORDS = {
    "Ferrari": (251, 16, 12, 0.7),
    "Mercedes": (254, 12, 2, 0.9),
    "Renault": (169, 12, 1, 0.6),
    "Honda": (89 + 17 + 38, 6 + 1 + 1, 0, 0.95),
    "Ford": (176 + 5, 10, 4, 0.85),
    "Porsche": (1 + 25, 0 + 2, 19, 0.95),
    "Audi": (0, 0, 13, 0.9),
    "BMW": (20, 0, 1, 0.85),
    "Toyota": (0, 0, 6, 0.9),
    "Alfa Romeo": (12, 0, 4, 0.6),
    "Peugeot": (0, 0, 3, 0.6),
    "Bentley": (0, 0, 6, 0.4),
    "Cadillac": (0, 0, 0, 0.7),
    "Lamborghini": (0, 0, 0, 0.4),
}
RECORDS["Red Bull Ford"] = RECORDS["Ford"]  # Red Bull have never built an engine themselves
F1, LE_MANS, OTHER = 0.6, 0.2, 0.2
MOST_WINS, MOST_TITLES, MOST_LE_MANS = 254, 16, 19
NEWCOMER = 5  # a maker with no racing history


def rating(name: str) -> int:
    """A maker's heritage, from 0 to 100."""
    if name not in RECORDS:
        return NEWCOMER
    wins, titles, le_mans, other = RECORDS[name]
    f1 = 0.6 * (wins / MOST_WINS) ** 0.5 + 0.4 * (titles / MOST_TITLES) ** 0.5
    return round(100 * (F1 * f1 + LE_MANS * (le_mans / MOST_LE_MANS) ** 0.5 + OTHER * other))


def record(name: str) -> str:
    """Where the rating comes from, in a few words."""
    if name not in RECORDS:
        return "No racing history"
    wins, titles, le_mans, _ = RECORDS[name]
    parts = [f"{n} {word}{'' if n == 1 else 's'}" for n, word in ((wins, "F1 win"), (titles, "F1 title"), (le_mans, "Le Mans win")) if n]
    return ", ".join(parts) or "No F1 or Le Mans wins"
