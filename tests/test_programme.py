"""Tests for the player's own engine, on the fake career with the whole grid in it."""
import unittest

from f1mod import development, lineup, programme, projects, queries, workshop
from test_lineup import grid, play
from test_projects import race

M = 1_000_000
WILLIAMS = 6


def balance(con):
    return con.execute("SELECT Balance FROM Finance_TeamBalance WHERE TeamID = (SELECT TeamID FROM Player)").fetchone()[0]


class ProgrammeTests(unittest.TestCase):
    def start(self, *args, **kwargs):
        con = grid(*args, **{"player": WILLIAMS, "races": 12, **kwargs})
        self.addCleanup(con.close)
        projects.advance(con, 1)
        return con

    def choose(self, con, **choice):
        return projects.apply_choices(con, [{"kind": "start", "target": projects.REGS, "part": 0, "stat": 10, "push": "normal", "day": projects._today(con), "seed": 1, **choice}])

    def test_starting_takes_the_first_payment_and_nothing_races_yet(self):
        con = self.start()
        before = balance(con)
        changes = projects.start_programme(con, None, "Grove Power")
        self.assertIn("Grove Power started. It races in 2026", changes)
        self.assertEqual(before - balance(con), 10 * M)
        self.assertEqual(len(development.makers(con)), 4)
        self.assertEqual(programme.view(con)["mine"]["name"], "Grove Power")
        self.assertEqual(len(self.choose(con, target=projects.NOW)[1]), 1)  # only its new engine can be worked on
        self.assertEqual(self.choose(con)[1], [])

    def test_the_whole_factory_is_paid_by_the_first_race(self):
        for partner, whole in ((None, 50 * M), ("Porsche", 25 * M)):
            con = self.start()
            before = balance(con)
            projects.start_programme(con, partner, "")
            play(con)
            self.assertEqual(before - balance(con), whole)

    def test_it_races_in_2026_with_the_players_team(self):
        con = self.start()
        projects.start_programme(con, "Porsche", "")
        play(con)
        mine = projects.player_maker(con)
        self.assertGreater(mine, 0)
        self.assertEqual(workshop.works_team(con, mine), WILLIAMS)
        self.assertEqual(len(development.makers(con)), 7)
        self.assertEqual(workshop.maker_heritage(con, mine), 59)
        self.assertEqual(con.execute("SELECT EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = 2026 AND TeamID = ?", (WILLIAMS,)).fetchone()[0], mine)
        self.assertIsNone(programme.player_builder(con))
        self.assertEqual(lineup.lost(con), [])
        self.assertIn("already have your own engine", programme.cant_start(con))

    def test_a_partner_pays_for_projects_first(self):
        con = self.start()
        projects.start_programme(con, "BMW", "")
        before = balance(con)
        self.assertEqual(self.choose(con)[1], [])
        self.assertEqual(balance(con), before)  # 10 of BMW's 15 million
        self.assertEqual(self.choose(con, part=1, stat=15, push="aggressive")[1], [])
        self.assertEqual(before - balance(con), 4 * M)  # 9 million, and BMW had 5 left

    def test_a_cancelled_project_gives_each_side_its_own_money_back(self):
        con = self.start()
        programme.set_prices(con, {"BMW": 4 * M})
        projects.start_programme(con, "BMW", "")
        before = balance(con)
        self.choose(con)
        self.assertEqual(before - balance(con), 6 * M)
        number = con.execute("SELECT ProjectID FROM F1Mod_EngineProjects WHERE ManufacturerID = ?", (programme.player_builder(con),)).fetchone()[0]
        projects.apply_choices(con, [{"kind": "cancel", "project": number}])
        self.assertEqual(balance(con), before)
        self.assertEqual(programme.view(con)["mine"]["partner_left"], 4 * M)

    def test_changed_prices_count_from_now_on(self):
        con = self.start()
        changes = programme.set_prices(con, {"factory": 80 * M, "upfront": 20 * M, "normal": 12 * M, "Porsche": 10 * M})
        self.assertEqual(len(changes), 3)  # Porsche's didn't change
        before = balance(con)
        projects.start_programme(con, None, "")
        self.assertEqual(before - balance(con), 20 * M)
        self.choose(con)
        self.assertEqual(before - balance(con), 32 * M)
        programme.set_prices(con, {"factory": 20 * M})  # cheaper than what's been paid: nothing more, and nothing back
        self.assertEqual(programme.view(con)["mine"]["each"], 0)
        programme.set_prices(con, {"normal": 10 * M})
        self.assertIsNone(development._setting(con, "Price.normal"))

    def test_prices_that_make_no_sense_are_refused(self):
        con = self.start()
        for new in ({"factory": -1}, {"partner_share": 101}, {"upfront": 60 * M}):
            with self.assertRaises(ValueError):
                programme.set_prices(con, new)

    def test_a_free_engine_works(self):
        con = self.start()
        programme.set_prices(con, {key: 0 for key in programme.PRICES})
        before = balance(con)
        projects.start_programme(con, None, "")
        self.choose(con)
        play(con)
        self.assertEqual(balance(con), before)

    def test_a_start_late_in_the_last_season_misses_the_overhaul(self):
        con = self.start(season=2025)
        self.assertEqual(programme.view(con)["debut"], 2026)
        race(con)
        projects.advance(con, 1)
        view = programme.view(con)
        self.assertEqual(view["missed"], 2026)
        projects.start_programme(con, None, "")
        self.assertNotEqual(programme.view(con)["mine"]["debut"], 2026)

    def test_who_cant_start_one(self):
        self.assertIn("already have your own engine: Ferrari", programme.cant_start(self.start(player=1)))
        self.assertIn("Audi are already building", programme.cant_start(self.start(player=9)))
        con = self.start()
        for partner, name in ((None, "ferrari"), (None, "Audi"), (None, "<b>"), (None, "x" * 21), ("Audi", "")):
            with self.assertRaises(ValueError):
                projects.start_programme(con, partner, name)
        projects.start_programme(con, None, "")
        with self.assertRaises(ValueError):
            projects.start_programme(con, None, "Another")

    def test_giving_up_leaves_nothing_behind(self):
        con = self.start()
        projects.start_programme(con, None, "")
        self.choose(con)
        number, before = programme.player_builder(con), balance(con)
        projects.stop_programme(con)
        self.assertEqual(balance(con) - before, 15 * M)  # the project hadn't raced yet, so 10 of it, and half of what the factory cost
        self.assertIsNone(projects.player_maker(con))
        self.assertEqual(con.execute("SELECT COUNT(*) FROM F1Mod_EngineProjects WHERE ManufacturerID = ?", (number,)).fetchone()[0], 0)
        self.assertEqual(programme.cant_start(con), "")
        play(con)
        self.assertEqual(len(development.makers(con)), 6)

    def test_the_first_engine_is_less_durable(self):
        con = self.start()
        projects.start_programme(con, None, "")
        play(con)
        self.assertEqual(lineup.first_engines(con, 2026), {projects.player_maker(con), *(m for m, n, _ in development.makers(con) if n in ("Audi", "Red Bull Ford"))})
        self.assertEqual(lineup.first_engines(con, 2027), set())


if __name__ == "__main__":
    unittest.main()
