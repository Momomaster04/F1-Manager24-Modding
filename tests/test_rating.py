import sqlite3
import unittest
from unittest import mock

from f1mod import rating, retirements

STARS = {1: 0.5, 2: 0.3, 3: 0.0, 4: -0.1, 5: -0.3, 6: -0.4}  # how good each driver is, in % of a lap


def weekend(number, seats, cars, season=2025, wet=False, out=None):
    """A race where everyone finishes exactly where their car and skill put them. `seats` is {driver: team}, `out` {driver: cause}."""
    out = out or {}
    speed = sorted(seats, key=lambda d: -(STARS[d] + cars[seats[d]]))
    order = [d for d in speed if d not in out] + [d for d in speed if d in out]
    race = [{"driver_id": d, "driver": f"Driver {d}", "team_id": seats[d], "team": f"Team {seats[d]}", "colour": "#888888", "position": i,
             "grid": speed.index(d) + 1, "gained": 0, "retired": d in out, "cause": out.get(d), "laps": 50, "points": 0 if d in out else max(0, 7 - i),
             "seconds": 5000 * (1 - (STARS[d] + cars[seats[d]]) / 100)} for i, d in enumerate(order, 1)]
    return {"id": season * 100 + number, "season": season, "name": "Italy", "code": "ITA", "wet": wet, "race": race,
            "qualifying": [{"driver_id": d, "position": i} for i, d in enumerate(speed, 1)]}


