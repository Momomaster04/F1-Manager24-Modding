"""Tests for the season report, selling your engine, giving up on one, and engine makers that come and go."""
import unittest
from unittest import mock

from f1mod import contracts, development, future, history, lineup, movers, programme, projects, report, supply
from test_lineup import add_races, grid, play
from test_programme import balance
from test_projects import new_season, race, serial

WILLIAMS, MCLAREN, HAAS, RACING_BULLS, ALPINE, M = 6, 2, 7, 8, 5, 1_000_000


class Career(unittest.TestCase):
    def racing(self, partner=None):
        """Williams in 2026, with an engine of their own that has just started racing."""
        con = grid(player=WILLIAMS)
        self.addCleanup(con.close)
        projects.start_programme(con, partner, "")
        play(con)
        race(con)
        projects.advance(con, 4)
        return con

    def choose(self, con, **raw):
        return projects.apply_choices(con, [projects.read_choice(con, raw, 0)])[1]

    def best(self, con, maker, by=200):
        """Make an engine clearly better than the rest."""
        design = dict((m, d) for m, _, d in development.makers(con))[maker][0]
        con.execute("UPDATE Parts_Designs_StatValues SET Value = Value + ?, UnitValue = UnitValue + ? WHERE DesignID = ? AND PartStat = 10", (by * 5, by / 10, design))

    def end_season(self, con):
        while contracts._races(con, projects._season(con))[1]:
            race(con)
        projects.advance(con, 5)

    def next_season(self, con):
        self.end_season(con)
        add_races(con, new_season(con))
        return [c for g in projects.advance(con, 6) for c in g["changes"]]

    def supplier(self, con, team, season=None):
        return con.execute("SELECT EngineManufacturer FROM Parts_TeamHistory WHERE TeamID = ? AND SeasonID = ?", (team, season or projects._season(con))).fetchone()[0]


class ReportTests(Career):
    def test_a_season_is_compared_with_how_it_started(self):
        con = self.racing()
        mine = future.racing(con)
        before = next(m for m in report.view(con)["makers"] if m["yours"])
        self.assertEqual(before["gain"], 0)
        self.best(con, mine)
        self.end_season(con)
        now = report.view(con)
        me = next(m for m in now["makers"] if m["yours"])
        self.assertTrue(now["over"])
        self.assertGreater(me["gain"], 5)
        self.assertEqual(me["place"], 1)
        self.assertEqual(sorted(m["place"] for m in now["makers"])[0], 1)
        self.assertEqual(sum(len(m["teams"]) for m in now["makers"]), 10)
        self.assertEqual(now["highlights"][0]["name"], me["name"])

    def test_old_seasons_are_kept(self):
        con = self.racing()
        self.end_season(con)
        end = {m["name"]: m["end"] for m in report.view(con)["makers"]}
        self.next_season(con)
        now = report.view(con)
        self.assertEqual((now["season"], now["seasons"]), (2027, [2027, 2026, 2025, 2024]))
        old = report.view(con, 2026)
        self.assertEqual({m["name"]: m["end"] for m in old["makers"]}, end)
        self.assertFalse(old["live"])
        self.assertEqual(report.view(con, 1999)["season"], 2027)

    def test_who_supplies_whom_next_season(self):
        con = self.racing()
        deals = {d["team"]: d for d in report.view(con)["deals"]}
        self.assertEqual((deals["McLaren"]["next"], deals["McLaren"]["until"]), ("Mercedes", 2030))
        self.assertTrue(deals["Williams"]["own"])

    def test_an_engine_on_hold_still_has_its_old_seasons(self):
        con = self.racing()
        self.choose(con, kind="future", what="customer", supplier="Ferrari", years=2)
        self.next_season(con)
        self.assertIn(["Williams"], [m["teams"] for m in report.view(con, 2026)["makers"]])
        self.assertNotIn("Williams", [m["name"] for m in report.view(con)["makers"]])


