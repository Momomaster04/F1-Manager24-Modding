import json
import os
import random
import sqlite3
import struct
import tempfile
import time
import unittest
import zlib
from datetime import date
from pathlib import Path
from unittest import mock

from f1mod import development, edits, heritage, projects, rnd, rules, workshop
from f1mod.archive import Archive
from f1mod.panel import apply_changes, autopilot, create_app, list_saves
from f1mod.queries import career_id
from f1mod.savefile import Save
from test_panel import open_db

POWER, ERS, GEARBOX = (0, 10), (1, 15), (2, 15)


def serial(year: int, month: int, day: int) -> int:
    """A date the way the game counts days."""
    return (date(year, month, day) - date(2025, 8, 4)).days + 45873


def career(races: int = 12, season: int = 2027) -> sqlite3.Connection:
    """The test career in March of a season, run by Renault's works team, with races to come."""
    con = open_db()
    con.executescript("DROP TABLE IF EXISTS Finance_Transactions; CREATE TABLE IF NOT EXISTS Save_Weekend (ID INTEGER); DELETE FROM Races; CREATE TABLE Finance_Transactions "
                      "(TeamID INTEGER, Day INTEGER, Value INTEGER, TransactionType INTEGER, Reference INTEGER, AffectsCostCap INTEGER);")
    day, old = serial(season, 3, 1), con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
    con.execute("UPDATE Player_State SET Day = ?, CurrentSeason = ?", (day, season))
    if season != old:
        con.execute("INSERT INTO Parts_TeamHistory (SeasonID, TeamID, EngineManufacturer) SELECT ?, TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ?", (season, old))
    works = con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers WHERE Name = 'Renault'").fetchone()[0]
    con.execute("UPDATE Player SET TeamID = ?", (works,))
    con.execute("DELETE FROM Finance_TeamBalance WHERE TeamID = ?", (works,))
    con.execute("INSERT INTO Finance_TeamBalance VALUES (?, 50000000)", (works,))
    for i in range(races):
        con.execute("INSERT INTO Races (RaceID, SeasonID, Day, State, TrackID) VALUES (?, ?, ?, 0, 1)", (900 + i, season, day + 7 * (i + 1)))
    con.commit()
    return con


def race(con: sqlite3.Connection, count: int = 1) -> None:
    for race_id, day in con.execute("SELECT RaceID, Day FROM Races WHERE State = 0 ORDER BY Day LIMIT ?", (count,)).fetchall():
        con.execute("UPDATE Races SET State = 2 WHERE RaceID = ?", (race_id,))
        con.execute("UPDATE Player_State SET Day = ?", (day + 1,))


def new_season(con: sqlite3.Connection) -> int:
    season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0] + 1
    con.execute("UPDATE Player_State SET CurrentSeason = ?, Day = ?", (season, serial(season, 1, 5)))
    con.execute("INSERT INTO Parts_TeamHistory (SeasonID, TeamID, EngineManufacturer) SELECT ?, TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ?", (season, season - 1))
    return season


