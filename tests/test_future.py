"""Tests for what the player can do with their own engine once it's racing, on the fake career with the whole grid in it."""
import unittest

from f1mod import contracts, development, future, programme, projects
from test_lineup import add_races, grid, play
from test_projects import new_season, race

WILLIAMS, M = 6, 1_000_000


class FutureTests(unittest.TestCase):
    def racing(self, partner=None, name=""):
        """Williams in 2026, with an engine of their own that has just started racing."""
        con = grid(player=WILLIAMS)
        self.addCleanup(con.close)
        projects.start_programme(con, partner, name)
        play(con)
        race(con)
        projects.advance(con, 4)
        return con

    def plan(self, con, what, **more):
        return projects.apply_choices(con, [projects.read_choice(con, {"kind": "future", "what": what, **more}, 0)])[1]

    def next_season(self, con):
        while contracts._races(con, projects._season(con))[1]:
            race(con)
        projects.advance(con, 5)
        add_races(con, new_season(con))
        return [c for g in projects.advance(con, 6) for c in g["changes"]]

    def supplier(self, con, season=None):
        return con.execute("SELECT m.Name FROM Parts_TeamHistory h JOIN Parts_Enum_EngineManufacturers m ON m.Value = h.EngineManufacturer WHERE h.TeamID = ? AND h.SeasonID = ?",
                           (WILLIAMS, season or projects._season(con))).fetchone()[0]

    def names(self, con):
        return [n for _, n, _ in development.makers(con)]

    def stats(self, con):
        return [r[0] for r in con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID IN (600, 601, 602) ORDER BY DesignID, PartStat")]

    def dangling(self, con):
        return con.execute("SELECT COUNT(*) FROM Parts_TeamHistory WHERE EngineManufacturer NOT IN (SELECT Value FROM Parts_Enum_EngineManufacturers)").fetchone()[0]

    def test_nothing_changes_unless_its_planned(self):
        con = self.racing("BMW")
        self.assertEqual(future.view(con)["planned"]["what"], "keep")
        self.next_season(con)
        self.assertEqual((self.supplier(con), programme.partner_of(con, future.racing(con))), ("Williams BMW", "BMW"))

    def test_a_partner_joins_next_season_and_pays(self):
        con = self.racing()
        self.assertEqual(self.plan(con, "partner", partner="Porsche"), [])
        number = future.racing(con)
        self.assertEqual((programme.partner_of(con, number), programme.partner_left(con, number, 2026)), (None, 0))  # not in the middle of a season
        self.assertEqual((future.view(con)["season"], future.view(con)["planned"]["partner"]), (2027, "Porsche"))
        self.assertIn("Porsche are now Williams's partner and pay towards its projects", self.next_season(con))
        self.assertEqual((self.supplier(con), programme.partner_left(con, number, 2027)), ("Williams Porsche", 10 * M))
        self.assertFalse(projects.due(con))
        self.assertEqual(self.plan(con, "alone"), [])
        self.next_season(con)
        self.assertEqual((self.supplier(con), programme.partner_of(con, number)), ("Williams", None))

    def test_a_name_the_player_chose_stays(self):
        con = self.racing(name="Grove Power")
        self.plan(con, "partner", partner="BMW")
        self.next_season(con)
        self.assertEqual(self.supplier(con), "Grove Power")

    def test_back_to_customer_and_then_back_again(self):
        con = self.racing("BMW")
        number, before = future.racing(con), self.stats(con)
        self.assertEqual(self.plan(con, "customer", supplier="Mercedes", years=2), [])
        self.assertEqual(self.supplier(con), "Williams BMW")
        report = self.next_season(con)
        self.assertIn("Williams BMW is on hold, and you race with Mercedes until the end of 2028", report)
        self.assertEqual((self.supplier(con), self.supplier(con, 2026), self.dangling(con)), ("Mercedes", "Mercedes", 0))
        self.assertNotIn("Williams BMW", self.names(con))
        self.assertIsNone(projects.player_maker(con))
        master = [r[0] for r in con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID IN (7, 8, 9) ORDER BY DesignID, PartStat")]
        self.assertEqual(self.stats(con), master)
        self.assertEqual((contracts.deal(con)["maker"], contracts.deal(con)["last"]), ("Mercedes", 2028))
        self.assertIn("on hold", programme.cant_start(con))
        self.assertTrue(future.view(con)["on_hold"])
        self.assertFalse(projects.due(con))
        projects.view(con)

        self.assertEqual(self.plan(con, "return"), [])
        self.assertIn("Williams BMW is back after 1 season on hold. It has some catching up to do", self.next_season(con))
        self.assertEqual((future.racing(con), self.supplier(con), self.supplier(con, 2026), self.supplier(con, 2027)), (number, "Williams BMW", "Williams BMW", "Mercedes"))
        self.assertTrue(all(now <= then for now, then in zip(self.stats(con), before)))
        self.assertIsNone(contracts.deal(con))
        self.assertFalse(future.view(con)["on_hold"])
        self.next_season(con)
        self.assertEqual(self.supplier(con), "Williams BMW")

    def test_customers_of_an_engine_on_hold_get_another_one(self):
        con = self.racing()
        con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = ? WHERE TeamID = 7 AND SeasonID = 2026", (future.racing(con),))
        contracts.follow(con, 7, future.racing(con))
        self.plan(con, "customer", supplier="Ferrari", years=5)
        while contracts._races(con, 2026)[1]:
            race(con)
        projects.advance(con, 5)
        add_races(con, new_season(con))
        con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = ? WHERE TeamID = 7 AND SeasonID = 2027", (future.racing(con),))
        projects.advance(con, 6)
        self.assertEqual(self.dangling(con), 0)
        self.assertEqual({t for t, in con.execute("SELECT TeamID FROM Parts_TeamHistory WHERE SeasonID = 2027 AND EngineManufacturer = 1")} & {6, 7}, {6, 7})

    def test_projects_stop_when_the_engine_is_put_on_hold(self):
        con = self.racing()
        self.plan(con, "customer", supplier="Ferrari")
        self.next_season(con)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM F1Mod_EngineProjects WHERE Status = 'running' AND ManufacturerID NOT IN (SELECT Value FROM Parts_Enum_EngineManufacturers)").fetchone(), (0,))

    def test_plans_can_be_changed_and_nonsense_is_refused(self):
        con = self.racing()
        self.plan(con, "customer", supplier="Ferrari")
        self.assertEqual(self.plan(con, "keep"), [])
        self.assertEqual(future.view(con)["planned"]["what"], "keep")
        self.assertTrue(self.plan(con, "return"))  # it isn't on hold
        self.assertTrue(self.plan(con, "partner", partner="Audi"))
        self.assertTrue(self.plan(con, "customer", supplier="Williams"))  # its own engine
        with self.assertRaises(ValueError):
            projects.read_choice(con, {"kind": "future", "what": "customer", "supplier": "Ferrari", "years": 9}, 0)

    def test_a_team_without_its_own_engine_has_nothing_to_plan(self):
        con = grid(player=WILLIAMS)
        self.addCleanup(con.close)
        self.assertIsNone(future.view(con))
        self.assertTrue(self.plan(con, "partner", partner="BMW"))


if __name__ == "__main__":
    unittest.main()
