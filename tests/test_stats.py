import tempfile
import unittest
from pathlib import Path

from f1mod import archive, stats
from test_panel import open_db

PEREZ, DE_VRIES, DRIVER = 17, 30, 552


class StatsTests(unittest.TestCase):
    """Three races of 2025. Perez drives for Ferrari, then Williams. The others miss the last race."""

    def setUp(self):
        self.con = open_db()
        self.addCleanup(self.con.close)

    def test_two_drivers(self):
        data = stats.compare(self.con, PEREZ, DRIVER, 2025)
        a, b = data["a"], data["b"]
        self.assertEqual((a["races"], b["races"], data["together"]), (3, 2, 2))
        self.assertEqual((a["wins"], a["podiums"], a["dnfs"], a["points"]), (2, 3, 1, 50))
        self.assertEqual(a["finish"], 1)  # he retired from the race he was second in
        self.assertEqual(data["head"]["race"], [1, 1])
        self.assertEqual((b["best_race"]["place"], b["best_race"]["race"]), (1, "Austria 2025"))

    def test_pace_only_counts_races_both_finished(self):
        data = stats.compare(self.con, PEREZ, DRIVER, 2025)
        self.assertEqual(data["pace_races"], 1)
        self.assertAlmostEqual(data["pace"], (4714.513 - 4719.941) / 58)

    def test_qualifying_gap_is_from_the_last_part_both_set_a_time_in(self):
        data = stats.compare(self.con, PEREZ, DRIVER, 2025)
        self.assertAlmostEqual(data["lap"], 80.5 - 80.9)  # no time from Perez in Q2
        self.assertEqual((data["lap_races"], data["untimed"]), (1, 2))
        self.assertEqual(data["b"]["q2"], 1)

    def test_a_lapped_car_gets_a_gap(self):
        race = stats.career(self.con)["weekends"][0]["race"]
        self.assertAlmostEqual(stats._gap(race[1], race[0]), 5.428, places=3)
        self.assertAlmostEqual(stats._gap(race[2], race[0]), 4720 / 57 * 58 - 4714.513, places=3)

    def test_points_graph_ends_on_the_championship_points(self):
        data = stats.compare(self.con, PEREZ, DRIVER, 2025)
        points = next(g for g in data["graphs"] if g["key"] == "points")["chart"]["series"]
        self.assertEqual([s["points"][-1][1] for s in points], [50, 51])

    def test_odd_choices(self):
        self.assertNotEqual(*(stats.compare(self.con, PEREZ, PEREZ)[k]["id"] for k in "ab"))
        self.assertIsNotNone(stats.compare(self.con, 999, None, 1999)["b"])
        self.con.execute("UPDATE Races SET State = 0")
        self.assertIsNone(stats.compare(self.con)["a"])
        self.assertEqual(stats.analysis(self.con)["drivers"], [])

    def test_a_teams_two_cars_are_one_race(self):
        self.con.execute("UPDATE Races_Results SET TeamID = 5 WHERE RaceID = 1")
        self.con.execute("DELETE FROM Races_Results WHERE RaceID = 1 AND DriverID = 30")
        data = stats.analysis(self.con, 2025)
        team = next(t for t in data["teams"] if t["id"] == 5)
        self.assertEqual((team["races"], team["wins"], team["podiums"]), (2, 2, 3))
        self.assertEqual([(p["team_id"], p["races"], p["race"], p["qualifying"]) for p in data["pairs"]], [(5, 1, [1, 0], [0, 1])])

    def test_f1dbeditors_pick_comes_first(self):
        ours = stats.career(self.con)["weekends"][0]
        self.assertFalse(ours["picked"])
        self.con.execute("CREATE TABLE Custom_DriverOfTheDay_Ranking (RaceID INTEGER, Rank INTEGER, DriverID INTEGER)")
        self.con.execute("INSERT INTO Custom_DriverOfTheDay_Ranking VALUES (1, 1, ?)", (DE_VRIES,))
        now = stats.career(self.con)["weekends"][0]
        self.assertEqual((now["best"], now["picked"]), (DE_VRIES, True))

    def test_records_of_one_season(self):
        data = stats.records(self.con, "wins", 2025)
        top = data["rows"][0]
        self.assertEqual((top["name"], top["wins"], top["place"]), ("Sergio Perez", 2, 1))
        self.assertAlmostEqual(top["rates"]["wins"], 2 / 3)
        self.assertEqual(stats.records(self.con, "titles", 2025)["by"], "wins")  # championships are all time only

    def test_milestones(self):
        tracks = {1: "Australia", 14: "Italy"}
        before = {"TotalPodiums": 3, "FirstRace": 2011, "FirstRaceTrackID": 1, "FirstWin": None, "FirstPodium": None, "LastWin": None}
        since = {"FirstRace": 2024, "FirstRaceTrackID": 14, "FirstWin": 2025, "FirstWinTrackID": 14, "FirstPodium": 2024, "LastWin": 2025}
        found = {m["label"]: m["text"] for m in stats._milestones({"BeforeGameStart": before, "SinceGameStart": since}, tracks)}
        # Three podiums before the career, so 2024 wasn't the first one
        self.assertEqual(found, {"First race": "Australia 2011", "First win": "Italy 2025", "Last win": "2025"})

    def test_nothing_changes_once_the_game_deletes_a_season(self):
        with tempfile.TemporaryDirectory() as tmp:
            kept = archive.Archive(Path(tmp) / "results.sqlite")
            kept.capture("save12", self.con)
            shelf = kept.shelf("save12")
            look = lambda: (stats.compare(self.con, PEREZ, DRIVER, 2025, kept=shelf), stats.analysis(self.con, 2025, kept=shelf), stats.records(self.con, "wins", 2025, kept=shelf)["rows"])
            before = look()
            self.con.execute("UPDATE Player_State SET CurrentSeason = 2026, Day = 46023")
            for table in ("Races_PracticeResults", "Races_QualifyingResults"):
                self.con.execute(f"DELETE FROM {table}")
            kept.capture("save12", self.con)
            self.assertEqual(look(), before)
            for table, column in (("Races", "SeasonID"), ("Races_Results", "Season"), ("Races_SprintResults", "SeasonID"), ("Races_DriverStandings", "SeasonID"), ("Races_TeamStandings", "SeasonID")):
                self.con.execute(f"DELETE FROM {table} WHERE {column} <= 2025")
            self.assertEqual(look(), before)

    def test_ratings_page_and_weights(self):
        from test_panel import make_career_save
        from f1mod.panel import create_app
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "save12.sav").write_bytes(make_career_save())
            client = create_app(tmp, archive=archive.Archive(Path(tmp) / "kept" / "results.sqlite")).test_client()
            page = client.get("/s/save12/ratings").get_data(as_text=True)
            self.assertIn("Sergio <b>Perez</b>" if "Sergio <b>Perez</b>" in page else "Sergio Perez", page)
            chosen = {"race": 100, "qualifying": 0, "consistency": 0, "wet": 0, "overtaking": 0, "defending": 0, "mate_share": 250}
            self.assertEqual(client.post("/s/save12/ratings", data={**chosen, "season": "all"}).status_code, 302)
            page = client.get("/s/save12/ratings").get_data(as_text=True)
            self.assertIn('name="race" min="0" max="100" value="100"', page)
            self.assertIn('name="mate_share" min="0" max="100" value="100"', page)  # kept within limits
            client.post("/s/save12/ratings", data=dict.fromkeys(chosen, 0))  # nothing would count: ignored
            self.assertIn('name="race" min="0" max="100" value="100"', client.get("/s/save12/ratings").get_data(as_text=True))
            client.post("/s/save12/ratings", data={"reset": "1"})
            self.assertIn('name="race" min="0" max="100" value="40"', client.get("/s/save12/ratings").get_data(as_text=True))

    def test_compare_has_ratings(self):
        data = stats.compare(self.con, PEREZ, DRIVER, 2025)
        self.assertIsNotNone(data["a"]["marks"]["rating"])
        self.assertIsNotNone(next(g for g in data["graphs"] if g["key"] == "rating")["chart"])


if __name__ == "__main__":
    unittest.main()
