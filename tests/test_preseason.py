import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from f1mod import Save, preseason, projects, queries
from f1mod.people import OVERALL_WEIGHTS
from f1mod.panel import apply_changes, create_app, list_saves
from f1mod.panel.autopilot import Choices, note_test, run_once
from test_panel import make_career_save, open_db

FIRST, LAST = 45900, 45902


def prepare(con, day=FIRST - 5):
    """The test career with a preseason test coming up, two teams that can take part and no race run yet."""
    con.executescript(f"""
        CREATE TABLE IF NOT EXISTS Seasons_Deadlines (SeasonID INTEGER, DeadlineType INTEGER, Day INTEGER);
        INSERT INTO Seasons_Deadlines VALUES (2025, 11, {FIRST}), (2025, 12, {LAST});
        CREATE TABLE IF NOT EXISTS Save_Weekend (ID INTEGER);
        CREATE TABLE IF NOT EXISTS Parts_CarLoadout (TeamID INTEGER, LoadoutID INTEGER, PartType INTEGER, DesignID INTEGER, ItemID INTEGER);
        CREATE TABLE IF NOT EXISTS Parts_TeamExpertise (TeamID INTEGER, PartType INTEGER, PartStat INTEGER, Expertise REAL);
        INSERT INTO Parts_TeamExpertise SELECT TeamID, 3, 4, 500 FROM Teams WHERE Formula = 1;
        INSERT INTO Parts_TeamExpertise SELECT TeamID, 3, 15, 500 FROM Teams WHERE Formula = 1;
        DELETE FROM Races WHERE SeasonID = 2025 AND State = 2;
        DELETE FROM Staff_Contracts; DELETE FROM Staff_BasicData; DELETE FROM Staff_GameData;
        CREATE TABLE IF NOT EXISTS Staff_PerformanceStats (StaffID INTEGER, StatID INTEGER, Val INTEGER);
        ALTER TABLE Parts_Designs ADD COLUMN PartKnowledge REAL DEFAULT 0;
        DELETE FROM Parts_CarLoadout;
        INSERT INTO Parts_CarLoadout (TeamID, LoadoutID, PartType, DesignID) SELECT TeamID, 1, PartType, MIN(DesignID) FROM Parts_Designs GROUP BY TeamID, PartType;
    """)
    teams, stats = [t for (t,) in con.execute("SELECT TeamID FROM Teams WHERE Formula = 1")], OVERALL_WEIGHTS
    for i, (team, seat) in enumerate((t, s) for t in teams for s in (1, 2, 3)):
        con.execute("INSERT INTO Staff_GameData (StaffID, StaffType) VALUES (?, 0)", (700 + i,))
        con.execute("INSERT INTO Staff_BasicData (StaffID, FirstName, LastName) VALUES (?, 'Driver', ?)", (700 + i, f"Number {i}"))
        con.execute("INSERT INTO Staff_Contracts (StaffID, ContractType, TeamID, PosInTeam) VALUES (?, 0, ?, ?)", (700 + i, team, seat))
        con.executemany("INSERT INTO Staff_PerformanceStats (StaffID, StatID, Val) VALUES (?, ?, ?)", [(700 + i, s, 95 - 5 * seat) for s in stats])
    con.execute("UPDATE Player_State SET Day = ?", (day,))


def go_to(con, day):
    con.execute("UPDATE Player_State SET Day = ?", (day,))


