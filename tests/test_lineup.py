"""Tests for the 2026 engine makers, on the fake career with the whole grid in it."""
import sqlite3
import unittest
from unittest import mock

from f1mod import development, heritage, lineup, projects, queries, workshop
from f1mod.edits import stat_score
from test_panel import open_db
from test_projects import new_season, race, serial

GRID = {1: ("Ferrari", 1), 2: ("McLaren", 4), 3: ("Red Bull", 3), 4: ("Mercedes", 4), 5: ("Alpine", 2), 6: ("Williams", 4),
        7: ("Haas", 1), 8: ("Racing Bulls", 3), 9: ("Sauber", 1), 10: ("Aston Martin", 4)}
MAKERS = {1: ("Ferrari", 1, 1), 2: ("Renault", 5, 10), 3: ("Honda", 3, 4), 4: ("Mercedes", 4, 7)}
STATS = {(0, 10): 90, (0, 6): 75, (0, 14): 70, (1, 15): 60, (2, 15): 60}


def grid(player: int = 1, season: int = 2024, races: int = 4) -> sqlite3.Connection:
    """A career in its first season, with ten teams, four makers and each customer's own copy of its engine."""
    con = open_db()
    con.executescript("""DROP TABLE Parts_Designs; DROP TABLE Parts_TeamHistory; DELETE FROM Teams; DELETE FROM Races; DELETE FROM Parts_Enum_EngineManufacturers;
        DELETE FROM Parts_Designs_StatValues; DELETE FROM Parts_EnginePurchase_MonthlyPayments; DELETE FROM Finance_TeamBalance;
        CREATE TABLE Parts_Designs (DesignID INTEGER PRIMARY KEY, TeamID INTEGER, PartType INTEGER, ValidFrom INTEGER, DayCreated INTEGER, DayCompleted INTEGER, PartKnowledge REAL);
        CREATE TABLE Parts_TeamHistory (SeasonID INTEGER, TeamID INTEGER, EngineManufacturer INTEGER, PRIMARY KEY (SeasonID, TeamID));
        CREATE TABLE Finance_Transactions (TeamID INTEGER, Day INTEGER, Value INTEGER, TransactionType INTEGER, Reference INTEGER, AffectsCostCap INTEGER);""")
    con.execute("UPDATE Player SET TeamID = ?", (player,))
    con.execute("UPDATE Player_State SET Day = ?, CurrentSeason = ?", (serial(season, 3, 1), season))
    for maker, (name, team, first) in MAKERS.items():
        con.execute("INSERT INTO Parts_Enum_EngineManufacturers VALUES (?, ?, ?, ?, ?, ?, 20000000, 5000000, 1500000, 10)", (maker, name, team, first, first + 1, first + 2))
    for team, (name, maker) in GRID.items():
        own = MAKERS[maker][1] == team
        con.execute("INSERT INTO Teams VALUES (?, ?, ?, 1)", (team, name, name))
        con.execute("INSERT INTO Finance_TeamBalance VALUES (?, 50000000)", (team,))
        con.execute("INSERT INTO Parts_TeamHistory VALUES (?, ?, ?)", (season, team, maker))
        con.execute("INSERT INTO Parts_EnginePurchase_MonthlyPayments VALUES (?, ?, 5)", (team, maker))
        for part in range(3):
            design = MAKERS[maker][2] + part if own else 100 * team + part
            con.execute("INSERT INTO Parts_Designs VALUES (?, ?, ?, ?, ?, ?, ?)", (design, team, part, *((2022, -1, -1, 1) if own else (season, 45000, 45000, 0))))
            for (kind, stat), shown in STATS.items():
                if kind == part:
                    shown = shown + (maker == 3) * 5
                    con.execute("INSERT INTO Parts_Designs_StatValues VALUES (?, ?, ?, ?)", (design, stat, stat_score(kind, stat, shown), shown))
    add_races(con, season, races)
    con.commit()
    return con


def add_races(con: sqlite3.Connection, season: int, count: int = 4) -> None:
    for i in range(count):
        con.execute("INSERT INTO Races VALUES (?, ?, ?, 0, 1)", (season * 100 + i, season, serial(season, 3, 10) + 7 * i))


def play(con: sqlite3.Connection, until: int = 2026) -> None:
    """Race through every season before `until`, then start it."""
    projects.advance(con, 1)
    while True:
        for _ in range(4):
            race(con)
            projects.advance(con, 2)
        season = new_season(con)
        add_races(con, season)
        projects.advance(con, 3)
        if season == until:
            return


