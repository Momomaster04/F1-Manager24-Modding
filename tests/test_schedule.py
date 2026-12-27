import unittest

from f1mod import projects, schedule
from test_panel import open_db

MONZA, SPA, BAKU, MIAMI = 14, 13, 4, 22


class ScheduleTests(unittest.TestCase):
    """2025: Miami is over. Spa, Monza (a sprint) and Baku are still to come."""

    def setUp(self):
        con = self.con = open_db()
        self.addCleanup(con.close)
        con.executescript("""
            DROP TABLE Races; DELETE FROM Races_Tracks; CREATE TABLE IF NOT EXISTS Save_Weekend (ID INTEGER);
            CREATE TABLE Races (RaceID INTEGER PRIMARY KEY, SeasonID INTEGER, Day INTEGER, TrackID INTEGER, State INTEGER, RainRace REAL, TemperatureRace REAL, WeekendType INTEGER);
            INSERT INTO Races_Tracks VALUES (14, 'Monza'), (13, 'SpaFrancorchamps'), (4, 'Baku'), (22, 'Miami');
            INSERT INTO Races VALUES (1, 2025, 45800, 22, 2, 0, 30, 0), (2, 2025, 45900, 13, 0, 1, 15, 0), (3, 2025, 45907, 14, 0, 0, 28, 1), (4, 2025, 45921, 4, 0, 0, 25, 0);
            ALTER TABLE Races ADD COLUMN WeatherStateRace INTEGER DEFAULT 1; ALTER TABLE Races ADD COLUMN RainPractice REAL DEFAULT 0; ALTER TABLE Races ADD COLUMN TemperaturePractice REAL DEFAULT 21.4;
            ALTER TABLE Races ADD COLUMN WeatherStatePractice INTEGER DEFAULT 2; ALTER TABLE Races ADD COLUMN RainQualifying REAL DEFAULT 0; ALTER TABLE Races ADD COLUMN TemperatureQualifying REAL DEFAULT 20;
            ALTER TABLE Races ADD COLUMN WeatherStateQualifying INTEGER DEFAULT 4; UPDATE Races SET WeatherStateRace = 8 WHERE RaceID = 2;
        """)
        con.execute("UPDATE Player_State SET Day = 45873, CurrentSeason = 2025")

    def pick(self, order, sprints=(MONZA,), season=2025, weather=()):
        return projects.apply_choices(self.con, [{"kind": projects.CALENDAR, "season": season, "order": order, "sprints": list(sprints), "weather": list(weather), "day": 45873}])

    def races(self, season=2025):
        return self.con.execute("SELECT RaceID, Day, TrackID, State, RainRace, TemperatureRace, WeekendType FROM Races WHERE SeasonID = ? ORDER BY Day", (season,)).fetchall()

    def next_season(self, over=0):
        self.con.execute("UPDATE Player_State SET Day = 46030, CurrentSeason = 2026")
        self.con.executemany("INSERT INTO Races (RaceID, SeasonID, Day, TrackID, State, RainRace, TemperatureRace, WeekendType) VALUES (?, 2026, ?, ?, ?, 0, 20, 0)", [(11 + i, 46100 + 7 * i, t, 2 if i < over else 0) for i, t in enumerate((MIAMI, SPA, MONZA, BAKU))])

    def test_tracks_move_and_dates_stay(self):
        before = self.races()
        done, problems = self.pick([MONZA, SPA, BAKU])
        self.assertEqual(problems, [])
        self.assertEqual(done, ["31 Aug: Italy instead of Belgium", "7 Sep: Belgium instead of Italy"])
        self.assertEqual(self.races(), [before[0], (2, 45900, MONZA, 0, 0, 28, 1), (3, 45907, SPA, 0, 1, 15, 0), before[3]])  # weather and sprint go along
        self.assertEqual(self.pick([MONZA, SPA, BAKU]), ([], []))
        self.assertFalse(projects.is_on(self.con))

    def test_sprints(self):
        done, _ = self.pick([SPA, MONZA, BAKU], [BAKU])
        self.assertEqual(done, ["Now a sprint weekend: Azerbaijan", "No longer a sprint weekend: Italy"])
        self.assertEqual([r[-1] for r in self.races()], [0, 0, 0, 1])

    def sky(self, track):
        return self.con.execute("SELECT RainPractice, TemperaturePractice, WeatherStatePractice, RainQualifying, WeatherStateQualifying, RainRace, TemperatureRace, WeatherStateRace FROM Races WHERE TrackID = ?", (track,)).fetchone()

    def test_weather(self):
        done, problems = self.pick([SPA, MONZA, BAKU], weather=[[MONZA, 0, 2, 21], [MONZA, 1, 32, 20], [MONZA, 2, 16, 12], [SPA, 2, 1, 15], [MIAMI, 2, 32, 5]])
        self.assertEqual((done, problems), (["Belgium weather: race sunny 15\u00b0C", "Italy weather: qualifying heavy rain 20\u00b0C, race rain 12\u00b0C"], []))
        self.assertEqual(self.sky(MONZA), (0, 21.4, 2, 1, 32, 1, 12, 16))  # practice was already like that, so its exact temperature stays
        self.assertEqual(self.sky(SPA)[-3:], (0, 15, 1))
        self.assertEqual(self.sky(MIAMI)[-2:], (30, 1))  # it's over

    def test_weather_goes_with_its_track_and_can_be_put_back(self):
        before = self.races()
        self.assertEqual(self.pick([BAKU, SPA, MONZA], weather=[[BAKU, 2, 32, 10]])[1], [])
        self.assertEqual((self.races()[1][2], self.sky(BAKU)[-3:]), (BAKU, (1, 10, 32)))
        first = schedule.view(self.con)["before"]
        self.pick([r["track"] for r in first], [MONZA], weather=[[r["track"], i, w["kind"], w["degrees"]] for r in first if r["weather"] for i, w in enumerate(r["weather"])])
        self.assertEqual(self.races(), before)

    def test_weather_thats_refused(self):
        for bad, season, why in (([MONZA, 2, 3, 20], 2025, "isn't weather"), ([MONZA, 3, 1, 20], 2025, "isn't weather"), ([MONZA, 2, 1, 46], 2025, "whole degrees"), ([MONZA, 2, 1, 20.5], 2025, "whole degrees"), ([MONZA, 2, 1, 20], 2026, "once it starts")):
            self.assertIn(why, self.pick([SPA, MONZA, BAKU, MIAMI][:4 if season == 2026 else 3], season=season, weather=[bad])[1][0])

    def test_the_original_order_is_remembered(self):
        before = self.races()
        self.pick([BAKU, SPA, MONZA], [])
        self.pick([MONZA, SPA, BAKU], [SPA])
        first = schedule.view(self.con)["before"]
        self.assertEqual([r["track"] for r in first], [MIAMI, SPA, MONZA, BAKU])
        self.pick([r["track"] for r in first], [r["track"] for r in first if r["sprint"]])
        self.assertEqual(self.races(), before)

    def test_a_race_that_was_run_while_the_choice_waited(self):
        self.con.execute("UPDATE Races SET State = 2 WHERE RaceID = 2")
        self.assertEqual(self.pick([BAKU, SPA, MONZA])[1], [])
        self.assertEqual([r[2] for r in self.races()], [MIAMI, SPA, BAKU, MONZA])

    def test_what_is_refused(self):
        before = self.races()
        for order, sprints, season, why in (([MONZA, MONZA, SPA], (), 2025, "only be on the calendar once"), ([MONZA, SPA, BAKU, 8], (), 2025, "isn't on the calendar"),
                                            ([MONZA, SPA], (), 2025, "still to come are missing"), ([MONZA, SPA, BAKU], (), 2026, "tracks are missing"),
                                            ([MONZA, SPA, BAKU], (8,), 2025, "isn't on the calendar"), ([MONZA], (), 2024, "is over"), ([MONZA], (), 2027, "only this season")):
            self.assertIn(why, self.pick(order, sprints, season)[1][0])
        self.con.execute("INSERT INTO Save_Weekend VALUES (1)")
        self.assertIn("race weekend is in progress", self.pick([BAKU, SPA, MONZA])[1][0])
        self.assertEqual(self.races(), before)

    def test_next_season_waits_until_it_starts(self):
        before = self.races()
        self.assertEqual(self.pick([BAKU, MIAMI, MONZA, SPA], [SPA], 2026)[1], [])
        self.assertEqual(self.races(), before)
        self.assertFalse(schedule.due(self.con))
        self.assertTrue(schedule.view(self.con)["next"]["planned"])
        self.next_season()
        self.assertTrue(projects.due(self.con))
        self.assertEqual(schedule.carry_out(self.con)[0]["heading"], "2026 calendar")
        self.assertEqual([(r[1], r[2], r[-1]) for r in self.races(2026)], [(46100, BAKU, 0), (46107, MIAMI, 0), (46114, MONZA, 0), (46121, SPA, 1)])
        self.assertFalse(schedule.due(self.con))  # only once, so later changes stay
        self.assertFalse(schedule.view(self.con)["next"]["planned"])

    def test_a_plan_that_arrives_after_the_first_race(self):
        self.pick([BAKU, MIAMI, MONZA, SPA], [], 2026)
        self.next_season(over=1)
        schedule.carry_out(self.con)
        self.assertEqual([r[2] for r in self.races(2026)], [MIAMI, BAKU, MONZA, SPA])

    def test_leaving_next_season_to_the_game(self):
        self.pick([BAKU, MIAMI, MONZA, SPA], [], 2026)
        self.assertEqual(self.pick(None, (), 2026), (["2026 calendar: left to the game"], []))
        self.next_season()
        self.assertFalse(schedule.due(self.con))


if __name__ == "__main__":
    unittest.main()
