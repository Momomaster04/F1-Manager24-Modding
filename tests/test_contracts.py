"""Tests for engine supply deals, on the fake career with the whole grid in it."""
import unittest

from f1mod import contracts, lineup, programme, projects
from f1mod.edits import set_supplier
from test_lineup import add_races, grid
from test_projects import new_season, race

WILLIAMS, MCLAREN, M = 6, 2, 1_000_000


class DealTests(unittest.TestCase):
    def start(self, player=WILLIAMS, races=12):
        con = grid(player=player, races=races)
        self.addCleanup(con.close)
        return con

    def supplier(self, con, team=WILLIAMS):
        return con.execute("SELECT m.Name FROM Parts_TeamHistory h JOIN Parts_Enum_EngineManufacturers m ON m.Value = h.EngineManufacturer "
                           "WHERE h.TeamID = ? AND h.SeasonID = (SELECT CurrentSeason FROM Player_State)", (team,)).fetchone()[0]

    def balance(self, con):
        return con.execute("SELECT Balance FROM Finance_TeamBalance WHERE TeamID = ?", (WILLIAMS,)).fetchone()[0]

    def season_over(self, con):
        while contracts._races(con, projects._season(con))[1]:
            race(con)
        projects.advance(con, 1)

    def next_season(self, con, **suppliers):
        """The game moves on, and gives some teams other suppliers."""
        self.season_over(con)
        season = new_season(con)
        add_races(con, season, 12)
        for team, maker in suppliers.items():
            con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = ? WHERE SeasonID = ? AND TeamID = ?", (maker, season, int(team[1:])))
        return season

    def test_a_deal_holds_when_the_game_changes_supplier(self):
        con = self.start()
        self.assertEqual(projects.apply_choices(con, [{"kind": "deal", "years": 3, "season": 2024}])[1], [])
        projects.advance(con, 1)
        self.assertEqual({k: contracts.deal(con)[k] for k in ("maker", "first", "last")}, {"maker": "Mercedes", "first": 2024, "last": 2026})
        self.next_season(con, t6=2)
        self.assertEqual(self.supplier(con), "Renault")
        self.assertTrue(projects.due(con))
        report = projects.advance(con, 1)
        self.assertEqual(self.supplier(con), "Mercedes")
        self.assertIn("Williams stay with Mercedes: their deal runs until the end of 2026", [c for g in report for c in g["changes"]])
        self.assertFalse(contracts.due(con))

    def test_every_length_ends_when_it_should(self):
        for years in contracts.YEARS:
            con = self.start()
            projects.apply_choices(con, [{"kind": "deal", "years": years, "season": 2024}])
            projects.advance(con, 1)
            for season in range(2025, 2024 + years):
                self.next_season(con, t6=2)
                projects.advance(con, 1)
                self.assertEqual((season, self.supplier(con)), (season, "Mercedes"))
            self.season_over(con)
            self.assertIsNone(contracts.locked(con))
            self.next_season(con, t6=2)
            projects.advance(con, 1)
            self.assertEqual(self.supplier(con), "Renault")

    def test_two_seasons_unless_another_length_is_picked(self):
        con = self.start()
        projects.advance(con, 1)
        self.assertEqual(contracts.deal(con)["last"], 2025)
        with self.assertRaises(ValueError):
            contracts.sign(con, 1, 2024)

    def test_with_an_engine_of_your_own_it_runs_until_thats_ready(self):
        con = self.start()
        projects.start_programme(con, None, "Grove")
        projects.advance(con, 1)
        self.assertEqual(contracts.deal(con)["last"], 2025)
        self.season_over(con)
        self.assertEqual(contracts.view(con)["locked"], True)
        self.next_season(con, t6=2)
        projects.advance(con, 1)
        self.assertEqual(self.supplier(con), "Mercedes")
        self.next_season(con)
        projects.advance(con, 1)
        self.assertEqual((self.supplier(con), contracts.deal(con), contracts.view(con)), ("Grove", None, None))

    def test_one_season_costs_extra(self):
        con = self.start()
        projects.apply_choices(con, [{"kind": "deal", "years": 2, "season": 2024}])
        projects.advance(con, 1)
        self.season_over(con)
        projects.apply_choices(con, [{"kind": "leave", "season": 2024}])
        projects.start_programme(con, None, "Grove")
        self.assertEqual(programme.view(con)["seasons"], 1)  # the season that's over doesn't count
        self.next_season(con, t6=2)
        before = self.balance(con)
        report = projects.advance(con, 1)
        self.assertEqual(before - self.balance(con), 3 * M)
        self.assertIn("You're signed with Renault until the end of 2025", [c for g in report for c in g["changes"]])

    def test_leaving_early_is_paid_for_and_frees_the_next_season(self):
        con = self.start()
        projects.apply_choices(con, [{"kind": "deal", "years": 4, "season": 2024}])
        projects.advance(con, 1)
        self.season_over(con)
        self.assertEqual((contracts.view(con)["locked"], contracts.view(con)["leave"]), (True, 30 * M))
        before = self.balance(con)
        self.assertTrue(projects.apply_choices(con, [{"kind": "deal", "years": 2, "season": 2025}])[1])  # still signed
        self.assertEqual(projects.apply_choices(con, [{"kind": "leave", "season": 2024}, {"kind": "deal", "years": 5, "season": 2025}])[1], [])
        self.assertEqual(before - self.balance(con), 30 * M)
        self.assertFalse(contracts.view(con)["locked"])
        self.next_season(con, t6=1)
        projects.advance(con, 1)
        self.assertEqual((contracts.deal(con)["maker"], contracts.deal(con)["last"]), ("Ferrari", 2029))

    def test_other_teams_stop_swapping_and_have_their_real_deals_in_2026(self):
        con = self.start()
        projects.advance(con, 1)
        self.next_season(con, t2=2)
        projects.advance(con, 1)
        self.assertEqual(self.supplier(con, MCLAREN), "Mercedes")
        self.next_season(con)
        projects.advance(con, 1)
        self.assertEqual((self.supplier(con, MCLAREN), self.supplier(con, 8)), ("Mercedes", lineup.RED_BULL_FORD))
        self.assertEqual(con.execute("SELECT LastSeason FROM F1Mod_SupplierDeals WHERE TeamID = ?", (MCLAREN,)).fetchone(), (2030,))
        self.next_season(con, t2=2)
        projects.advance(con, 1)
        self.assertEqual(self.supplier(con, MCLAREN), "Mercedes")

    def test_nobody_is_signed_up_in_the_middle_of_a_season(self):
        con = self.start()
        race(con)
        projects.advance(con, 1)
        self.assertIsNone(contracts.deal(con))
        self.next_season(con)
        projects.advance(con, 1)
        self.assertEqual((contracts.deal(con)["first"], contracts.deal(con)["last"]), (2025, 2026))

    def test_a_career_the_mod_doesnt_follow_has_no_deal(self):
        con = grid(player=WILLIAMS, season=2027, races=12)
        self.addCleanup(con.close)
        self.assertIsNone(contracts.deal(con))
        self.assertFalse(projects.due(con))

    def test_a_supplier_changed_on_the_panel_takes_over_the_deal(self):
        con = self.start()
        projects.advance(con, 1)
        set_supplier(con, WILLIAMS, 1)
        contracts.follow(con, WILLIAMS, 1)
        self.assertFalse(contracts.due(con))
        self.assertEqual(contracts.deal(con)["maker"], "Ferrari")


if __name__ == "__main__":
    unittest.main()