class LineUpTests(unittest.TestCase):
    def start(self, *args, **kwargs):
        con = grid(*args, **kwargs)
        self.addCleanup(con.close)
        return con

    def suppliers(self, con):
        names = {m: n for m, n, _ in development.makers(con)}
        season = con.execute("SELECT CurrentSeason FROM Player_State").fetchone()[0]
        return {t: names[m] for t, m in con.execute("SELECT TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ?", (season,))}

    def test_only_a_career_in_its_2024_season_gets_the_line_up(self):
        new, later = self.start(), self.start(season=2025)
        self.assertTrue(projects.due(new))
        for con in (new, later):
            projects.advance(con, 1)
        self.assertEqual([b[1] for b in development.builders(new)], ["Honda", "Audi"])
        self.assertEqual(development.builders(later), [])
        self.assertFalse(lineup.to_plan(later))
        self.assertEqual(len(development.makers(new)), 4)  # nothing shows in the game's own list yet

    def test_a_career_from_before_this_existed_keeps_its_own_line_up(self):
        con = self.start()
        with mock.patch.object(lineup, "plan"):
            projects.advance(con, 1)
        race(con)
        projects.advance(con, 1)
        self.assertEqual(development.builders(con), [])

    def test_a_choice_made_first_doesnt_lose_the_line_up(self):
        con = self.start(player=5)
        projects.apply_choices(con, [{"kind": "cap", "value": 90_000_000}])
        self.assertEqual([b[1] for b in development.builders(con)], ["Honda", "Audi"])

    def test_honda_and_audi_start_a_year_after_the_others(self):
        con = self.start()
        play(con, 2025)
        started = "SELECT DISTINCT ManufacturerID FROM F1Mod_EngineProjects WHERE Season = ?"
        self.assertEqual({m for m, in con.execute(started, (2024,))}, {2, 3, 4})  # Ferrari is the player's
        race(con)
        projects.advance(con, 1)
        self.assertEqual({m for m, in con.execute(started, (2025,))}, {2, 3, 4, -1, -2})
        self.assertEqual({t for t, in con.execute("SELECT t.Target FROM F1Mod_ProjectTargets t JOIN F1Mod_EngineProjects p USING (ProjectID) WHERE p.ManufacturerID < 0")}, {projects.REGS})

    def test_2026_brings_six_makers_and_the_real_teams(self):
        con = self.start()
        play(con)
        self.assertEqual({n: workshop.works_team(con, m) for m, n, _ in development.makers(con)},
                         {"Ferrari": 1, "Renault": 5, "Honda": 10, "Mercedes": 4, "Red Bull Ford": 3, "Audi": 9})
        self.assertEqual(self.suppliers(con), {1: "Ferrari", 2: "Mercedes", 3: "Red Bull Ford", 4: "Mercedes", 5: "Renault", 6: "Mercedes", 7: "Ferrari",
                                               8: "Red Bull Ford", 9: "Audi", 10: "Honda"})
        self.assertEqual(queries.engines(con)["mismatches"], [])
        self.assertEqual(dict(con.execute("SELECT TeamID, EngineManufacturerID FROM Parts_EnginePurchase_MonthlyPayments"))[9], dict((n, m) for m, n, _ in development.makers(con))["Audi"])
        self.assertEqual(development.builders(con), [])
        self.assertFalse(projects.due(con))
        self.assertEqual({r[0] for r in con.execute("SELECT DISTINCT ManufacturerID FROM F1Mod_EngineProjects")} - {m for m, _, _ in development.makers(con)}, set())

    def test_new_makers_have_designs_the_game_keeps(self):
        con = self.start()
        play(con)
        for _, name, designs in development.makers(con):
            for design in designs.values():
                self.assertEqual(con.execute("SELECT ValidFrom, DayCreated, DayCompleted, PartKnowledge FROM Parts_Designs WHERE DesignID = ?", (design,)).fetchone(), (2022, -1, -1, 1), name)

    def test_red_bulls_work_since_2024_stays_with_red_bull(self):
        con = self.start()
        play(con, 2025)
        for part, stat in projects.STATS:
            con.execute("INSERT OR REPLACE INTO F1Mod_EngineResearch VALUES (2026, 3, ?, ?, 400)", (part, stat))
        before = con.execute("SELECT COUNT(*) FROM F1Mod_EngineProjects WHERE ManufacturerID = 3").fetchone()[0]
        season = new_season(con)
        projects.advance(con, 1)
        self.assertEqual(season, 2026)
        ford = next(m for m, n, _ in development.makers(con) if n == "Red Bull Ford")
        self.assertEqual(con.execute("SELECT COUNT(*) FROM F1Mod_EngineProjects WHERE ManufacturerID = ?", (ford,)).fetchone()[0], before)
        self.assertGreater(projects.index(con, ford), projects.index(con, 3))

    def test_the_players_own_deal_is_kept(self):
        con = self.start(player=6)
        play(con, 2025)
        new_season(con)
        con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = 2 WHERE SeasonID = 2026 AND TeamID = 6")  # Williams signed with Renault
        projects.advance(con, 1)
        self.assertEqual(self.suppliers(con)[6], "Renault")
        self.assertEqual(self.suppliers(con)[2], "Mercedes")

    def test_a_player_at_red_bull_keeps_running_the_engine(self):
        con = self.start(player=3)
        play(con)
        self.assertEqual(dict((m, n) for m, n, _ in development.makers(con))[projects.player_maker(con)], "Red Bull Ford")
        self.assertTrue(projects.view(con)["targets"])

    def test_a_player_at_sauber_becomes_audis_works_team(self):
        con = self.start(player=9)
        play(con, 2025)
        self.assertIsNone(projects.player_maker(con))  # Audi run their own programme until then, at no cost to the team
        new_season(con)
        projects.advance(con, 1)
        self.assertEqual(dict((m, n) for m, n, _ in development.makers(con))[projects.player_maker(con)], "Audi")
        self.assertEqual(con.execute("SELECT Balance FROM Finance_TeamBalance WHERE TeamID = 9").fetchone()[0], 50_000_000)

    def test_a_career_without_honda_at_red_bull_is_left_alone(self):
        con = self.start()
        con.execute("UPDATE Parts_Enum_EngineManufacturers SET TeamID = 8 WHERE Value = 3")
        projects.advance(con, 1)
        self.assertEqual(development.builders(con), [])

    def test_a_career_that_changed_its_makers_is_left_alone(self):
        con = self.start()
        play(con, 2025)
        con.execute("UPDATE Parts_Enum_EngineManufacturers SET TeamID = 9 WHERE Value = 3")
        new_season(con)
        projects.advance(con, 1)
        self.assertEqual(len(development.makers(con)), 4)
        self.assertEqual(development.builders(con), [])

    def test_a_maker_the_game_drops_is_put_back_with_its_engine(self):
        con = self.start()
        play(con)
        audi = next(m for m, n, _ in development.makers(con) if n == "Audi")
        engine = {k: projects.reading(con, audi, k) for k in development.DEV_STATS}
        old = list(development.makers(con)[-1][2].values())
        season = new_season(con)
        # What a season change could do: the maker gone, and Sauber with a new copy of somebody else's engine
        con.execute("DELETE FROM Parts_Enum_EngineManufacturers WHERE Value = ?", (audi,))
        con.execute("UPDATE Parts_TeamHistory SET EngineManufacturer = 1 WHERE SeasonID = ? AND TeamID = 9", (season,))
        for part, design in enumerate(old):
            con.execute("DELETE FROM Parts_Designs WHERE DesignID = ?", (design,))
            con.execute("DELETE FROM Parts_Designs_StatValues WHERE DesignID = ?", (design,))
            con.execute("INSERT INTO Parts_Designs VALUES (?, 9, ?, 2027, 46400, 46400, 0)", (5000 + part, part))
            con.execute("INSERT INTO Parts_Designs_StatValues SELECT ?, PartStat, 1, 1 FROM Parts_Designs_StatValues WHERE DesignID = ?", (5000 + part, 1 + part))
        self.assertEqual(lineup.lost(con), ["Audi"])
        self.assertTrue(projects.due(con))
        lineup.repair(con)
        self.assertEqual({k: projects.reading(con, audi, k) for k in development.DEV_STATS}, engine)
        self.assertEqual((lineup.lost(con), self.suppliers(con)[9]), ([], "Audi"))

    def test_the_editors_trigger_would_bring_back_the_right_engines(self):
        con = self.start()
        con.executescript("""CREATE TABLE Custom_Engines_Stats (engineId INTEGER, designId INTEGER, partStat INTEGER, unitValue REAL, Value REAL, PRIMARY KEY (engineId, designId, partStat));
            CREATE TABLE Custom_Engine_Allocations (teamId INTEGER, engineId INTEGER);""")
        con.executemany("INSERT INTO Custom_Engine_Allocations VALUES (?, 1)", [(t,) for t in GRID])
        play(con)
        for maker, _, designs in development.makers(con):
            team = workshop.works_team(con, maker)
            if team not in (3, 9, 10):
                continue
            engine = con.execute("SELECT engineId FROM Custom_Engine_Allocations WHERE teamId = ?", (team,)).fetchone()[0]
            self.assertEqual(engine, designs[0])
            for part, copy in ((0, engine), (1, engine + 2), (2, engine + 1)):
                self.assertEqual(dict(con.execute("SELECT partStat, Value FROM Custom_Engines_Stats WHERE engineId = ? AND designId = ?", (engine, copy))),
                                 dict(con.execute("SELECT PartStat, Value FROM Parts_Designs_StatValues WHERE DesignID = ?", (designs[part],))))

    def test_red_bull_ford_has_fords_heritage(self):
        self.assertEqual(heritage.rating("Red Bull Ford"), heritage.rating("Ford"))


if __name__ == "__main__":
    unittest.main()