def start(part=0, stat=10, push="safe", day=0, seed=1, target="now") -> dict:
    return {"kind": "start", "target": target, "part": part, "stat": stat, "push": push, "day": day or 10**6, "seed": seed}


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.con = career()
        self.addCleanup(self.con.close)
        self.mine = projects.player_maker(self.con)

    def stat(self, key, maker=None):
        design = dict((m, d) for m, _, d in development.makers(self.con))[maker or self.mine][key[0]]
        return development._stat(self.con, design, key[1])[0]

    def part(self, number, target="now"):
        return next(t for t in projects.view(self.con)["targets"] if t["key"] == target)["parts"][number]

    def engines(self):
        return {(m, k): projects.reading(self.con, m, k) for m, _, _ in development.makers(self.con) for k in projects.STATS}

    def balance(self):
        return projects.view(self.con)["balance"]

    def test_a_project_costs_money_takes_races_and_then_improves_the_part(self):
        before = self.stat(POWER)
        done, problems = projects.apply_choices(self.con, [start()])
        self.assertEqual((problems, self.balance()), ([], 45_000_000))
        self.assertEqual(self.con.execute("SELECT Value, TransactionType FROM Finance_Transactions").fetchall(), [(-5_000_000, 0)])
        race(self.con, 2)
        projects.advance(self.con, 1)
        self.assertEqual(self.stat(POWER), before)
        race(self.con)
        projects.advance(self.con, 1)
        self.assertGreater(self.stat(POWER), before)
        self.assertEqual(self.part(0)["project"], None)

    def test_races_played_in_one_go_or_one_by_one_finish_the_same_project(self):
        other = career()
        self.addCleanup(other.close)
        for con in (self.con, other):
            projects.apply_choices(con, [start(seed=9)])
        for _ in range(4):
            race(self.con)
            projects.advance(self.con, 1)
        race(other, 4)
        projects.advance(other, 1)
        row = "SELECT EndDay, Before, After FROM F1Mod_EngineProjects WHERE ManufacturerID = ? AND Status = 'done'"
        self.assertEqual(self.con.execute(row, (self.mine,)).fetchall(), other.execute(row, (self.mine,)).fetchall())

    def test_results_stay_within_what_the_page_promised_most_of_the_time(self):
        low, high = projects.expected(self.con, self.mine, POWER, "safe", "now", 2027)
        inside, before = 0, self.stat(POWER)
        for seed in range(100):
            self.con.execute("SAVEPOINT t")
            projects.apply_choices(self.con, [start(seed=seed)])
            race(self.con, 3)
            projects.advance(self.con, 1)
            inside += low - 0.05 <= self.stat(POWER) - before <= high + 0.05
            self.con.execute("ROLLBACK TO t")
        self.assertGreater(inside, 75)

    def test_the_cap_holds_for_everyone(self):
        _, problems = projects.apply_choices(self.con, [{"kind": "cap", "value": 12_000_000}, start(push="aggressive"), start(push="normal")])
        self.assertEqual(len(problems), 1)
        self.assertIn("cost cap", problems[0])
        for _ in range(12):
            race(self.con)
            projects.advance(self.con, 3)
        for maker in projects.view(self.con)["everyone"]:
            self.assertLessEqual(maker["spent"], 12_000_000)

    def test_rivals_develop_too_and_customers_get_it_a_race_later(self):
        projects.apply_choices(self.con, [start()])
        projects.advance(self.con, 1)
        rivals = [m for m in projects.view(self.con)["everyone"] if not m["yours"]]
        self.assertTrue(all(m["running"] for m in rivals))
        self.con.execute("DELETE FROM F1Mod_EngineProjects WHERE ManufacturerID != ?", (self.mine,))
        behind = len(development.customers_behind(self.con))
        race(self.con)
        projects.advance(self.con, 1)
        self.assertEqual(development.customers_behind(self.con), [], f"{behind} were behind")

    def test_only_one_project_per_part_and_only_real_ones(self):
        projects.apply_choices(self.con, [start()])
        for bad in (start(), start(part=0, stat=15), start(push="huge"), {"kind": "start"}, {"kind": "what"}, {"kind": "cancel", "project": 99}):
            done, problems = projects.apply_choices(self.con, [bad])
            self.assertEqual((done, len(problems)), ([], 1), bad)
        self.assertEqual(self.balance(), 45_000_000)

    def test_the_cap_is_the_real_one_until_you_set_your_own(self):
        self.assertEqual([projects.cap(self.con, s) for s in (2024, 2025, 2026, 2030)], [95_000_000, 95_000_000, 130_000_000, 130_000_000])
        projects.apply_choices(self.con, [{"kind": "cap", "value": 60_000_000}])
        self.assertEqual([projects.cap(self.con, s) for s in (2025, 2026)], [60_000_000, 60_000_000])

    def test_a_racing_engine_has_few_hours_and_a_new_one_has_its_own(self):
        season = projects._season(self.con)
        allowed = projects.hours(self.con, self.mine, season, "now", 0)[1]
        self.assertIn(allowed, (400, 520))  # more when it's far behind
        _, problems = projects.apply_choices(self.con, [start(push="aggressive")])
        self.assertEqual(problems, [])
        self.assertEqual(projects.hours(self.con, self.mine, season, "now", 0), (160, allowed))
        self.assertEqual(projects.hours(self.con, self.mine, season, "now", 1), (0, 400))
        self.assertEqual(projects.hours(self.con, self.mine, season, "regs", 0)[0], 0)
        with mock.patch.object(projects, "hours", return_value=(350, 400)):
            _, problems = projects.apply_choices(self.con, [start(part=1, stat=15, push="normal")])
        self.assertEqual(problems, ["that takes 100 test hours, but only 50 are left"])

    def test_cancelled_projects_only_use_the_hours_they_ran(self):
        season = projects._season(self.con)
        projects.apply_choices(self.con, [start(push="aggressive")])
        race(self.con)
        projects.apply_choices(self.con, [{"kind": "cancel", "project": 1}])
        self.assertEqual(projects.hours(self.con, self.mine, season, "now", 0)[0], 32)

    def test_the_two_years_before_an_overhaul_bring_hours_and_a_lower_cap(self):
        self.con.execute("DELETE FROM F1Mod_EngineRules") if projects._has_table(self.con, "F1Mod_EngineRules") else None
        self.assertEqual([projects.hours(self.con, self.mine, s, "regs", 0)[1] for s in (2023, 2024, 2025)], [300, 1800, 1800])
        self.assertEqual([projects.hours(self.con, self.mine, s, "regs", 1)[1] for s in (2023, 2024, 2025)], [200, 1130, 1130])
        self.assertEqual(projects.hours(self.con, self.mine, 2026, "now", 1)[1], 500)
        self.assertEqual(projects.cap(self.con, 2028), 130_000_000)
        with mock.patch.object(rules, "next_overhaul", return_value=2030):
            self.assertEqual([projects.cap(self.con, s) for s in (2027, 2028, 2029)], [130_000_000, 95_000_000, 95_000_000])

    def test_rivals_keep_to_their_hours(self):
        projects.apply_choices(self.con, [start()])
        season = projects._season(self.con)
        for _ in range(12):
            race(self.con)
            projects.advance(self.con, 5)
        for maker, _, _ in development.makers(self.con):
            for part in (0, 1):
                used, allowed = projects.hours(self.con, maker, season, "now", part)
                self.assertLessEqual(used, allowed)

    def test_cancelling_before_a_race_gives_everything_back(self):
        projects.apply_choices(self.con, [start()])
        projects.apply_choices(self.con, [{"kind": "cancel", "project": 1}])
        self.assertEqual(self.balance(), 50_000_000)

    def test_cancelling_gives_half_back(self):
        projects.apply_choices(self.con, [start()])
        race(self.con)
        projects.apply_choices(self.con, [{"kind": "cancel", "project": 1}])
        self.assertEqual(self.balance(), 47_500_000)
        self.assertEqual(projects.spent(self.con, self.mine, projects.view(self.con)["season"]), 2_500_000)

    def test_engines_cant_change_before_2026_but_the_new_one_can_be_researched(self):
        con = self.con = career(24, 2024)
        self.addCleanup(con.close)
        self.assertTrue(projects.due(con))  # new careers follow the calendar without being asked
        projects.advance(con, 1)
        before = self.engines()
        for target in ("now", "next"):
            self.assertIn("frozen", projects.apply_choices(con, [start(target=target)])[1][0])
        self.assertEqual(projects.apply_choices(con, [start(target="regs"), start(part=1, stat=90, target="regs")])[1], [])
        for _ in range(24):
            race(con)
            projects.advance(con, 2)
        self.assertEqual(self.engines(), before)
        self.assertGreater(projects.research(con, self.mine, 2026, POWER), 0)

    def test_projects_running_from_before_the_freeze_are_stopped_and_refunded(self):
        with mock.patch.object(rules, "FIRST_OVERHAUL", 2020):
            projects.apply_choices(self.con, [start()])
        self.con.execute("UPDATE Player_State SET CurrentSeason = 2025, Day = ?", (serial(2025, 8, 4),))
        self.con.execute("UPDATE F1Mod_Settings SET Value = '2025' WHERE Key = 'EngineSeason'")
        self.con.execute("UPDATE F1Mod_Settings SET Value = ? WHERE Key = 'EngineProjectsDay'", (serial(2025, 8, 4),))
        self.assertTrue(projects.due(self.con))
        projects.advance(self.con, 1)
        self.assertEqual(self.balance(), 50_000_000)
        self.assertEqual(projects.advance(self.con, 1), [])

    def test_a_freeze_allows_reliability_only(self):
        projects.apply_choices(self.con, [start(), {"kind": "rule", "season": 2028, "rule": "freeze", "day": 10**6}])
        new_season(self.con)
        projects.advance(self.con, 1)
        self.assertEqual(self.balance(), 50_000_000)
        self.assertIn("Frozen", projects.apply_choices(self.con, [start()])[1][0])
        self.assertEqual(projects.apply_choices(self.con, [start(part=1, stat=15)])[1], [])

    def test_work_on_next_seasons_engine_arrives_with_the_season(self):
        projects.apply_choices(self.con, [start(target="next"), start(part=2, stat=15, target="next", push="aggressive")])
        before = self.stat(POWER)
        race(self.con, 3)
        projects.advance(self.con, 1)
        self.assertEqual(self.stat(POWER), before)
        new_season(self.con)
        projects.advance(self.con, 1)
        self.assertGreater(self.stat(POWER), before)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM F1Mod_EngineProjects WHERE ManufacturerID = ? AND Status = 'running'", (self.mine,)).fetchone(), (0,))

    def test_minor_changes_help_their_own_area_and_give_an_extra_upgrade(self):
        gain = lambda key: projects._mean_gain(self.con, self.mine, key, "normal", "next", 2027)[0]
        before = [gain(POWER), gain((0, 14))]
        projects.apply_choices(self.con, [{"kind": "rule", "season": 2028, "rule": "minor", "focus": "power", "day": 10**6}])
        self.assertAlmostEqual(gain(POWER), before[0] * projects.FOCUS_GAIN)
        self.assertAlmostEqual(gain((0, 14)), before[1])
        allowed = projects._earned(self.con, 2027)
        self.assertEqual(projects._earned(self.con, 2028), {m: n + 1 for m, n in allowed.items()})

    def test_further_behind_means_more_upgrades_and_they_run_out(self):
        gaps, allowed = projects.behind(self.con), projects._earned(self.con, 2027)
        self.assertEqual(allowed[min(gaps, key=gaps.get)], 3)
        self.assertEqual(sorted(allowed, key=gaps.get), sorted(allowed, key=lambda m: (allowed[m], gaps[m])))
        projects.apply_choices(self.con, [start()])
        self.con.execute("INSERT OR REPLACE INTO F1Mod_EngineUpgrades VALUES (2027, ?, 1)", (self.mine,))
        self.assertIn("upgrades", projects.apply_choices(self.con, [start(part=1, stat=90)])[1][0])
        self.assertEqual(projects.apply_choices(self.con, [start(part=1, stat=15)])[1], [])  # reliability isn't limited

    def test_electric_power_moves_the_engines_own_power(self):
        projects.apply_choices(self.con, [start(part=1, stat=90)])
        before = self.stat(POWER)
        race(self.con, 3)
        projects.advance(self.con, 1)
        self.assertGreater(projects.electric(self.con, self.mine), projects.ELECTRIC_START)
        self.assertGreater(self.stat(POWER), before)

    def test_an_announced_overhaul_gives_everyone_a_new_engine_and_research_pays_off(self):
        season = new_season(self.con)
        self.assertIn("No overhaul", projects.apply_choices(self.con, [start(target="regs")])[1][0])
        self.assertEqual(projects.apply_choices(self.con, [{"kind": "announce", "season": season + 2, "focus": "power", "day": 10**6}, start(target="regs")])[1], [])
        average = lambda points: sum(self.overhauled(seed, points) for seed in range(30)) / 30
        self.assertGreater(average(500), average(0) + 3)

    def overhauled(self, seed, points):
        self.con.execute("SAVEPOINT t")
        projects._add_research(self.con, self.mine, 2030, POWER, points)
        for _ in range(2):
            new_season(self.con)
        projects.advance(self.con, seed)
        value = self.stat(POWER)
        self.con.execute("ROLLBACK TO t")
        return value

    def test_expertise_gives_next_seasons_engine_a_better_start(self):
        projects._tables(self.con)
        design = projects._design(self.con, self.mine, 0)
        self.con.execute("UPDATE Parts_Designs_StatValues SET Value = 400, UnitValue = 88 WHERE DesignID = ? AND PartStat = 10", (design,))
        season = self.con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
        for known, rule, after in ((600, "same", 472), (600, "minor", 472), (300, "same", 436), (0, "same", 400), (600, "freeze", 400), (600, "locked", 400)):
            with self.subTest(known=known, rule=rule):
                self.con.execute("SAVEPOINT t")
                workshop.set_expertise(self.con, self.mine, POWER, known)
                workshop.set_expertise(self.con, self.mine, projects.ELECTRIC, 0)  # it would move power too
                self.con.execute("DELETE FROM F1Mod_EngineResearch")
                self.con.execute("UPDATE F1Mod_EngineProjects SET Status = 'cancelled' WHERE Status = 'running'")
                with mock.patch.object(rules, "rule", lambda con, s: (rule, "power" if rule == "minor" else None)):
                    projects._new_season(self.con, season + 1, 10**5, random.Random(1))
                self.assertAlmostEqual(projects.reading(self.con, self.mine, POWER)[1], after, delta=3)
                self.con.execute("ROLLBACK TO t")

    def test_the_page_shows_what_expertise_gives_next_season(self):
        workshop.make_tables(self.con)
        score = projects.reading(self.con, self.mine, POWER)[1]
        workshop.set_expertise(self.con, self.mine, POWER, 500)
        shown = {s["key"]: s["lift"] for s in self.part(0, "now")["stats"]}
        self.assertEqual(shown["Power"], round(200 * 0.5 * (1000 - score) / 1000 / 50, 1))

    def test_2026_changes_reliability_most_then_power_and_ers_then_fuel(self):
        projects._tables(self.con)
        moved = {k: 0.0 for k in projects.STATS}
        for seed in range(60):
            self.con.execute("SAVEPOINT t")
            before = {(m, k): min(1000, max(0, projects.reading(self.con, m, k)[1])) for m, _, _ in development.makers(self.con) for k in projects.STATS}
            plan = projects._overhaul_plan(self.con, 2026, "ers", random.Random(seed))
            for maker in plan:
                new = {(c["part_type"], c["stat"]): edits.stat_score(c["part_type"], c["stat"], c["after"]) for c in maker["changes"]}
                new[projects.ELECTRIC] = projects.electric(self.con, maker["maker_id"])
                for k in moved:
                    moved[k] += abs(new[k] - before[maker["maker_id"], k])
            self.con.execute("ROLLBACK TO t")
        self.assertGreater(sum(moved[k] for k in projects.RELIABILITY) / 3, moved[POWER])
        self.assertGreater(moved[POWER], moved[projects.FUEL])
        self.assertGreater(moved[projects.ELECTRIC], moved[projects.FUEL])

    def test_a_score_above_the_games_limit_doesnt_lift_everyones_new_engine(self):
        projects._tables(self.con)
        def plan(score):
            self.con.execute("SAVEPOINT t")
            design = projects._design(self.con, self.mine, 1)
            self.con.execute("UPDATE Parts_Designs_StatValues SET Value = ? WHERE DesignID = ? AND PartStat = 15", (score, design))
            found = [[c["after"] for c in m["changes"]] for m in projects._overhaul_plan(self.con, 2026, "ers", random.Random(1)) if m["maker_id"] != self.mine]
            self.con.execute("ROLLBACK TO t")
            return found
        self.assertEqual(plan(1000), plan(2500))

    def test_a_save_from_before_seasons_were_noted_down_still_gets_its_overhaul(self):
        con = self.con = career(0, 2025)
        self.addCleanup(con.close)
        projects.advance(con, 1)
        con.execute("DELETE FROM F1Mod_Settings WHERE Key = 'EngineSeason'")
        before = self.engines()
        new_season(con)
        self.assertTrue(projects.due(con))
        projects.advance(con, 1)
        self.assertNotEqual(self.engines(), before)
        self.assertFalse(projects.due(con))

    def facilities(self, team, level, condition=1.0, skill=None):
        self.con.executescript("CREATE TABLE IF NOT EXISTS Buildings (BuildingID INTEGER, UpgradeLevel INTEGER); CREATE TABLE IF NOT EXISTS Buildings_HQ "
                               "(BuildingID INTEGER, BuildingType INTEGER, TeamID INTEGER, DegradationValue REAL);")
        self.con.execute("DELETE FROM Buildings_HQ WHERE TeamID = ?", (team,))
        for kind in workshop.NAMES:
            self.con.execute("INSERT INTO Buildings VALUES (?, ?)", (kind * 1000 + level, level))
            self.con.execute("INSERT INTO Buildings_HQ VALUES (?, ?, ?, ?)", (kind * 1000 + level, kind, team, condition))
        self.con.execute("DELETE FROM Buildings WHERE rowid NOT IN (SELECT MIN(rowid) FROM Buildings GROUP BY BuildingID)")
        if skill is not None:
            self.con.execute("CREATE TABLE IF NOT EXISTS Staff_PerformanceStats (StaffID INTEGER, StatID INTEGER, Val INTEGER)")
            self.con.execute("DELETE FROM Staff_GameData WHERE StaffID = 9001")
            self.con.execute("DELETE FROM Staff_Contracts WHERE StaffID = 9001")
            self.con.execute("DELETE FROM Staff_PerformanceStats WHERE StaffID = 9001")
            self.con.execute("INSERT INTO Staff_GameData (StaffID, StaffType) VALUES (9001, 1)")
            self.con.execute("INSERT INTO Staff_Contracts (StaffID, ContractType, TeamID, PosInTeam) VALUES (9001, 0, ?, 1)", (team,))
            self.con.execute("INSERT INTO Staff_PerformanceStats (StaffID, StatID, Val) VALUES (9001, 1, ?)", (skill,))

    def test_better_facilities_and_staff_mean_bigger_gains_and_fewer_failures(self):
        team, seen = workshop.works_team(self.con, self.mine), []
        for level, condition, skill in ((0, 1.0, 50), (4, 0.3, 50), (4, 1.0, 50), (4, 1.0, 95), (5, 1.0, 95)):
            self.facilities(team, level, condition, skill)
            seen.append((projects._mean_gain(self.con, self.mine, POWER, "normal", "now", 2027)[0], projects._mean_gain(self.con, self.mine, ERS, "normal", "now", 2027)[0],
                         -projects.risk(self.con, self.mine, "aggressive")))
        for i in range(3):
            self.assertEqual([s[i] for s in seen], sorted(s[i] for s in seen))
            self.assertLess(seen[0][i], seen[-1][i])

    def test_projects_teach_and_an_overhaul_makes_part_of_it_useless(self):
        known = lambda: workshop.expertise(self.con, self.mine, POWER, projects.reading(self.con, self.mine, POWER)[1])
        before = known()
        projects.apply_choices(self.con, [start()])
        race(self.con, 3)
        projects.advance(self.con, 1)
        after = known()
        self.assertGreater(after, before)
        with mock.patch.object(rules, "rule", lambda con, season: ("overhaul", "power")):
            new_season(self.con)
            projects.advance(self.con, 1)
        self.assertAlmostEqual(known(), after * 0.4)

    def test_a_new_engine_starts_from_what_the_facilities_give(self):
        con = self.con = career(0, 2024)
        self.addCleanup(con.close)
        team = workshop.works_team(con, self.mine)
        shares = []
        for level in (0, 5):
            self.facilities(team, level)
            shares.append(self.part(0, "regs")["stats"][0]["value"])
        self.assertGreater(shares[0], 5)
        self.assertGreater(shares[1], shares[0] + 5)

    def test_research_in_the_wrong_direction_is_worth_less_until_you_turn_back(self):
        con = self.con = career(12, 2024)
        self.addCleanup(con.close)
        with mock.patch.object(projects, "WRONG_WAY", (1, 0)), mock.patch.object(projects, "NOTICED", (0, 0)):
            projects.apply_choices(con, [start(target="regs")])
            race(con, 3)
            projects.advance(con, 1)
        value = lambda **o: projects.new_engine(con, self.mine, 2026, POWER, **o)
        self.assertGreater(value(), value(honest=True))  # nobody knows yet
        self.assertFalse(self.part(0, "regs")["stats"][0]["wrong_way"])
        redirect = {"kind": "redirect", "part": 0, "stat": 10}
        self.assertEqual(len(projects.apply_choices(con, [redirect])[1]), 1)
        with mock.patch.object(projects, "NOTICED", (1, 0)):
            projects.apply_choices(con, [start(target="regs")])
            race(con, 3)
            projects.advance(con, 1)
        self.assertTrue(self.part(0, "regs")["stats"][0]["wrong_way"])
        found = value()
        self.assertEqual(projects.apply_choices(con, [redirect])[1], [])
        self.assertAlmostEqual(value(), found)
        self.assertFalse(self.part(0, "regs")["stats"][0]["wrong_way"])

    def test_a_failure_hurts_a_related_stat(self):
        fuel = (0, 6)
        with mock.patch.object(projects, "risk", lambda *a: 1.0), mock.patch.object(projects, "SIDE_EFFECTS", {POWER: (fuel,)}):
            before = self.stat(fuel)
            projects.apply_choices(self.con, [start()])
            race(self.con, 3)
            projects.advance(self.con, 1)
        self.assertLess(self.stat(fuel), before)

    def test_strong_engines_make_faster_cars_and_it_can_be_taken_off(self):
        self.con.execute("DELETE FROM Parts_Designs WHERE DesignID BETWEEN 5000 AND 5999")
        teams = [t for t, in self.con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers ORDER BY TeamID")]
        for i, team in enumerate(teams):
            self.con.execute("INSERT INTO Parts_Designs (DesignID, TeamID, PartType, ValidFrom, DayCompleted) VALUES (?, ?, 5, 2027, 1)", (5000 + i, team))
            self.con.execute("INSERT INTO Parts_Designs_StatValues (DesignID, PartStat, Value, UnitValue) VALUES (?, 4, 500, 50)", (5000 + i,))
        read = lambda: {t: v for t, v in self.con.execute("SELECT TeamID, Value FROM Parts_Designs JOIN Parts_Designs_StatValues USING (DesignID) WHERE DesignID BETWEEN 5000 AND 5999")}
        projects.advance(self.con, 1)
        projects.apply_choices(self.con, [start(part=1, stat=15)])
        projects.advance(self.con, 1)
        power = {workshop.works_team(self.con, m): projects.reading(self.con, m, POWER)[1] for m, _, _ in development.makers(self.con)}
        cars = read()
        self.assertEqual(sorted(cars, key=cars.get), sorted(cars, key=power.get))
        self.assertLess(cars[min(power, key=power.get)], 500)
        self.assertGreater(cars[max(power, key=power.get)], 500)
        for _ in range(3):  # it isn't added again and again
            workshop.match_car(self.con)
        self.assertEqual(read(), cars)
        shown = {d["design"]: d["stats"]["4"] for d in rnd.car_snapshot(self.con)["designs"] if 5000 <= d["design"] < 6000}
        self.assertEqual(set(shown.values()), {50})  # the charts show what the team developed
        projects.turn_off(self.con)
        self.assertEqual({round(v, 6) for v in read().values()}, {500})

    def test_a_hot_engine_costs_cooling_and_older_saves_are_carried_over(self):
        team = workshop.works_team(self.con, self.mine)
        self.con.execute("INSERT INTO Parts_Designs (DesignID, TeamID, PartType, ValidFrom, DayCompleted) VALUES (5100, ?, 6, 2027, 1)", (team,))
        self.con.execute("CREATE TABLE F1Mod_TopSpeed (DesignID INTEGER PRIMARY KEY, Added REAL)")
        self.con.execute("INSERT INTO F1Mod_TopSpeed VALUES (5100, -30)")  # the first version's note: the part's own drag is 500
        self.con.executemany("INSERT INTO Parts_Designs_StatValues (DesignID, PartStat, Value, UnitValue) VALUES (5100, ?, ?, ?)", [(4, 470, 47), (5, 500, 50)])
        read = lambda: dict(self.con.execute("SELECT PartStat, Value FROM Parts_Designs_StatValues WHERE DesignID = 5100"))
        engine = self.con.execute("SELECT MAX(DesignID) FROM Parts_Designs WHERE TeamID = ? AND PartType = 0", (team,)).fetchone()[0]
        cooling = []
        for heat in (0, 1000):
            self.con.execute("UPDATE Parts_Designs_StatValues SET Value = ? WHERE DesignID = ? AND PartStat = 14", (heat, engine))
            workshop.match_car(self.con)
            cooling.append(read()[5])
        self.assertLess(cooling[0], 500)
        self.assertLess(cooling[0], cooling[1])
        workshop.undo_car(self.con)
        self.assertEqual({k: round(v, 6) for k, v in read().items()}, {4: 500, 5: 500})

    def test_rivals_mostly_choose_what_helps_most_but_not_always(self):
        projects._tables(self.con)
        rival = next(m for m, _, _ in development.makers(self.con) if m != self.mine)
        for key in projects.PERFORMANCE_STATS:
            projects._change(self.con, rival, key, 500)
        value = {k: projects._value(self.con, rival, k, "now", 2027) for k in projects.PERFORMANCE_STATS}
        self.assertEqual(max(value, key=value.get), POWER)
        picked = []
        for seed in range(60):
            self.con.execute("SAVEPOINT try")
            projects._rival_starts(self.con, rival, projects._today(self.con), 2027, random.Random(seed))
            picked += [p["PartStat"] for p in projects._rows(self.con, "ManufacturerID = ? AND PartType = 0", (rival,)) if p["Target"] == "now"]
            self.con.execute("ROLLBACK TO try")
        self.assertGreater(picked.count(POWER[1]), len(picked) * 0.4)
        self.assertLess(picked.count(POWER[1]), len(picked))

    def test_heritage_follows_the_real_record_and_helps_development(self):
        order = [heritage.rating(n) for n in ("Ferrari", "Mercedes", "Honda", "Porsche", "Audi", "BMW", "Lamborghini", "Somebody new")]
        self.assertEqual(order, sorted(order, reverse=True))
        self.assertTrue(all(0 <= heritage.rating(n) <= 100 for n in heritage.RECORDS))
        self.assertEqual(heritage.record("Porsche"), "26 F1 wins, 2 F1 titles, 19 Le Mans wins")
        gains = []
        for name in ("Lamborghini", "Ferrari"):
            self.con.execute("UPDATE Parts_Enum_EngineManufacturers SET Name = ? WHERE Value = ?", (name, self.mine))
            gains.append(projects._mean_gain(self.con, self.mine, POWER, "normal", "now", 2027)[0])
        self.assertLess(gains[0] * 1.1, gains[1])

    def test_calling_an_overhaul_off_refunds_its_research(self):
        season = new_season(self.con)
        announce = {"kind": "announce", "season": season + 2, "focus": "ers", "day": 10**6}
        projects.apply_choices(self.con, [announce, start(target="regs")])
        self.assertEqual(self.balance(), 45_000_000)
        projects.apply_choices(self.con, [{**announce, "focus": None}])
        self.assertEqual(self.balance(), 50_000_000)

    def test_the_save_editors_yearly_copy_doesnt_undo_development(self):
        self.con.executescript("""DROP TABLE IF EXISTS Custom_Engines_Stats; CREATE TABLE Custom_Engines_Stats (engineId INTEGER, designId INTEGER, partStat INTEGER, unitValue REAL, Value REAL);
            INSERT INTO Custom_Engines_Stats SELECT m.EngineDesignID, s.DesignID, s.PartStat, s.UnitValue, s.Value FROM Parts_Enum_EngineManufacturers m
            JOIN Parts_Designs_StatValues s ON s.DesignID IN (m.EngineDesignID, m.EngineDesignID + 1, m.EngineDesignID + 2);
            INSERT INTO Custom_Engines_Stats VALUES (17, 17, 10, 67, 5);""")
        projects.apply_choices(self.con, [start(), start(part=1, stat=15), start(part=2, stat=15)])
        race(self.con, 3)
        projects.advance(self.con, 1)
        for _, _, (engine, ers, gearbox) in ((m, n, d.values()) for m, n, d in development.makers(self.con)):
            for master, copy in ((engine, engine), (ers, engine + 2), (gearbox, engine + 1)):  # the editor reads these two the other way round
                kept = dict(self.con.execute("SELECT partStat, unitValue FROM Custom_Engines_Stats WHERE engineId = ? AND designId = ?", (engine, copy)))
                real = dict(self.con.execute("SELECT PartStat, UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ?", (master,)))
                self.assertEqual(kept, {k: real[k] for k in kept})
        self.assertEqual(self.con.execute("SELECT unitValue FROM Custom_Engines_Stats WHERE engineId = 17").fetchone(), (67,))

    def test_customers_of_a_supplier_cant_develop(self):
        works = {t for t, in self.con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers")}
        other = next(t for t, in self.con.execute("SELECT TeamID FROM Teams WHERE Formula = 1") if t not in works)
        self.con.execute("UPDATE Player SET TeamID = ?", (other,))
        self.assertEqual([t["parts"] for t in projects.view(self.con)["targets"]], [[], [], []])
        self.assertIn("works team", projects.apply_choices(self.con, [start()])[1][0])

    def test_nothing_happens_in_careers_that_dont_use_them(self):
        before = list(self.con.iterdump())
        race(self.con, 0)
        self.assertFalse(projects.due(self.con))
        self.assertEqual(projects.advance(self.con, 1), [])
        projects.view(self.con)
        self.assertEqual(list(self.con.iterdump()), before)

    def test_turning_it_off_stops_everything(self):
        projects.apply_choices(self.con, [start()])
        projects.advance(self.con, 1)
        projects.turn_off(self.con)
        self.assertEqual(self.balance(), 50_000_000)
        race(self.con, 5)
        self.assertFalse(projects.due(self.con))
        projects.apply_choices(self.con, [start()])
        self.assertTrue(projects.due(self.con))


class RulesTests(unittest.TestCase):
    def setUp(self):
        self.con = career(0)
        self.addCleanup(self.con.close)

    def test_the_first_years_are_fixed(self):
        self.assertEqual([rules.rule(self.con, s) for s in (2024, 2025, 2026, 2027)], [("locked", None), ("locked", None), ("overhaul", "ers"), ("same", None)])
        for season, today in ((2025, serial(2024, 4, 1)), (2026, serial(2025, 4, 1))):
            with self.assertRaisesRegex(ValueError, "already settled"):
                rules.set_rule(self.con, season, "freeze", None, today)

    def test_overhauls_need_two_years_notice_and_four_years_between(self):
        for season, today in ((2029, serial(2027, 4, 1)), (2030, serial(2028, 5, 1)), (2031, serial(2028, 4, 1)), (2029, serial(2028, 4, 1))):
            with self.assertRaises(ValueError):
                rules.announce(self.con, season, "power", today)
        self.assertEqual(rules.earliest_overhaul(self.con, serial(2028, 4, 30)), 2030)
        self.assertEqual(rules.earliest_overhaul(self.con, serial(2028, 5, 1)), 2031)  # missed 2028, so 2029 is the next chance
        rules.announce(self.con, 2031, "fuel", serial(2029, 4, 30))
        self.assertEqual(rules.next_overhaul(self.con, 2029), 2031)
        self.assertEqual(rules.earliest_overhaul(self.con, serial(2029, 6, 1)), 2035)
        with self.assertRaisesRegex(ValueError, "already settled"):
            rules.set_rule(self.con, 2031, "freeze", None, serial(2030, 3, 1))

    def test_next_seasons_rules_are_chosen_by_the_end_of_april(self):
        self.assertEqual(rules.set_rule(self.con, 2028, "minor", "fuel", serial(2027, 4, 30)), ["2028 engine rules: No change → Minor changes (Fuel efficiency)"])
        for season, name, focus, today in ((2028, "freeze", None, serial(2027, 5, 1)), (2029, "freeze", None, serial(2027, 4, 1)), (2028, "minor", None, serial(2027, 4, 1)),
                                           (2028, "overhaul", "power", serial(2027, 4, 1))):
            with self.assertRaises(ValueError):
                rules.set_rule(self.con, season, name, focus, today)
        rules.set_rule(self.con, 2028, "same", None, serial(2027, 4, 2))
        self.assertEqual(rules.rule(self.con, 2028), ("same", None))


def as_save(con: sqlite3.Connection) -> bytes:
    con.commit()
    db = con.serialize()
    packed = zlib.compress(db * 3, 6)
    return b"GVAS" + bytes(60) + struct.pack("<4I", len(packed), len(db), len(db), len(db)) + packed


class AutopilotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saves, self.work = Path(tmp.name) / "saves", Path(tmp.name) / "work"
        self.saves.mkdir()
        self.con = career()
        self.addCleanup(self.con.close)
        self.career = career_id(self.con)
        self.write("autosave")
        self.choices = autopilot.Choices(self.work / "engine-choices.json")
        self.archive = Archive(self.work / "results.sqlite")
        self.client = create_app(self.saves, backup_dir=self.work / "backups", check_game=False, archive=self.archive, choices=self.choices).test_client()

    def write(self, slot, age=60):
        path = self.saves / f"{slot}.sav"
        path.write_bytes(as_save(self.con))
        os.utime(path, (time.time() - age,) * 2)

    def run_once(self, **options):
        return autopilot.run_once(self.choices, self.saves, self.work / "backups", list_saves(self.saves, {})[0], apply_changes, self.archive,
                                  **{"check_game": False, **options})

    def choose(self, origin="", **choice):
        return self.client.post("/ingame/choose", data=json.dumps(choice), headers={"Origin": origin} if origin else {})

    def programme(self, slot="autosave"):
        with Save.load(self.saves / f"{slot}.sav").read() as con:
            return projects.view(con)

    def test_a_choice_shows_at_once_but_waits_for_the_game_to_close(self):
        file = (self.saves / "autosave.sav").read_bytes()
        reply = self.choose(kind="start", part=0, stat=10, push="normal").get_json()["programme"]
        self.assertTrue(reply["targets"][0]["parts"][0]["project"]["waiting"])
        self.assertEqual((reply["balance"], len(reply["waiting"])), (40_000_000, 1))
        with mock.patch.object(autopilot, "game_running", return_value=True):
            self.assertEqual(self.run_once(check_game=True), [])
        self.assertEqual((self.saves / "autosave.sav").read_bytes(), file)
        self.assertEqual(self.run_once(), ["autosave"])
        self.assertEqual(self.programme()["balance"], 40_000_000)
        self.assertEqual(self.choices.waiting(self.career), [])
        self.assertEqual(self.run_once(), [])  # and not twice

    def test_only_the_newest_save_of_the_career_changes(self):
        self.write("save13", age=5000)
        other = (self.saves / "save13.sav").read_bytes()
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.assertEqual(self.run_once(), ["autosave"])
        self.assertEqual((self.saves / "save13.sav").read_bytes(), other)

    def test_a_save_still_being_written_is_left_alone(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.write("autosave", age=1)
        self.assertEqual(self.run_once(), [])
        self.assertEqual(self.run_once(settle=0), ["autosave"])

    def test_a_save_from_the_middle_of_a_race_weekend_waits(self):
        self.con.execute("INSERT INTO Save_Weekend VALUES (1)")
        self.write("autosave")
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.assertEqual(self.run_once(), [])
        self.con.execute("DELETE FROM Save_Weekend")
        self.write("autosave", age=50)
        self.assertEqual(self.run_once(), ["autosave"])

    def test_races_move_projects_on_without_any_new_choice(self):
        self.choose(kind="start", part=0, stat=10, push="safe")
        self.run_once()
        with Save.load(self.saves / "autosave.sav").read() as con:
            con.backup(self.con)
        race(self.con, 3)
        self.write("autosave")
        self.assertEqual(self.run_once(), ["autosave"])
        self.assertIsNone(self.programme()["targets"][0]["parts"][0]["project"])

    def test_it_can_be_undone_and_isnt_redone_by_itself(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.run_once()
        page = self.client.get("/s/autosave/changes").get_data(as_text=True)
        self.assertIn("Your choices", page)
        token = page.split('name="token" value="')[1].split('"')[0]
        self.client.post(f"/s/autosave/changes/{self.archive.edits('autosave')[0]['code']}/undo", data={"token": token})
        self.assertEqual((self.programme()["balance"], self.programme()["on"]), (50_000_000, False))
        self.assertEqual(self.run_once(), [])

    def test_choices_can_be_changed_or_taken_back(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.choose(kind="start", part=0, stat=10, push="safe")
        waiting = self.choices.waiting(self.career)
        self.assertEqual([c["push"] for c in waiting], ["safe"])
        reply = self.choose(kind="forget", id=waiting[0]["id"]).get_json()["programme"]
        self.assertEqual((reply["waiting"], reply["balance"]), ([], 50_000_000))

    def test_impossible_choices_are_explained_and_not_kept(self):
        self.choose(kind="cap", value=1_000_000)
        for bad in ({"kind": "start", "part": 0, "stat": 10, "push": "normal"}, {"kind": "start", "part": 7, "stat": 1, "push": "safe"}, {"kind": "cap"},
                    {"kind": "cap", "value": True}, {"kind": "cap", "value": -5}, {"kind": "rule", "season": 2050, "rule": "freeze"}, {"kind": "zzz"}):
            reply = self.choose(**bad)
            self.assertEqual((reply.status_code, len(reply.get_json()["programme"]["problems"])), (200, 1), bad)
        self.assertEqual(len(self.choices.waiting(self.career)), 1)

    def test_websites_cant_choose_anything(self):
        self.assertEqual(self.choose(origin="https://example.com", kind="cap", value=1).status_code, 403)
        self.assertEqual(self.client.post("/ingame/choose", data="x" * 5000).status_code, 413)
        self.assertEqual(self.client.post("/ingame/choose", data="not json").status_code, 400)
        self.assertEqual(self.choices.waiting(self.career), [])

    def test_a_damaged_choices_file_is_put_aside(self):
        self.choices.path.parent.mkdir(parents=True, exist_ok=True)
        self.choices.path.write_text("{oops")
        self.assertEqual(self.choices.waiting(self.career), [])
        self.assertTrue(self.choices.path.with_suffix(".damaged").exists())

    def test_the_panel_lists_projects_and_can_turn_them_off(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.assertIn("Waiting for the game to close", self.client.get("/s/autosave/development").get_data(as_text=True))
        self.run_once()
        page = self.client.get("/s/autosave/development").get_data(as_text=True)
        self.assertIn("Turn off engine projects", page)
        self.client.post("/s/autosave/development/projects/off", data={"token": page.split('name="token" value="')[1].split('"')[0]})
        self.assertFalse(self.programme()["on"])


if __name__ == "__main__":
    unittest.main()