class PreseasonTests(unittest.TestCase):
    def setUp(self):
        self.con = open_db()
        self.addCleanup(self.con.close)
        prepare(self.con)
        self.team = self.con.execute("SELECT TeamID FROM Player").fetchone()[0]
        self.mine = [d["id"] for d in preseason._drivers(self.con)[self.team]]

    def plan(self, days, day=FIRST - 5):
        return projects.apply_choices(self.con, [{"kind": projects.TEST, "season": 2025, "days": days, "day": day}])

    def test_the_states(self):
        for day, expected in ((FIRST - 1, "plan"), (FIRST, "running"), (LAST, "running"), (LAST + 1, "due")):
            go_to(self.con, day)
            self.assertEqual(preseason.state(self.con), expected)
        preseason.carry_out(self.con)
        self.assertEqual(preseason.state(self.con), "done")

    def test_three_full_days(self):
        go_to(self.con, LAST + 1)
        result = preseason.run(self.con)
        self.assertEqual(result, preseason.run(self.con))
        self.assertEqual(len(result["days"]), 3)
        for day in result["days"]:
            busy = {}
            for team, _, _, start, laps, *_ in day["runs"]:
                self.assertGreaterEqual(start, busy.get(team, 0))  # one car per team, so never two runs at once
                busy[team] = start + sum(laps) / 1000
                self.assertLess(busy[team], 2 * preseason.HALF + 600)
            self.assertEqual(sum(day["laps"].values()), sum(r["laps"] for r in day["table"]))
            best = [r["best"] for r in day["table"] if r["best"]]
            self.assertEqual(best, sorted(best))
        json.dumps(preseason.replay(result))
        self.assertEqual(preseason.summary(result)["season"], 2025)

    def test_a_full_day_and_a_half_day(self):
        one = self.mine[0]
        other = self.mine[-1]
        done, problems = self.plan([{"focus": "long", "drivers": [one, one]}, {"focus": "fast", "drivers": [other, one]}, {"focus": "reliability", "drivers": [other, self.mine[1]]}])
        self.assertEqual(problems, [])
        self.assertEqual(len(done), 4)  # the tyres and three days
        self.assertFalse(projects.is_on(self.con))
        go_to(self.con, LAST + 1)
        days = [[r for r in d["runs"] if r[0] == self.team] for d in preseason.run(self.con)["days"]]
        self.assertEqual({r[1] for r in days[0]}, {one})
        self.assertEqual({r[1] for r in days[1] if r[3] < preseason.HALF}, {other})
        self.assertEqual({r[1] for r in days[1] if r[3] >= preseason.HALF} - {one}, set())
        self.assertEqual({r[1] for r in days[2] if r[3] >= preseason.HALF} - {self.mine[1]}, set())

    def test_the_plan_is_checked(self):
        good = {"focus": "long", "drivers": self.mine[:2]}
        full = {"focus": "long", "drivers": [self.mine[0]] * 2}
        with self.assertRaisesRegex(ValueError, "a day and a half"):
            preseason.read_days(self.con, [full, full, {"focus": "long", "drivers": [self.mine[1]] * 2}])
        self.assertEqual(len(preseason.read_days(self.con, [full, good, {"focus": "long", "drivers": [self.mine[1]] * 2}])), 3)
        for bad in (None, [good] * 2, [good, good, {**good, "focus": "x"}], [good, good, {**good, "drivers": [999999, self.mine[0]]}], [good, good, {**good, "drivers": [self.mine[0]]}], ["a", "b", "c"]):
            with self.assertRaises(ValueError):
                projects.read_choice(self.con, {"kind": "test", "season": 2025, "days": bad}, 0)
        self.assertEqual(projects.read_choice(self.con, {"kind": "test", "season": 2025, "days": [good] * 3}, 0)["days"], [{**good, "power": "normal"}] * 3)
        self.assertEqual(self.plan([good] * 3, FIRST)[1], [])  # chosen before it started, or it couldn't have been this day in the save
        go_to(self.con, FIRST)
        self.assertEqual(self.plan([good] * 3, FIRST)[1], ["the test has started, so the plan can't change"])

    def test_rewards_go_in_once(self):
        go_to(self.con, LAST + 1)
        result = preseason.run(self.con)
        groups = preseason.carry_out(self.con, result)
        self.assertEqual(groups[0]["heading"], "2025 preseason test")
        self.assertEqual(preseason.carry_out(self.con, result), [])
        self.assertEqual(preseason.stored(self.con, 2025), result)
        for team, points in result["rewards"]["expertise"].items():
            got = dict(self.con.execute("SELECT PartStat, Expertise FROM Parts_TeamExpertise WHERE TeamID = ?", (int(team),)))
            self.assertAlmostEqual(got[4], 500 + points)
            self.assertEqual(got[15], 500)  # durability isn't learned here
        for team, part, known in self.con.execute("SELECT TeamID, PartType, PartKnowledge FROM Parts_Designs JOIN Parts_CarLoadout USING (DesignID, TeamID, PartType)"):
            self.assertAlmostEqual(known, result["rewards"]["known"][str(team)] if 3 <= part <= 8 else 0)

    def test_every_season_follows_the_real_rules(self):
        go_to(self.con, LAST + 1)
        for seed in range(25):
            self.con.execute("UPDATE Player SET UniqueSeed = ?", (seed,))
            result = preseason.run(self.con)
            for team, plan in result["plans"].items():
                halves = [w for d in plan for w in d["drivers"]]
                self.assertLessEqual(max(halves.count(w) for w in halves), preseason.MOST_HALVES)
                sets = result["ordered"][team]
                self.assertEqual((sum(sets.values()), sets[preseason.WET]), (35, 1))
                for tyre in preseason.TYRES:  # never more new sets of a compound than were ordered
                    self.assertLessEqual(sum(r[0] == int(team) and r[2] == tyre and r[6] == 0 for d in result["days"] for r in d["runs"]), sets[tyre])
            for row in preseason.summary(result)["tyres"]:
                self.assertLessEqual(max(n for d in row["new"] for n in d), 10)

    def test_the_player_picks_tyres_and_power(self):
        days = [{"focus": "long", "power": p, "drivers": self.mine[:2]} for p in ("lowest", "normal", "highest")]
        for bad in ({}, {"C1": 34}, {**dict.fromkeys(preseason.TYRES, 0), "C3": 33}, {**dict.fromkeys(preseason.TYRES, 0), "C3": 35, "C1": -1}, "C3"):
            with self.assertRaises(ValueError):
                preseason.read_sets(bad)
        with self.assertRaises(ValueError):
            preseason.read_days(self.con, [{**days[0], "power": "full"}] * 3)
        for n in range(4):
            self.assertEqual(preseason.read_sets(preseason.usual_sets(n)), preseason.usual_sets(n))
        sets = {"C1": 0, "C2": 10, "C3": 20, "C4": 4, "C5": 0}
        _, problems = projects.apply_choices(self.con, [{"kind": projects.TEST, "season": 2025, "days": days, "sets": sets, "day": FIRST - 5}])
        self.assertEqual(problems, [])
        self.assertEqual(preseason.view(self.con)["sets"], sets)
        go_to(self.con, LAST + 1)
        result = preseason.run(self.con)
        self.assertEqual(result["ordered"][str(self.team)], {**sets, preseason.WET: 1})
        self.assertEqual([d["power"] for d in result["plan"]], ["lowest", "normal", "highest"])

    def test_nobody_gets_stuck(self):
        """Whatever anyone picks, every car without a problem keeps running to the end of the day."""
        go_to(self.con, LAST + 1)
        preseason._tables(self.con)
        seen = set()
        for seed, only in enumerate([*preseason.TYRES] * 4):  # all 34 sets the same, even the ones that last 14 laps
            power = [*preseason.POWER][seed % 5]
            plan = {"days": [{"focus": [*preseason.FOCUS][seed % 3], "power": power, "drivers": self.mine[:2]}] * 3, "sets": {**dict.fromkeys(preseason.TYRES, 0), only: 34}}
            self.con.execute("INSERT OR REPLACE INTO F1Mod_PreseasonPlan VALUES (2025, ?)", (json.dumps(plan),))
            self.con.execute("UPDATE Player SET UniqueSeed = ?", (seed,))
            result = preseason.run(self.con)
            for i, day in enumerate(result["days"]):
                for team, plan in result["plans"].items():
                    if int(team) != self.team:
                        seen |= {plan[i]["power"], plan[i]["focus"]}
                    starts = [0] + [r[3] for r in day["runs"] if r[0] == int(team)] + [2 * preseason.HALF]
                    if not any(e[1] == int(team) for e in day["events"]):
                        self.assertLess(max(b - a for a, b in zip(starts, starts[1:])), 2.2 * 3600)
                for r in day["runs"]:
                    self.assertLessEqual(r[6] + len(r[4]), preseason.TYRES[r[2]][2] + 4)
        self.assertEqual(seen, {*preseason.POWER, *preseason.FOCUS})  # the rivals use everything they can

    def test_more_power_is_quicker_and_breaks_more(self):
        levels = list(preseason.POWER.values())
        self.assertEqual([v[1] for v in levels], sorted((v[1] for v in levels), reverse=True))
        self.assertEqual([v[2] for v in levels], sorted(v[2] for v in levels))
        self.assertEqual([v[3] for v in levels], sorted(v[3] for v in levels))

    def test_what_is_known_about_the_other_cars(self):
        at = lambda day: (go_to(self.con, day), preseason.phase(self.con))[1]
        self.assertEqual([at(d) for d in (FIRST - 5, FIRST, LAST + 1)], ["before", "before", "before"])
        preseason.carry_out(self.con)
        self.assertEqual(preseason.phase(self.con), "after")
        self.con.execute("INSERT INTO Races (RaceID, SeasonID, Day, State, TrackID) VALUES (8001, 2025, ?, 2, 1)", (LAST + 7,))
        self.assertEqual(preseason.phase(self.con), "season")
        hidden = lambda mode: [preseason.secret(p, mode) for p in ("before", "after", "season", "none")]
        self.assertEqual(hidden("race"), [True, True, False, False])
        self.assertEqual(hidden("season"), [True, True, True, False])
        self.assertEqual(hidden("off"), [False] * 4)

    def test_the_test_only_tells_what_could_be_seen(self):
        go_to(self.con, LAST + 1)
        result = preseason.run(self.con)
        shown = preseason.view(self.con, result, mode="race")
        for team in shown["result"]["teams"]:
            self.assertEqual({bool(d["power"]) for d in team["days"]}, {team["yours"]})
            self.assertEqual({d["why"] for d in team["days"]}, {""})
        self.assertTrue(all(d["power"] for t in preseason.view(self.con, result, mode="off")["result"]["teams"] for d in t["days"]))
        looks = shown["result"]["looks"]
        self.assertEqual(len(looks), len(shown["result"]["teams"]))
        self.assertEqual(looks[0]["place"], "Front runner")
        self.assertEqual(min(r["lap"] for r in looks if r["lap"] is not None), 0)

    def test_low_power_makes_a_car_look_slower(self):
        go_to(self.con, LAST + 1)
        preseason._tables(self.con)
        gap = {}
        for power in ("lowest", "highest"):
            self.con.execute("INSERT OR REPLACE INTO F1Mod_PreseasonPlan VALUES (2025, ?)", (json.dumps({"days": [{"focus": "long", "power": power, "drivers": self.mine[:2]}] * 3, "sets": None}),))
            found = []
            for seed in range(10):
                self.con.execute("UPDATE Player SET UniqueSeed = ?", (seed,))
                found.append(next(r["race"] for r in preseason._looks(preseason.run(self.con)) if r["team"] == self.team))
            gap[power] = sum(found) / len(found)
        self.assertGreater(gap["lowest"], gap["highest"] + 0.5)

    def test_ratings_records_and_history_never_see_the_test(self):
        results = lambda: {t: self.con.execute(f"SELECT * FROM {t}").fetchall() for (t,) in self.con.execute("SELECT name FROM sqlite_master WHERE type = 'table' AND (name LIKE 'Races%' OR name LIKE '%RaceRecord%' OR name LIKE '%Standings%')").fetchall()}
        go_to(self.con, LAST + 1)
        before = results()
        self.assertTrue(before)
        preseason.carry_out(self.con)
        self.assertEqual(results(), before)  # those pages are made from these tables alone
        import inspect
        from f1mod import archive, history, rating, results as race_results, stats
        for module in (archive, history, rating, race_results, stats):
            self.assertNotIn("preseason", inspect.getsource(module).lower())

    def live(self, **more):
        return preseason.Test({**preseason.begin(self.con, hands=True), **more})

    def send(self, test, **more):
        test.order({"do": "send", "driver": self.mine[0], "tyre": "C3", "new": True, "laps": 5, "power": "normal", "push": "normal", "focus": "long", **more})

    def test_the_car_waits_for_orders(self):
        test = self.live(fails=0)
        test.advance(3600)
        self.assertEqual([r for r in test.runs if r[0] == self.team], [])
        self.assertTrue(test.runs)  # the others don't wait
        self.send(test)
        self.assertEqual(test.look()["car"]["state"], "waiting")
        test.advance(3660)
        self.assertEqual(test.look()["car"]["state"], "track")
        with self.assertRaisesRegex(ValueError, "still out"):
            self.send(test)
        self.assertTrue(test.advance(2 * preseason.HALF, halt=True))  # stops the moment it's back
        mine = [r for r in test.runs if r[0] == self.team]
        self.assertEqual((len(mine), len(mine[0][4]), mine[0][7]), (1, 7, "long"))  # five laps, and the ones out and in
        self.assertLess(test.at, 3600 + 900)

    def test_orders_change_the_laps_to_come(self):
        def second_half(**order):
            test = self.live(fails=0)
            self.send(test, laps=20, tyre="C1")
            test.advance(1000)
            before = list(test.now[self.team]["done"])
            if order:
                test.order({"do": "set", **order})
            test.advance(2000)
            done = (test.now.get(self.team) or {"done": [r for r in test.runs if r[0] == self.team][0][4]})["done"]
            self.assertEqual(done[:len(before)], before)
            return sum(done[len(before) + 1:len(before) + 8])
        self.assertLess(second_half(push="flat", power="highest"), second_half() - 2000)
        self.assertGreater(second_half(push="easy", power="lowest"), second_half() + 5000)
        test = self.live(fails=0)
        self.send(test, laps=25, tyre="C1")
        test.advance(600)
        test.order({"do": "in"})
        test.advance(1000)
        self.assertNotIn("lap", test.look()["car"])

    def test_the_same_orders_give_the_same_test(self):
        import random
        rng, test = random.Random(1), self.live()
        while True:
            while test.at < 2 * preseason.HALF:
                test.advance(min(2 * preseason.HALF, test.at + rng.uniform(60, 1200)))
                try:
                    self.send(test, driver=rng.choice(self.mine), tyre=rng.choice([*preseason.TYRES]), new=rng.random() < 0.6, laps=rng.randint(1, 30), power=rng.choice([*preseason.POWER]), push=rng.choice([*preseason.PUSH]), focus=rng.choice([*preseason.FOCUS]))
                except ValueError:
                    pass
                json.dumps(test.look())
            test.close_day()
            if test.over:
                break
            test.next_day()
        self.assertGreater(len(test.orders), 20)
        again = preseason.Test.again(json.loads(json.dumps(test.start)), json.loads(json.dumps(test.orders)), test.number, test.at, True)
        self.assertEqual(again.result(), test.result())
        self.assertLessEqual(max(test.used.values()), preseason.STINT + 900)
        for tyre, n in test.ordered[self.team].items():
            self.assertLessEqual(sum(r[0] == self.team and r[2] == tyre and r[6] == 0 for d in test.days for r in d["runs"]), n)
        preseason.summary(test.result())

    def test_fuel_can_only_go_as_far_as_the_tyres(self):
        for tyre, most in (("C5", 12), ("C4", 18), ("C3", 30), ("C2", 38), ("C1", 44)):
            test = self.live(fails=0)
            with self.assertRaisesRegex(ValueError, f"only last {most}" if most < preseason.MOST_LAPS else "a run the car can do"):
                self.send(test, tyre=tyre, laps=most + 1)
            self.send(test, tyre=tyre, laps=most)
        test = self.live(fails=0)
        self.send(test, tyre="C5", laps=7)
        test.advance(3600)
        self.assertEqual(test.look()["sets"]["C5"]["best"], 14 - 9 - 2)
        with self.assertRaisesRegex(ValueError, "only last 3"):  # the same set again, nine laps old
            self.send(test, tyre="C5", new=False, laps=4)
        self.send(test, tyre="C5", new=False, laps=3)

    def test_every_set_says_how_much_life_it_has(self):
        self.assertEqual([preseason.life_left("C1", n) for n in (0, 1, 23, 46, 50)], [100, 98, 50, 0, 0])
        test = self.live(fails=0)
        self.assertEqual(test.look()["sets"]["C5"]["worn"], [])
        self.send(test, tyre="C5", laps=5)
        test.advance(200)
        done = len(test.now[self.team]["done"])
        self.assertEqual(test.look()["car"]["tyre_left"], preseason.life_left("C5", done))
        test.advance(3600)
        self.assertEqual(test.look()["sets"]["C5"]["worn"], [{"left": 50, "ok": True}])  # seven laps of fourteen
        self.assertEqual(test.look()["recent"][0]["tyre_left"], 50)
        self.send(test, tyre="C5", laps=10)
        test.advance(7200)
        self.assertEqual(test.look()["sets"]["C5"]["worn"], [{"left": 50, "ok": True}, {"left": 14, "ok": False}])  # the best first

    def test_an_order_from_before_the_fuel_rule_still_counts(self):
        start = preseason.begin(self.con, hands=True)
        old = {"do": "send", "driver": self.mine[0], "tyre": "C5", "new": True, "laps": 25, "power": "normal", "push": "normal", "focus": "long"}
        test = preseason.Test.again(start, [[0, 10.0, old]], 0, 300.0, False)
        self.assertEqual(test.look()["car"]["of"], 12)

    def test_a_driver_runs_out_of_time(self):
        test = self.live(fails=0)
        test.used[self.mine[0]] = preseason.STINT - 1200
        self.send(test, laps=25, tyre="C1")
        test.advance(2 * preseason.HALF, halt=True)
        self.assertLess(test.at, 1200 + 300)
        with self.assertRaisesRegex(ValueError, "a day and a half"):
            self.send(test)
        self.send(test, driver=self.mine[1])

    def test_bad_orders_are_refused(self):
        test = self.live()
        for bad in ({"driver": 1}, {"driver": True}, {"tyre": "C9"}, {"tyre": ["C3"]}, {"laps": 1000}, {"power": None}, {"push": {}}, {"focus": "x"}, {"new": 1}, {"new": False}):
            with self.assertRaises(ValueError):
                self.send(test, **bad)
        for bad in ({"do": "in"}, {"do": "set", "push": "flat"}, {"do": "x"}, {}, {"do": "hands"}):
            with self.assertRaises(ValueError):
                test.order(bad)
        self.assertEqual(test.orders, [])

    def test_the_team_can_take_over(self):
        test = self.live(fails=0)
        self.send(test)
        result = test.finish().result()
        self.assertGreater(result["laps"][str(self.team)], 150)
        self.assertEqual(result["days"][0]["runs"], sorted(result["days"][0]["runs"], key=lambda r: r[3]))
        self.assertEqual(len(preseason.replay(result)["days"][0]["runs"][0]), 7)  # nobody's settings are sent to the screen

    def test_the_clock(self):
        self.assertEqual([preseason.clock(s) for s in (0, preseason.HALF - 60, preseason.HALF, 2 * preseason.HALF)], ["10:00", "13:59", "15:00", "19:00"])

    def test_a_bad_day_changes_what_a_rival_does_next(self):
        import random
        drivers, team = [{"id": 1}, {"id": 2}], {"lasts": 0.8, "pace": 0}
        day = lambda lost, laps: [{"focus": "long", "drivers": [1, 2], "laps": laps, "lost": lost}]
        choices = lambda before: [preseason._rival_day(1, drivers, team, before, False, random.Random(i)) for i in range(400)]
        reliable = lambda found: sum(c["focus"] == "reliability" for c in found)
        self.assertGreater(reliable(choices(day(200, {1: 60, 2: 60}))), 1.5 * reliable(choices(day(0, {1: 60, 2: 60}))))
        behind = [w for c in choices(day(0, {1: 80, 2: 10})) for w in c["drivers"]]
        self.assertGreater(behind.count(2), behind.count(1))

    def test_what_a_day_is_for_matters(self):
        teams = {t: {"maker": 1} for t in (1, 2, 3)}
        days = [{"runs": [[t, 1, "C3", 0, [90000] * 100, True, 0] for t in teams]} for _ in range(3)]
        got = preseason._rewards(days, {t: [{"focus": f}] * 3 for t, f in zip(teams, ("long", "fast", "reliability"))}, teams)
        self.assertGreater(got["known"][1], got["known"][3])
        self.assertGreater(got["known"][3], got["known"][2])
        self.assertEqual([got["expertise"][t] > 0 for t in teams], [False, True, False])
        self.assertGreater(got["lasts"][1], 0)

    def test_an_engine_below_the_scale_is_left_alone(self):
        maker, _, masters = preseason.development.makers(self.con)[0]
        self.con.execute("UPDATE Parts_Designs_StatValues SET Value = -100 WHERE DesignID = ? AND PartStat = 15", (masters[1],))
        preseason._lasts_longer(self.con, {maker: 20})
        self.assertEqual(self.con.execute("SELECT Value FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = 15", (masters[1],)).fetchone()[0], -100)

    def test_a_season_well_under_way_is_left_alone(self):
        go_to(self.con, LAST + 60)
        self.con.executemany("INSERT INTO Races (RaceID, SeasonID, Day, State, TrackID) VALUES (?, 2025, ?, 2, 1)", [(8000 + i, LAST + 7 * i) for i in range(1, 4)])
        self.assertEqual(preseason.state(self.con), "none")
        self.assertEqual(preseason.carry_out(self.con), [])


class PreseasonPanelTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.saves, self.backups = root / "SaveGames", root / "work" / "backups"
        self.saves.mkdir()
        self.path = self.saves / "save12.sav"
        self.path.write_bytes(make_career_save())
        self.edit(prepare)
        self.choices = Choices(root / "work" / "engine-choices.json")
        self.client = create_app(self.saves, backup_dir=self.backups, check_game=False, choices=self.choices).test_client()

    def edit(self, change, *args):
        save = Save.load(self.path)
        with save.edit() as con:
            change(con, *args)
            self.career = queries.career_id(con)
        self.path.unlink()
        save.write(self.path)
        self.age = getattr(self, "age", 900) - 100
        os.utime(self.path, (time.time() - self.age,) * 2)

    def close_the_game(self):
        return run_once(self.choices, self.saves, self.backups, list_saves(self.saves, {})[0], apply_changes, check_game=False)

    def test_from_plan_to_reward(self):
        shown = self.client.get("/ingame/engines.json").get_json()["test"]
        self.assertEqual((shown["state"], shown["chosen"]), ("plan", False))
        who = shown["drivers"][0]["id"]
        other = shown["drivers"][1]["id"]
        days = [{"focus": "fast", "drivers": [who, other]}] * 3
        shown = self.client.post("/ingame/choose", data=json.dumps({"kind": "test", "season": 2025, "days": days})).get_json()
        self.assertEqual((shown["test"]["days"], shown["programme"]["problems"]), ([{**d, "power": "normal"} for d in days], []))
        self.assertEqual(self.client.get("/ingame/preseason.json").status_code, 404)

        self.assertEqual(self.client.get("/ingame/live.json").status_code, 404)

        self.edit(go_to, LAST + 1)  # played on and saved, with the game still open
        self.assertEqual(self.close_the_game(), ["save12"])  # only the plan: the test is still the player's to run
        shown = self.client.get("/ingame/engines.json").get_json()["test"]
        self.assertEqual((shown["state"], shown["open"], shown["result"]), ("due", True, None))
        self.assertEqual(self.do(do="team", days=shown["days"]), {"gone": True})
        shown = self.client.get("/ingame/engines.json").get_json()["test"]
        self.assertEqual({d["focus"] for d in shown["result"]["plan"]}, {"Fast laps"})
        self.edit(lambda con: con.execute("UPDATE Parts_Designs_StatValues SET Value = Value * 0.8"))  # cars change afterwards: what was seen doesn't
        self.assertEqual(self.client.get("/ingame/engines.json").get_json()["test"]["result"], shown["result"])
        laps = self.client.get("/ingame/preseason.json").get_json()
        self.assertEqual(len(laps["days"]), 3)

        self.assertEqual(self.close_the_game(), ["save12"])
        self.assertEqual(self.choices.waiting(self.career), [])
        after = self.client.get("/ingame/engines.json").get_json()["test"]
        self.assertEqual((after["state"], after["again"], after["result"]), ("done", False, shown["result"]))
        self.assertEqual(self.client.get("/ingame/preseason.json").get_json(), laps)
        self.assertEqual(self.close_the_game(), [])
        self.assertIn("in the save", self.do(do="again")["problem"])

    def do(self, **what):
        return self.client.post("/ingame/live", data=json.dumps(what)).get_json()

    def test_running_it_live(self):
        self.close_the_game()  # what any new career gets the first time
        with Save.load(self.path).read() as con:
            self.assertEqual(preseason.state(con), "plan")
        now = [0.0]
        self.choices.tests.now = lambda: now[0]
        def wait(seconds):
            for _ in range(seconds):
                now[0] += 1
                shown = self.client.get("/ingame/live.json").get_json()
            return shown
        first = self.client.get("/ingame/engines.json").get_json()["test"]
        self.assertIn("three days", self.do(do="start", days=[])["problem"])
        self.assertEqual(self.do(do="start", days=first["days"])["clock"], "10:00")
        self.assertIn("already", self.do(do="start", days=first["days"])["problem"])
        self.assertTrue(self.client.get("/ingame/engines.json").get_json()["test"]["live"])
        self.assertIn('id="live-test"', self.client.get("/s/save12/preseason").get_data(as_text=True))
        self.assertEqual(wait(5)["clock"], "10:00")  # it waits for the player
        self.assertIn("isn't out", self.do(do="in")["problem"])
        order = {"driver": first["drivers"][0]["id"], "tyre": "C3", "new": True, "laps": 10, "power": "normal", "push": "normal", "focus": "long"}
        self.assertTrue(self.do(do="send", **order)["playing"])
        self.assertEqual(wait(5)["clock"], "10:05")
        self.assertEqual(self.do(do="speed", speed=240)["speed"], 240)
        self.assertIn("speed", self.do(do="speed", speed=9)["problem"])
        now[0] += 600  # nobody was looking, so it waited
        self.assertEqual(self.client.get("/ingame/live.json").get_json()["clock"], "10:17")
        back = wait(30)
        self.assertEqual((back["playing"], back["car"]["state"] in ("garage", "repair")), (False, True))

        self.choices.tests._tests.clear()  # the panel is restarted
        again = self.client.get("/ingame/live.json").get_json()
        self.assertEqual({k: v for k, v in again.items() if k != "playing"}, {k: v for k, v in back.items() if k != "playing"})

        self.assertEqual(self.close_the_game(), [])  # nothing goes in halfway
        self.assertTrue(self.do(do="day")["closed"])
        self.assertEqual(self.do(do="next")["day"], 2)
        self.assertEqual(self.do(do="all"), {"gone": True})
        shown = self.client.get("/ingame/engines.json").get_json()["test"]
        self.assertEqual((shown["live"], shown["open"], shown["again"], shown["state"]), (False, False, True, "plan"))
        self.assertEqual(self.client.get("/ingame/secret.json").get_json()["phase"], "after")
        self.assertEqual(self.close_the_game(), [])  # it waits for the real dates
        self.edit(go_to, LAST + 1)
        self.assertEqual(self.close_the_game(), ["save12"])
        self.assertEqual(self.client.get("/ingame/engines.json").get_json()["test"]["result"], shown["result"])

    def test_after_race_1_the_team_has_done_it(self):
        self.do(do="start", days=self.client.get("/ingame/engines.json").get_json()["test"]["days"])
        def race(con):
            go_to(con, LAST + 9)
            con.execute("INSERT INTO Races (RaceID, SeasonID, Day, State, TrackID) VALUES (8001, 2025, ?, 2, 1)", (LAST + 7,))
        self.edit(race)
        self.assertEqual(self.close_the_game(), ["save12"])
        self.assertEqual(self.client.get("/ingame/engines.json").get_json()["test"]["state"], "done")
        self.assertIn("can't be run", self.do(do="start", days=[])["problem"])

    def test_only_this_pc_can_give_orders(self):
        self.assertEqual(self.client.post("/ingame/live", data="{}", headers={"Origin": "https://example.com"}).status_code, 403)

    def test_the_other_cars_stay_secret(self):
        ask = lambda: self.client.get("/ingame/secret.json").get_json()
        self.assertEqual((ask()["hide"], ask()["phase"]), (True, "before"))
        cars = lambda: self.client.get("/s/save12/teams/cars").get_data(as_text=True)
        self.assertIn('class="spoiled"', cars())
        self.assertNotIn('class="spoiled"', self.client.get("/s/save12/results").get_data(as_text=True))
        reply = self.client.post("/ingame/choose", data=json.dumps({"kind": "secret", "mode": "off"})).get_json()
        self.assertEqual((reply["test"]["secret"]["mode"], reply["programme"]["waiting"]), ("off", []))
        self.assertFalse(ask()["hide"])
        self.assertNotIn('class="spoiled"', cars())
        page = self.client.get("/s/save12/preseason").get_data(as_text=True)
        token = page.split('name="token" value="')[1].split('"')[0]
        self.assertEqual(self.client.post("/s/save12/preseason/secret", data={"token": token, "mode": "x"}).status_code, 400)
        self.client.post("/s/save12/preseason/secret", data={"token": token, "mode": "season"})
        self.assertTrue(ask()["hide"])

    def test_running_it_again(self):
        days = self.client.get("/ingame/engines.json").get_json()["test"]["days"]
        self.do(do="team", days=days)
        self.assertIsNotNone(note_test(self.choices, self.path, self.career))
        self.assertEqual(self.do(do="again"), {"gone": True})
        self.assertIsNone(note_test(self.choices, self.path, self.career))
        self.assertTrue(self.client.get("/ingame/engines.json").get_json()["test"]["open"])

    def test_the_page(self):
        page = self.client.get("/s/save12/preseason").get_data(as_text=True)
        self.assertIn("Your plan", page)
        token, who = page.split('name="token" value="')[1].split('"')[0], page.split('<option value="')[1].split('"')[0]
        form = {"token": token, "tyres": "mine", "sets_C1": "0", "sets_C2": "0", "sets_C3": "30", "sets_C4": "4", "sets_C5": "0", **{f"power_{i}": "high" for i in range(3)}, **{f"focus_{i}": "long" for i in range(3)}, **{f"driver_{i}_{h}": str(int(who) + h) for i in range(3) for h in (0, 1)}}
        self.assertEqual(self.client.post("/s/save12/preseason", data={**form, "token": "x"}).status_code, 403)
        self.assertIn("every half day needs", self.client.post("/s/save12/preseason", data={**form, "driver_0_0": "zz"}, follow_redirects=True).get_data(as_text=True).lower())
        self.assertIn("34 sets of dry tyres", self.client.post("/s/save12/preseason", data={**form, "sets_C5": "1"}, follow_redirects=True).get_data(as_text=True))
        self.client.post("/s/save12/preseason", data=form)
        with Save.load(self.path).read() as con:
            self.assertEqual(json.loads(con.execute("SELECT Days FROM F1Mod_PreseasonPlan").fetchone()[0]), {"days": [{"focus": "long", "power": "high", "drivers": [int(who), int(who) + 1]}] * 3, "sets": {"C1": 0, "C2": 0, "C3": 30, "C4": 4, "C5": 0}})
        self.edit(go_to, LAST + 1)
        self.assertIn("Start day 1", self.client.get("/s/save12/preseason").get_data(as_text=True))
        self.do(do="team", days=self.client.get("/ingame/engines.json").get_json()["test"]["days"])
        page = self.client.get("/s/save12/preseason").get_data(as_text=True)
        self.assertIn("Watch the 2025 test again", page)
        self.assertIn("It goes in when you close the game", page)


if __name__ == "__main__":
    unittest.main()