class SupplyTests(Career):
    def offer(self, con, team):
        return next(t for t in supply.view(con)["teams"] if t["id"] == team)

    def test_only_a_better_engine_finds_customers(self):
        con = self.racing()
        self.best(con, future.racing(con), -100)
        self.assertFalse(self.offer(con, HAAS)["wants"])
        self.assertIn("said no", self.choose(con, kind="supply", team=HAAS, years=3)[0])

    def test_a_customer_signs_races_and_pays(self):
        con = self.racing()
        mine = future.racing(con)
        self.best(con, mine)
        offer, before = self.offer(con, HAAS), balance(con)
        self.assertEqual((offer["wants"], offer["until"], offer["cost"]), (True, 2030, 40 * M))
        self.assertEqual(self.choose(con, kind="supply", team=HAAS, years=3), [])
        self.assertEqual(before - balance(con), 40 * M)  # bought out of four more years with Ferrari
        self.assertNotEqual(self.supplier(con, HAAS), mine)
        self.next_season(con)
        self.assertEqual(self.supplier(con, HAAS), mine)
        self.assertFalse(projects.due(con))
        before = balance(con)
        for _ in range(4):
            race(con)
        projects.advance(con, 7)
        self.assertEqual(balance(con) - before, 20 * M)
        self.next_season(con)
        self.assertEqual(self.supplier(con, HAAS), mine)

    def test_taking_it_back_returns_the_money(self):
        con = self.racing()
        self.best(con, future.racing(con))
        before = balance(con)
        self.choose(con, kind="supply", team=HAAS, years=3)
        self.choose(con, kind="supply", team=HAAS, years=5)  # changing your mind about the years costs nothing more
        self.assertEqual(before - balance(con), 40 * M)
        self.choose(con, kind="supply", team=HAAS, years=None)
        self.assertEqual(balance(con), before)
        self.next_season(con)
        self.assertNotEqual(self.supplier(con, HAAS), future.racing(con))

    def test_no_more_than_two_and_not_red_bulls_other_team(self):
        con = self.racing()
        self.best(con, future.racing(con))
        with mock.patch.object(supply, "MOST", 1):
            self.assertEqual(self.choose(con, kind="supply", team=HAAS, years=2), [])
            self.assertTrue(self.choose(con, kind="supply", team=MCLAREN, years=2))
        self.assertEqual(self.offer(con, RACING_BULLS)["why"], "Red Bull own them")
        self.assertTrue(self.choose(con, kind="supply", team=1, years=2))  # Ferrari make their own

    def test_a_dear_engine_has_to_be_better(self):
        con = self.racing()
        self.best(con, future.racing(con))
        self.assertTrue(self.offer(con, HAAS)["wants"])
        programme.set_prices(con, {"supply": 500 * M})
        self.assertFalse(self.offer(con, HAAS)["wants"])

    def test_putting_the_engine_on_hold_ends_it(self):
        con = self.racing()
        self.best(con, future.racing(con))
        before = balance(con)
        self.choose(con, kind="supply", team=HAAS, years=3)
        self.choose(con, kind="future", what="customer", supplier="Mercedes", years=2)
        self.next_season(con)
        self.assertEqual((balance(con), supply.signed(con), supply.view(con)), (before, {}, None))
        self.assertEqual(self.supplier(con, HAAS), 1)

    def test_nothing_to_sell_without_an_engine(self):
        con = grid(player=WILLIAMS)
        self.addCleanup(con.close)
        self.assertIsNone(supply.view(con))
        self.assertTrue(self.choose(con, kind="supply", team=HAAS, years=3))


    def test_racing_bulls_stay_with_red_bull_when_their_deal_ends(self):
        con = self.racing()
        con.execute("UPDATE F1Mod_SupplierDeals SET LastSeason = 2026 WHERE TeamID = ?", (RACING_BULLS,))
        self.end_season(con)
        add_races(con, new_season(con))
        con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = 4 WHERE TeamID = ? AND SeasonID = 2027", (RACING_BULLS,))  # the game moves them
        projects.advance(con, 6)
        self.assertEqual(self.supplier(con, RACING_BULLS), self.supplier(con, 3))