class RatingTests(unittest.TestCase):
    CARS = {1: 0.0, 2: 1.0, 3: -0.8}

    def places(self, weekends, **choices):
        return {d["id"]: d["place"] for d in rating.ratings(weekends, **choices)["drivers"]}

    def test_a_star_in_a_slow_car_beats_worse_drivers_in_fast_ones(self):
        # Driver 1 is the best but is stuck in the slowest car. Drivers 2 and 5 swap teams halfway, which links the cars
        first = [weekend(i, {1: 3, 5: 3, 2: 2, 4: 2, 3: 1, 6: 1}, self.CARS) for i in range(8)]
        later = [weekend(i, {1: 3, 2: 3, 5: 2, 4: 2, 3: 1, 6: 1}, self.CARS, 2026) for i in range(8)]
        points = {r["driver_id"]: r["position"] for r in later[-1]["race"]}
        self.assertGreater(points[1], points[5])  # loses to 5 on track every time
        places = self.places(first + later, season=2026)
        self.assertLess(places[1], places[5])

    def test_a_fast_car_is_no_help(self):
        # Teams 1 to 3 have the same two drivers over again, a good and a weaker one, so only the cars differ. Nobody ever moves
        stars, cars = {1: 0.2, 2: -0.2, 3: 0.2, 4: -0.2, 5: 0.2, 6: -0.2}, {1: 1.0, 2: 0.0, 3: -1.0}
        with mock.patch.dict(STARS, stars):
            found = {d["id"]: d for d in rating.ratings([weekend(i, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}, cars) for i in range(20)])["drivers"]}
        self.assertLess(found[1]["par"], found[3]["par"])
        self.assertLess(found[3]["par"], found[5]["par"])
        for good, weak in ((1, 2), (3, 4), (5, 6)):
            self.assertGreater(found[good]["beat"], found[weak]["beat"])
        self.assertGreater(found[5]["car"], found[2]["car"])  # last car, but gets more from it than 2 does from the fastest
        # Some of the car always sticks to the driver when nobody moves, but it must count for less than the driver does
        self.assertLess(found[1]["car"] - found[5]["car"], found[1]["car"] - found[2]["car"])

    def test_the_baseline_is_a_place(self):
        for of in (6, 20, 22):
            for place in range(1, of + 1):
                self.assertAlmostEqual(rating._place(rating._spread(place, of), of), place)
        self.assertEqual((rating._place(9, 20), rating._place(-9, 20)), (1, 20))
        found = rating.ratings([weekend(i, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}, self.CARS, out={1: "car"} if i == 3 else None) for i in range(6)])
        retired = found["races"][1][3]
        self.assertIsNone(retired["beat"])
        self.assertIsNotNone(retired["par"])

    def test_qualifying_is_judged_on_lap_times(self):
        # 1 always takes pole from teammate 2, first by a hair and then by a mile
        def mark(gap):
            races = [weekend(i, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}, self.CARS) for i in range(6)]
            for w in races:
                for q in w["qualifying"]:
                    q["times"] = [f"1:30.{gap if q['driver_id'] == 2 else 100 * (q['driver_id'] - 1):03d}", "", ""]
            found = rating.ratings(races)
            self.assertEqual((found["lap_races"], found["races_run"]), (6, 6))
            return {d["id"]: d["parts"]["qualifying"] for d in found["drivers"]}
        close, far = mark(5), mark(900)
        self.assertGreater(far[1] - far[2], close[1] - close[2])
        self.assertEqual(rating.ratings([weekend(0, {1: 1, 2: 1, 3: 2}, self.CARS)])["lap_races"], 0)  # places when no times were kept

    def test_a_faster_track_in_q3_is_not_skill(self):
        # Everyone finds a second in Q2, but only 1 and 2 get there. 3 was as quick as 2 in Q1
        laps = rating._laps([{"driver_id": 1, "times": ["1:30.000", "1:29.000", ""]}, {"driver_id": 2, "times": ["1:30.200", "1:29.200", ""]},
                             {"driver_id": 3, "times": ["1:30.200", "", ""]}, {"driver_id": 4, "times": ["1:30.400", "No time", ""]}])
        self.assertAlmostEqual(laps[2], laps[3], places=2)
        self.assertGreater(laps[1], laps[2])
        self.assertGreater(laps[3], laps[4])
        self.assertEqual(rating._laps([{"driver_id": 1, "times": ["", "", ""]}, {"driver_id": 2}]), {})

    def test_time_gap_to_the_teammate(self):
        found = rating.ratings([weekend(i, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}, self.CARS, out={3: "car"}) for i in range(4)])
        d = {d["id"]: d for d in found["drivers"]}
        self.assertAlmostEqual(d[1]["faster"], 0.2)  # 0.2% of a 100 second lap
        self.assertAlmostEqual(d[2]["faster"], -0.2)
        self.assertIsNone(d[4]["faster"])

    def test_the_same_gap_is_worth_more_against_a_stronger_teammate(self):
        # 3 beats 4 by exactly as much as 5 beats 6. Earlier seasons mixed the drivers up, which shows that 4 is better than 6
        same = {1: 0, 2: 0, 3: 0}
        seasons = ({1: 1, 5: 1, 2: 2, 3: 2, 4: 3, 6: 3}, {1: 1, 6: 1, 2: 2, 4: 2, 3: 3, 5: 3}, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3})
        races = [weekend(i, seats, same, 2024 + n) for n, seats in enumerate(seasons) for i in range(10)]
        found = {d["id"]: d for d in rating.ratings(races, 2026)["drivers"]}
        self.assertGreater(found[3]["mate_level"], found[5]["mate_level"])
        self.assertGreater(found[3]["mate"], found[5]["mate"])

    def test_only_mistakes_cost_marks(self):
        seats, cars = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}, {1: 0, 2: 0, 3: 0}
        def mark(cause):
            races = [weekend(i, seats, cars, out={3: cause} if i == 7 and cause else None) for i in range(8)]
            found = rating.ratings(races)
            return next(d for d in found["drivers"] if d["id"] == 3), found["races"][3][-1]
        failure, mistake, unknown = mark("car"), mark("mistake"), mark("unknown")
        self.assertEqual(failure[1]["race_grade"], failure[1]["qualifying_grade"])  # judged on qualifying alone
        self.assertLess(mistake[1]["race_grade"], unknown[1]["race_grade"])
        self.assertLess(unknown[1]["race_grade"], failure[1]["race_grade"])
        self.assertLess(mistake[0]["rating"], failure[0]["rating"])
        self.assertGreater(failure[0]["unlucky"], 0)
        self.assertEqual((failure[0]["thrown"], mistake[0]["unlucky"]), (0, 0))
        self.assertIsNone(failure[1]["finish"])

    def test_later_seasons_never_change_an_old_one(self):
        old = [weekend(i, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}, self.CARS) for i in range(6)]
        new = [weekend(i, {1: 2, 2: 3, 3: 1, 4: 1, 5: 2, 6: 3}, self.CARS, 2026) for i in range(6)]
        self.assertEqual(rating.ratings(old, 2025)["drivers"], rating.ratings(old + new, 2025)["drivers"])

    def test_wet_only_counts_when_it_rained(self):
        seats = {1: 1, 2: 1, 3: 2, 4: 2, 5: 3, 6: 3}
        dry = rating.ratings([weekend(i, seats, self.CARS) for i in range(6)])
        self.assertTrue(all(d["parts"]["wet"] is None for d in dry["drivers"]))
        wet = rating.ratings([weekend(i, seats, self.CARS, wet=i < 2) for i in range(6)])
        self.assertEqual(wet["wet_races"], 2)
        self.assertTrue(all(d["parts"]["wet"] is not None for d in wet["drivers"]))

    def test_odd_input(self):
        one = [weekend(0, {1: 1, 2: 1, 3: 2, 4: 2, 5: 3}, self.CARS)]  # one race, and driver 5 has no teammate
        found = rating.ratings(one, weights=dict.fromkeys(rating.PARTS, 0))
        self.assertEqual(len(found["drivers"]), 5)
        self.assertEqual(found["weights"], rating.WEIGHTS)  # all zeros would mean nothing
        self.assertTrue(all(0 < d["rating"] < 10 for d in found["drivers"]))


class RetirementTests(unittest.TestCase):
    """Team 5 has driver 1 in car 1 and driver 2 in car 2. Three races, on tracks 11, 12 and 13."""

    def setUp(self):
        self.con = sqlite3.connect(":memory:")
        self.con.executescript("""
            CREATE TABLE Player_State (CurrentSeason INTEGER); INSERT INTO Player_State VALUES (2025);
            CREATE TABLE Races (RaceID INTEGER, SeasonID INTEGER, Day INTEGER, TrackID INTEGER, State INTEGER);
            INSERT INTO Races VALUES (1, 2025, 10, 11, 2), (2, 2025, 20, 12, 2), (3, 2025, 30, 13, 2);
            CREATE TABLE Races_Results (RaceID INTEGER, Season INTEGER, DriverID INTEGER, TeamID INTEGER, Laps INTEGER, DNF INTEGER);
            CREATE TABLE Staff_Contracts (StaffID INTEGER, TeamID INTEGER, PosInTeam INTEGER, ContractType INTEGER);
            INSERT INTO Staff_Contracts VALUES (1, 5, 1, 0), (2, 5, 2, 0);
            CREATE TABLE Parts_Designs (DesignID INTEGER, TeamID INTEGER, PartType INTEGER); INSERT INTO Parts_Designs VALUES (7, 5, 2);
            CREATE TABLE Parts_Items (ItemID INTEGER, DesignID INTEGER, Condition REAL, ManufactureNumber INTEGER, AssociatedCar INTEGER);
            CREATE TABLE Parts_PowertrainRaceHistoryData (TrackID INTEGER, TeamID INTEGER, AssociatedCar INTEGER, EnginePartsUsed INTEGER,
                ERSPartsUsed INTEGER, GearboxPartsUsed INTEGER);
            INSERT INTO Parts_PowertrainRaceHistoryData VALUES (11, 5, 1, 1, 1, 1), (12, 5, 1, 1, 1, 2), (13, 5, 1, 1, 1, 2),
                (11, 5, 2, 1, 1, 1), (12, 5, 2, 1, 1, 1), (13, 5, 2, 1, 1, 1);
            INSERT INTO Parts_Items VALUES (1, 7, 0.0, 1, 1), (2, 7, 0.6, 2, 1), (3, 7, 0.2, 3, 2), (4, 7, 1.0, 4, 2);
        """)
        self.addCleanup(self.con.close)

    def retire(self, *rows):
        self.con.executemany("INSERT INTO Races_Results VALUES (?, 2025, ?, ?, ?, 1)", rows)
        return retirements.causes(self.con, 2025)

    def test_dead_gearbox_swapped_for_the_next_race(self):
        self.assertEqual(self.retire((1, 1, 5, 30), (2, 1, 5, 12), (1, 2, 5, 40)), {(1, 1): "car", (2, 1): "mistake", (1, 2): "mistake"})

    def test_dead_part_after_the_latest_race(self):
        self.con.execute("UPDATE Parts_Items SET Condition = 0 WHERE ItemID = 3")
        self.assertEqual(self.retire((3, 2, 5, 40), (2, 2, 5, 9)), {(3, 2): "car", (2, 2): "mistake"})

    def test_same_lap_is_a_crash_with_another_car(self):
        self.assertEqual(self.retire((1, 1, 5, 2), (1, 2, 5, 2)), {(1, 1): "contact", (1, 2): "contact"})

    def test_what_cannot_be_checked_is_unknown(self):
        self.assertEqual(self.retire((1, 9, 5, 3), (1, 1, 6, 30)), {(1, 9): "unknown", (1, 1): "unknown"})  # no seat, and another team since
        self.con.execute("UPDATE Player_State SET CurrentSeason = 2026")
        self.assertEqual(set(retirements.causes(self.con, 2025).values()), {"unknown"})

    def test_a_kept_cause_is_never_lost(self):
        now = [{"driver_id": 1, "retired": True, "cause": "unknown"}, {"driver_id": 2, "retired": True, "cause": "mistake"}, {"driver_id": 3, "retired": False, "cause": None}]
        retirements.keep_causes(now, [{"driver_id": 1, "cause": "car"}, {"driver_id": 2, "cause": "car"}, {"driver_id": 3}])
        self.assertEqual([r["cause"] for r in now], ["car", "mistake", None])


if __name__ == "__main__":
    unittest.main()