class GivingUpTests(Career):
    def test_half_back_in_the_first_year_then_a_quarter(self):
        for later, share in ((0, 50), (400, 25)):
            for partner, paid in ((None, 10 * M), ("BMW", 5 * M)):
                con = grid(player=WILLIAMS)
                self.addCleanup(con.close)
                projects.start_programme(con, partner, "")
                con.execute("UPDATE Player_State SET Day = Day + ?", (later,))
                before = balance(con)
                self.assertEqual(programme.view(con)["mine"]["back"], paid * share // 100)
                projects.stop_programme(con)
                self.assertEqual(balance(con) - before, paid * share // 100)


class MoverTests(Career):
    def announced(self, chance=1.0, player=1):
        """April 2028, with an overhaul just announced for 2030 and Renault last two years running."""
        con = grid(player=player)
        self.addCleanup(con.close)
        projects.advance(con, 1)
        play(con, 2028)
        for season in (2026, 2027):
            con.execute("UPDATE F1Mod_EngineYears SET EndWorth = 60 WHERE Season = ? AND MakerID = 2", (season,))
        con.execute("UPDATE Player_State SET Day = ?", (serial(2028, 3, 5),))
        self.assertEqual(self.choose(con, kind="announce", season=2030, focus="power"), [])
        with mock.patch.dict(movers.CHANCE, {movers.TAKEOVER: chance, movers.JOIN: chance}):
            self.assertTrue(projects.due(con))
            projects.advance(con, 9)
        return con

    def moves(self, con):
        return {m["kind"]: m for m in movers._planned(con)}

    def to(self, con, season):
        while projects._season(con) < season:
            self.next_season(con)

    def test_nothing_before_an_overhaul_is_announced(self):
        con = grid()
        self.addCleanup(con.close)
        projects.advance(con, 1)
        play(con, 2027)
        self.assertEqual(movers._planned(con), [])
        self.assertFalse(movers.due(con))

    def test_a_carmaker_takes_over_the_last_one(self):
        con = self.announced()
        move = self.moves(con)[movers.TAKEOVER]
        self.assertEqual((move["maker"], move["team"], move["season"]), (2, ALPINE, 2030))
        self.assertIn("Renault want to quit", projects.view(con)["calendar"][2]["moves"][0]["text"])
        self.assertFalse(projects.due(con))
        self.to(con, 2030)
        self.assertEqual(dict((m, n) for m, n, _ in development.makers(con))[2], move["name"])
        self.assertEqual(self.supplier(con, ALPINE), 2)
        self.assertEqual((lineup.engines_then(con)[(2029, ALPINE)], movers.game_name(con, 2, move["name"])), ("Renault", "Renault"))
        self.assertNotIn((2030, ALPINE), lineup.engines_then(con))
        self.assertFalse(projects.due(con))
        self.assertIn(move["name"], [m["name"] for m in report.view(con)["makers"]])
        self.assertIn("Renault", [m["name"] for m in report.view(con, 2029)["makers"]])
        con.execute("UPDATE Parts_Enum_EngineManufacturers SET Name = 'Renault' WHERE Value = 2")  # the game puts it back
        projects.advance(con, 3)
        self.assertEqual(dict((m, n) for m, n, _ in development.makers(con))[2], move["name"])

    def test_a_carmaker_joins_with_a_customer_team(self):
        con = self.announced()
        move, before = self.moves(con)[movers.JOIN], len(development.makers(con))
        self.assertIn(move["team"], (MCLAREN, WILLIAMS, HAAS))
        self.next_season(con)
        self.assertTrue(con.execute("SELECT 1 FROM F1Mod_EngineProjects WHERE ManufacturerID = ?", (move["maker"],)).fetchone())
        self.to(con, 2030)
        names = {n: m for m, n, _ in development.makers(con)}
        self.assertEqual((len(names), self.supplier(con, move["team"])), (before + 1, names[move["name"]]))
        self.next_season(con)
        self.assertEqual(self.supplier(con, move["team"]), names[move["name"]])
        self.assertEqual(movers._planned(con), [])

    def test_the_fia_can_block_both(self):
        con = self.announced()
        before = {n for _, n, _ in development.makers(con)}
        for move in self.moves(con).values():
            self.assertEqual(self.choose(con, kind="move", move=move["id"], allowed=False), [])
        self.assertEqual(development.builders(con), [])
        self.to(con, 2030)
        self.assertEqual({n for _, n, _ in development.makers(con)}, before)

    def test_changing_your_mind_starts_them_again(self):
        con = self.announced()
        move = self.moves(con)[movers.JOIN]
        self.choose(con, kind="move", move=move["id"], allowed=False)
        self.choose(con, kind="move", move=move["id"], allowed=True)
        self.assertEqual([n for _, n, _, _ in development.builders(con)], [move["name"]])

    def test_calling_the_overhaul_off_calls_them_off(self):
        con = self.announced()
        self.assertEqual(self.choose(con, kind="announce", season=2030, focus=None), [])
        self.assertTrue(projects.due(con))
        projects.advance(con, 3)
        self.assertEqual((movers._planned(con), development.builders(con)), ([], []))
        self.assertFalse(projects.due(con))

    def test_sometimes_nobody_moves(self):
        self.assertEqual(movers._planned(self.announced(0.0)), [])

    def test_the_players_engine_is_never_taken_over(self):
        con = self.announced(player=ALPINE)
        self.assertNotEqual(self.moves(con).get(movers.TAKEOVER, {}).get("maker"), 2)

    def test_a_carmaker_with_its_own_engine_isnt_a_partner(self):
        con = self.announced(player=WILLIAMS)
        con.execute("UPDATE F1Mod_NewMakers SET Name = 'BMW' WHERE State = 'building'")
        self.assertNotIn("BMW", programme.partners(con))


if __name__ == "__main__":
    unittest.main()
