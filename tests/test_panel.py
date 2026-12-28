"""Tests for the panel's data readers and pages, against a small fake career.

Run from the repo root: python -m unittest discover tests
"""
import json
import os
import sqlite3
import struct
import tempfile
import unittest
from unittest import mock
import zlib
from datetime import date
from pathlib import Path

from f1mod import projects, queries
from f1mod.panel import create_app

SCHEMA = """
CREATE TABLE Player_State (Day INTEGER, CurrentSeason INTEGER);
CREATE TABLE Player (TeamID INTEGER, FirstGameDay INTEGER, UniqueSeed INTEGER);
CREATE TABLE Staff_GameData (StaffID INTEGER, StaffType INTEGER);
CREATE TABLE Staff_Contracts (StaffID INTEGER, ContractType INTEGER, TeamID INTEGER, PosInTeam INTEGER);
CREATE TABLE Player_History (TeamID INTEGER, StartDay INTEGER, EndDay INTEGER);
CREATE TABLE Staff_Driver_RaceRecordBeforeGameStart (StaffID INTEGER, Formula INTEGER, TotalChampionshipWins INTEGER,
    TotalWins INTEGER, TotalPodiums INTEGER, TotalPoles INTEGER, TotalFastestLaps INTEGER);
CREATE TABLE Staff_Driver_RaceRecordSinceGameStart (StaffID INTEGER, Formula INTEGER, TotalChampionshipWins INTEGER,
    TotalWins INTEGER, TotalPodiums INTEGER, TotalPoles INTEGER, TotalFastestLaps INTEGER);
CREATE TABLE Teams_RaceRecordBeforeGameStart (TeamID INTEGER, TotalConstructorChampionshipWins INTEGER,
    TotalDriverWins INTEGER, TotalDriverPodiums INTEGER, TotalDriverPoles INTEGER, TotalDriverFastestLaps INTEGER);
CREATE TABLE Teams_RaceRecordSinceGameStart (TeamID INTEGER, TotalConstructorChampionshipWins INTEGER,
    TotalDriverWins INTEGER, TotalDriverPodiums INTEGER, TotalDriverPoles INTEGER, TotalDriverFastestLaps INTEGER);
CREATE TABLE Teams (TeamID INTEGER PRIMARY KEY, TeamName TEXT, TeamNameLocKey TEXT, Formula INTEGER);
CREATE TABLE Teams_Colours (ColourID INTEGER PRIMARY KEY, TeamID INTEGER, Colour INTEGER);
CREATE TABLE Parts_Enum_EngineManufacturers (Value INTEGER PRIMARY KEY, Name TEXT, TeamID INTEGER,
    EngineDesignID INTEGER, ErsDesignID INTEGER, GearboxDesignID INTEGER, Cost INTEGER,
    StartOfSeasonUpfrontCost INTEGER, StartOfSeasonMonthlyCost INTEGER, StartOfSeasonMonthlyCostNumMonths INTEGER);
CREATE TABLE Parts_Designs (DesignID INTEGER PRIMARY KEY, TeamID INTEGER, PartType INTEGER, ValidFrom INTEGER,
    DayCompleted INTEGER);
CREATE TABLE Parts_CarLoadout (TeamID INTEGER, LoadoutID INTEGER, PartType INTEGER, DesignID INTEGER);
CREATE TABLE Parts_Designs_StatValues (DesignID INTEGER, PartStat INTEGER, Value REAL, UnitValue REAL);
CREATE TABLE Parts_TeamHistory (SeasonID INTEGER, TeamID INTEGER, EngineManufacturer INTEGER);
CREATE TABLE Regulations_Enum_Changes (ChangeID INTEGER PRIMARY KEY, Name TEXT, CurrentValue REAL,
    PreviousValue REAL, MinValue REAL, MaxValue REAL);
CREATE TABLE Regulations_NonTechnical_PointSchemes (PointScheme INTEGER, RacePos INTEGER, Points INTEGER);
CREATE TABLE Regulations_NonTechnical_PartResources (ResourcePackage INTEGER, StandingPos INTEGER,
    WindTunnelBlocks INTEGER, CfdBlocks INTEGER);
CREATE TABLE Regulations_Enum_ChangeType (Value INTEGER, Name TEXT);
CREATE TABLE Regulations_Enum_State (Value INTEGER, Name TEXT);
CREATE TABLE Regulations_ChangeGroups (GroupID INTEGER, ChangeType INTEGER, LocKey TEXT);
CREATE TABLE Regulations_Proposals (ProposalID INTEGER, ChangeType INTEGER, VoteDay INTEGER, TargetSeason INTEGER);
CREATE TABLE Regulations_Proposals_ChangeGroups (ProposalID INTEGER, GroupID INTEGER, State INTEGER);
CREATE TABLE Finance_TeamBalance (TeamID INTEGER, Balance INTEGER);
CREATE TABLE Seasons (SeasonID INTEGER, PrizePool INTEGER, EntryBaseFee INTEGER,
    EntryPerPointFirst INTEGER, EntryPerPointOther INTEGER);
CREATE TABLE Regulations_NonTechnical_PrizeShare (DistributionSystem INTEGER, FinishPosition INTEGER, PrizeShare REAL);
CREATE TABLE Board_Payments (SeasonExpectation INTEGER, Budget INTEGER);
CREATE TABLE Board_SeasonObjectives (TeamID INTEGER, SeasonID INTEGER, TargetPos INTEGER);
CREATE TABLE Parts_EnginePurchase_MonthlyPayments (TeamID INTEGER, EngineManufacturerID INTEGER, MonthsLeft INTEGER);
CREATE TABLE Races (RaceID INTEGER, SeasonID INTEGER, Day INTEGER, State INTEGER, TrackID INTEGER);
CREATE TABLE Races_Tracks (TrackID INTEGER, Name TEXT);
CREATE TABLE Staff_BasicData (StaffID INTEGER, FirstName TEXT, LastName TEXT);
CREATE TABLE Races_Results (Season INTEGER, RaceID INTEGER, FinishingPos INTEGER, DriverID INTEGER, TeamID INTEGER,
    Laps INTEGER, Time REAL, FastestLap REAL, Points INTEGER, DNF INTEGER, StartingPos INTEGER);
CREATE TABLE Races_SprintResults (SeasonID INTEGER, RaceID INTEGER, FinishingPos INTEGER, DriverID INTEGER,
    TeamID INTEGER, DNF INTEGER, LapCount INTEGER, TimeDeltaFromLead REAL, RaceTime REAL, RaceFormula INTEGER,
    ChampionshipPoints INTEGER);
CREATE TABLE Races_PracticeResults (SeasonID INTEGER, RaceID INTEGER, PracticeSession INTEGER, DriverID INTEGER,
    TeamID INTEGER, BestLapTime REAL, BestLapTyre INTEGER, LapCount INTEGER, RaceFormula INTEGER);
CREATE TABLE Races_QualifyingResults (SeasonID INTEGER, RaceID INTEGER, QualifyingStage INTEGER, SprintShootout INTEGER,
    FinishingPos INTEGER, DriverID INTEGER, TeamID INTEGER, FastestLap REAL, LapCount INTEGER, RaceFormula INTEGER);
CREATE TABLE Races_DriverStandings (SeasonID INTEGER, DriverID INTEGER, Points INTEGER, Position INTEGER, RaceFormula INTEGER);
CREATE TABLE Races_TeamStandings (SeasonID INTEGER, TeamID INTEGER, Points INTEGER, Position INTEGER, RaceFormula INTEGER);
"""


def make_career_db() -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "db.sqlite"
        con = sqlite3.connect(path)
        con.executescript(SCHEMA)
        con.executemany("INSERT INTO Teams VALUES (?, ?, ?, ?)", [
            (1, "Ferrari", "[TeamName_Ferrari]", 1),
            (5, "Alpine", "[TeamName_Alpine]", 1),
            (6, "Williams", "[TeamName_Williams]", 1),
            (32, "Custom", "[STRING_LITERAL:Value=|Lamborghini Racing|]", 1),
            (40, "F2 team", "[TeamName_F2]", 2),
        ])
        con.executemany("INSERT INTO Teams_Colours VALUES (?, ?, ?)",
                        [(1, 1, 0xFFE8002D), (2, 5, 0xFF0093CC), (3, 6, 0xFF64C4FF), (4, 32, 0xFFFFFFFF)])
        con.execute("INSERT INTO Player_State VALUES (45873, 2025)")
        con.execute("INSERT INTO Player VALUES (5, 45340, 526)")  # career began in February 2024
        con.executemany("INSERT INTO Parts_Enum_EngineManufacturers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            (1, "Ferrari", 1, 1, 2, 3, 23_000_000, 5_750_000, 1_725_000, 10),
            (2, "Renault", 5, 10, 11, 12, 20_000_000, 5_000_000, 1_500_000, 10),
        ])
        # Master designs (1-3 Ferrari, 10-12 Renault) and engine copies on each car
        con.executemany("INSERT INTO Parts_Designs (DesignID, TeamID, PartType) VALUES (?, ?, ?)", [
            (1, 1, 0), (2, 1, 1), (3, 1, 2), (10, 5, 0), (11, 5, 1), (12, 5, 2),
            (100, 6, 0), (102, 6, 1), (103, 6, 2),  # Williams runs Ferrari parts, but is recorded as Renault
            (101, 32, 0),  # Lamborghini runs a Ferrari copy, recorded as Ferrari
        ])
        con.executemany("INSERT INTO Parts_EnginePurchase_MonthlyPayments VALUES (?, ?, 3)", [(6, 2), (32, 1)])
        ferrari_engine = [(10, 95), (6, 75), (14, 68)]
        renault_engine = [(10, 80), (6, 100), (14, 73)]
        rows = [(1, s, 0, v) for s, v in ferrari_engine] + [(10, s, 0, v) for s, v in renault_engine]
        rows += [(100, s, 0, v) for s, v in ferrari_engine] + [(101, s, 0, v) for s, v in ferrari_engine]
        rows += [(2, 15, 0, 50), (3, 15, 0, 57), (11, 15, 0, 75), (12, 15, 0, 100)]
        rows += [(102, 15, 0, 50), (103, 15, 0, 57)]
        # Scores as the game has them: power 80 = 0 ... 100 = 1000, fuel 50..100, range 60..80,
        # durability 50..70, except Renault's original ERS and gearbox which use 50..100.
        rule = {10: (80, 100), 6: (50, 100), 14: (60, 80), 15: (50, 70)}
        renault_rule = {11: (50, 100), 12: (50, 100)}
        rows = [(d, s, round((u - lo) / (hi - lo) * 1000, 6), u)
                for d, s, _, u in rows for lo, hi in [renault_rule.get(d) if s == 15 and d in renault_rule
                                                      else rule[s]]]
        con.executemany("INSERT INTO Parts_Designs_StatValues VALUES (?, ?, ?, ?)", rows)
        con.executemany("INSERT INTO Parts_TeamHistory VALUES (2025, ?, ?)", [(1, 1), (5, 2), (6, 2), (32, 1)])
        con.executemany("INSERT INTO Regulations_Enum_Changes VALUES (?, ?, ?, ?, ?, ?)", [
            (1, "PrizeShare", 1, 1, 1, 2),
            (2, "SpendingCap", 139_200_000, 139_200_000, 125_000_000, 175_000_000),
            (3, "EngineLimit", 3, 4, 2, 6),
            (6, "PartDevResourceLimit", 1, 1, 1, 4),
            (7, "PointScheme", 1, 1, 1, 2),
            (9, "FastestLapBonusPoint", 1, 1, 0, 1),
        ])
        con.executemany("INSERT INTO Regulations_NonTechnical_PointSchemes VALUES (?, ?, ?)",
                        [(1, 1, 25), (1, 2, 18), (1, 3, 0), (2, 1, 10), (2, 2, 6), (2, 3, 0)])
        con.executemany("INSERT INTO Regulations_NonTechnical_PartResources VALUES (?, ?, ?, ?)",
                        [(1, 1, 56, 42), (1, 2, 60, 45), (2, 1, 70, 52), (2, 2, 75, 56)])
        con.executemany("INSERT INTO Regulations_Enum_ChangeType VALUES (?, ?)",
                        [(1, "MajorTechnical"), (3, "Sporting")])
        con.executemany("INSERT INTO Regulations_Enum_State VALUES (?, ?)", [(1, "Passed"), (2, "Rejected")])
        con.executemany("INSERT INTO Regulations_ChangeGroups VALUES (?, ?, ?)", [
            (11, 3, "[Regulations_ChageToATRLimit]"),
            (23, 1, "[Regulations_Technical_ChangeGroup_SidePods_Major_02]"),
        ])
        con.executemany("INSERT INTO Regulations_Proposals VALUES (?, ?, ?, ?)",
                        [(4, 1, 45754, 2026), (5, 3, 45845, 2026)])
        con.executemany("INSERT INTO Regulations_Proposals_ChangeGroups VALUES (?, ?, ?)",
                        [(4, 23, 1), (5, 11, 2)])
        con.executemany("INSERT INTO Finance_TeamBalance VALUES (?, ?)",
                        [(1, 6_643_483), (5, -26_645_989), (6, 1_000_000), (32, 2_000_000), (40, 99)])
        con.execute("INSERT INTO Seasons VALUES (2025, 500000000, 556509, 6677, 5563)")
        con.executemany("INSERT INTO Regulations_NonTechnical_PrizeShare VALUES (?, ?, ?)",
                        [(1, 1, 0.6), (1, 2, 0.4), (2, 1, 0.5), (2, 2, 0.5)])
        con.executemany("INSERT INTO Board_Payments VALUES (?, ?)", [(1, 70_000_000), (7, 55_000_000)])
        con.execute("INSERT INTO Board_SeasonObjectives VALUES (5, 2025, 7)")
        con.executemany("INSERT INTO Races VALUES (?, 2025, ?, ?, ?)",
                        [(1, 45800, 2, 1), (2, 45830, 2, 9), (3, 45860, 2, 99), (4, 45900, 0, 14)])
        con.executemany("INSERT INTO Races_Tracks VALUES (?, ?)",
                        [(1, "AlbertPark"), (9, "RedBullRing"), (14, "Monza"), (99, "Newtrack")])
        con.executemany("INSERT INTO Staff_BasicData VALUES (?, ?, ?)", [
            (17, "[StaffName_Forename_Male_Sergio]", "[StaffName_Surname_Perez1]"),
            (30, "[StaffName_Forename_Male_Nyck]", "[StaffName_Surname_deVries]"),
            (552, "[STRING_LITERAL:Value=|Test|]", "[STRING_LITERAL:Value=|Driver|]"),
        ])
        con.executemany("INSERT INTO Races_Results VALUES (2025, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            (1, 1, 17, 1, 58, 4714.513, 81.5, 25, 0, 2), (1, 2, 552, 5, 58, 4719.941, 81.2, 18, 0, 1),
            (1, 3, 30, 6, 57, 4720.0, 0, 15, 0, 3),
            (2, 1, 552, 5, 71, 5000.0, 66.0, 25, 0, 3), (2, 2, 17, 1, 40, 2800.0, 66.5, 0, 1, 1),
            (3, 1, 17, 6, 50, 3600.0, 70.0, 25, 0, 1),  # Perez has moved to Williams; de Vries missed two races
        ])
        con.executemany("INSERT INTO Races_SprintResults VALUES (2025, 2, ?, ?, ?, 0, 24, ?, ?, ?, ?)", [
            (1, 552, 5, 0, 1639.744, 1, 8), (2, 17, 1, 6.1697, 1645.914, 1, 0),
            (1, 30, 40, 0, 1500.0, 2, 10),  # an F2 sprint on the same weekend
        ])
        con.executemany("INSERT INTO Races_PracticeResults VALUES (2025, ?, ?, ?, ?, ?, ?, ?, ?)", [
            (1, 1, 17, 1, 82.0, 1, 20, 1), (1, 1, 552, 5, 81.5, 2, 25, 1), (1, 1, 30, 6, 0, 0, 1, 1),
            (1, 1, 30, 40, 70.0, 2, 9, 2)])  # an F2 session
        con.executemany("INSERT INTO Races_QualifyingResults VALUES (2025, 1, ?, ?, ?, ?, ?, ?, 6, ?)", [
            (1, 0, 1, 17, 1, 80.5, 1), (1, 0, 2, 552, 5, 80.9, 1), (1, 0, 3, 30, 6, 81.0, 1),
            (2, 0, 1, 552, 5, 80.1, 1), (2, 0, 2, 17, 1, 0, 1), (1, 1, 1, 30, 6, 83.0, 1), (1, 0, 1, 30, 40, 75.0, 2)])
        con.executemany("INSERT INTO Races_DriverStandings VALUES (2025, ?, ?, ?, ?)",
                        [(552, 51, 1, 1), (17, 50, 2, 1), (30, 15, 3, 1), (30, 10, 1, 2)])
        con.executemany("INSERT INTO Races_TeamStandings VALUES (2025, ?, ?, ?, ?)",
                        [(5, 51, 1, 1), (6, 40, 2, 1), (1, 25, 3, 1), (40, 10, 1, 2)])
        con.commit()
        con.close()
        return path.read_bytes()


def make_career_save() -> bytes:
    db = make_career_db()
    compressed = zlib.compress(db * 3, 6)
    return b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), len(db), len(db), len(db)) + compressed


def open_db() -> sqlite3.Connection:
    tmp = tempfile.NamedTemporaryFile(suffix=".sqlite", delete=False)
    tmp.write(make_career_db())
    tmp.close()
    return sqlite3.connect(tmp.name)


class QueryTests(unittest.TestCase):
    def setUp(self):
        self.con = open_db()

    def tearDown(self):
        self.con.close()

    def test_summary(self):
        self.assertEqual(queries.summary(self.con),
                         {"season": 2025, "date": date(2025, 8, 4), "team_id": 5, "team": "Alpine", "career": queries.career_id(self.con)})

    def test_custom_team_name_is_read_from_its_loc_key(self):
        self.assertEqual(queries.team_names(self.con)[32], "Lamborghini Racing")

    def test_engines(self):
        data = queries.engines(self.con)
        ferrari, renault = data["manufacturers"]
        self.assertEqual((ferrari["power"], ferrari["ers_durability"], ferrari["gearbox_durability"]), (95, 50, 57))
        self.assertEqual(renault["works_team"], "Alpine")
        self.assertEqual(renault["customers"], ["Williams"])  # the works team isn't its own customer
        self.assertEqual(ferrari["customers"], ["Lamborghini Racing"])
        self.assertEqual(data["mismatches"], [{"team": "Williams", "official": "Renault", "on_car": "Ferrari",
                                               "source": "game", "power": 95}])

    def test_editor_engines_are_named(self):
        self.con.executescript("""
            CREATE TABLE Custom_Engines_List (engineId INTEGER, name TEXT);
            CREATE TABLE Custom_Engines_Stats (engineId INTEGER, designId INTEGER, partStat INTEGER,
                                               unitValue REAL, Value REAL);
            INSERT INTO Custom_Engines_List VALUES (17, 'Audi');
            INSERT INTO Custom_Engines_Stats VALUES (17, 17, 10, 67.2, 0), (17, 17, 6, 57.9, 0),
                                                    (17, 17, 14, 43, 0), (17, 18, 15, 50, 0);
            UPDATE Parts_Designs_StatValues SET UnitValue = 67.2 WHERE DesignID = 101 AND PartStat = 10;
            UPDATE Parts_Designs_StatValues SET UnitValue = 57.9 WHERE DesignID = 101 AND PartStat = 6;
            UPDATE Parts_Designs_StatValues SET UnitValue = 43 WHERE DesignID = 101 AND PartStat = 14;
        """)
        lambo = [m for m in queries.engines(self.con)["mismatches"] if m["team"] == "Lamborghini Racing"]
        self.assertEqual(lambo, [{"team": "Lamborghini Racing", "official": "Ferrari", "on_car": "Audi",
                                  "source": "editor", "power": 67.2}])

    def test_regulations(self):
        data = queries.regulations(self.con)
        rules = {r["key"]: r for r in data["rules"]}
        self.assertEqual(rules["SpendingCap"]["current"], "$139.2M")
        self.assertTrue(rules["EngineLimit"]["changed"])
        self.assertEqual(rules["EngineLimit"]["previous"], "4")
        self.assertEqual(rules["PointScheme"]["current"], "25-18")
        self.assertEqual(rules["FastestLapBonusPoint"]["current"], "Yes")
        self.assertEqual(data["active_resource_table"], 1)
        self.assertEqual(data["resources"][2][0], (1, 70, 52))
        newest = data["proposals"][0]
        self.assertEqual(newest["type"], "Sporting")
        self.assertEqual(newest["options"],
                         [{"name": "Change the wind tunnel / CFD allowance", "state": "Rejected"}])
        self.assertEqual(data["proposals"][1]["options"][0]["name"], "Sidepods (major, option 2)")

    def test_finances(self):
        data = queries.finances(self.con)
        self.assertEqual([b["team"] for b in data["balances"]],
                         ["Ferrari", "Lamborghini Racing", "Williams", "Alpine"])  # F2 team left out
        self.assertTrue(data["balances"][-1]["player"])
        self.assertEqual(data["prize_split"][0]["amount"], 300_000_000)
        self.assertEqual(data["player_target"], 7)

    def test_money_format(self):
        self.assertEqual(queries.money(-26_645_989), "-$26.6M")
        self.assertEqual(queries.money(6_677), "$6,677")
        self.assertEqual(queries.money(500), "$500")


class PanelTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.save_dir = Path(self.tmp.name)
        (self.save_dir / "save12.sav").write_bytes(make_career_save())
        (self.save_dir / "settings.sav").write_bytes(b"GVAS not a career")
        self.original = (self.save_dir / "save12.sav").read_bytes()
        self.client = create_app(self.save_dir, {"save12": "Test save"}).test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def test_save_list(self):
        (self.save_dir / "player.sav").write_bytes(b"GVAS game settings")
        page = self.client.get("/").get_data(as_text=True)
        self.assertIn("save12", page)
        self.assertIn("Test save", page)
        self.assertIn("Alpine", page)
        self.assertNotIn("player", page)  # the game's own settings file is left out
        self.assertIn("couldn't read", page)  # a broken save is listed with the reason, not hidden
        self.assertIn("<strong>settings</strong>", page)

    def test_save_with_an_empty_snapshot_slot(self):
        db = make_career_db()
        compressed = zlib.compress(db * 2, 6)
        data = b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), len(db), len(db), 0) + compressed
        (self.save_dir / "save10.sav").write_bytes(data)
        self.assertIn("save10", self.client.get("/").get_data(as_text=True))
        self.assertEqual(self.client.get("/s/save10/engines").status_code, 200)

    def test_every_page_renders(self):
        for path, expected in (("engines", "Renault"), ("regulations", "Sidepods"), ("money", 'value="-26.645989"')):
            response = self.client.get(f"/s/save12/{path}")
            self.assertEqual(response.status_code, 200, path)
            self.assertIn(expected, response.get_data(as_text=True))

    def test_unknown_save_is_404(self):
        self.assertEqual(self.client.get("/s/nope/engines").status_code, 404)
        self.assertEqual(self.client.get("/s/settings/engines").status_code, 404)

    def test_viewing_never_changes_the_save(self):
        for path in ("/", "/s/save12/engines", "/s/save12/regulations", "/s/save12/money"):
            self.client.get(path)
        self.assertEqual((self.save_dir / "save12.sav").read_bytes(), self.original)
        self.assertEqual(sorted(p.name for p in self.save_dir.iterdir()), ["save12.sav", "settings.sav"])


def stats(con, design_id):
    return sorted(con.execute("SELECT PartStat, Value, UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ?",
                              (design_id,)).fetchall())


class SupplierEditTests(unittest.TestCase):
    def setUp(self):
        self.con = open_db()

    def tearDown(self):
        self.con.close()

    def test_switching_changes_record_payments_and_car_together(self):
        from f1mod.edits import set_supplier
        summary = set_supplier(self.con, 6, 2)  # Williams: Ferrari parts on the car -> Renault
        self.assertEqual(summary[0], "2025 supplier stays Renault")
        self.assertEqual(self.con.execute("SELECT EngineManufacturer FROM Parts_TeamHistory "
                                          "WHERE SeasonID = 2025 AND TeamID = 6").fetchone()[0], 2)
        self.assertEqual(self.con.execute("SELECT EngineManufacturerID FROM Parts_EnginePurchase_MonthlyPayments "
                                          "WHERE TeamID = 6").fetchone()[0], 2)
        self.assertEqual(stats(self.con, 100), stats(self.con, 10))
        self.assertEqual(stats(self.con, 102), stats(self.con, 11))
        self.assertEqual(stats(self.con, 103), stats(self.con, 12))
        self.assertEqual(stats(self.con, 10)[0][0], 6)  # the supplier's own designs are untouched
        self.assertEqual(queries.engines(self.con)["mismatches"], [])

    def test_works_teams_cant_switch(self):
        from f1mod.edits import set_supplier
        with self.assertRaises(ValueError):
            set_supplier(self.con, 5, 1)

    def test_suppliers_page_defaults_to_the_engine_on_the_car(self):
        teams = {t["team"]: t for t in queries.engines(self.con)["teams"]}
        self.assertEqual(teams["Williams"]["on_car_id"], 1)
        self.assertEqual(teams["Williams"]["official_id"], 2)
        self.assertTrue(teams["Alpine"]["works"])
        self.assertFalse(teams["Williams"]["works"])


class DeleteSaveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        self.saves, self.bin = root / "SaveGames", root / "work" / "deleted-saves"
        self.saves.mkdir()
        self.slot = self.saves / "save12.sav"
        self.original = make_career_save()
        for name in ("save12", "save13", "player"):
            (self.saves / f"{name}.sav").write_bytes(self.original)
        self.client = create_app(self.saves, backup_dir=root / "work" / "backups").test_client()
        self.token = self.client.get("/").get_data(as_text=True).split('name="token" value="')[1].split('"')[0]

    def send(self, url, game=False, **form):
        with mock.patch("f1mod.safety.game_running", return_value=game):
            return self.client.post(url, data={"token": self.token, **form}, follow_redirects=True)

    def test_a_deleted_save_can_be_restored_exactly_as_it_was(self):
        os.utime(self.slot, (1_700_000_000, 1_700_000_000))  # the newest save counts as the one being played
        page = self.send("/s/save12/delete").get_data(as_text=True)
        self.assertIn("save12 was deleted", page)
        self.assertNotIn("/s/save12/engines", page)
        self.assertFalse(self.slot.exists())
        self.assertTrue((self.saves / "save13.sav").exists())
        [kept] = self.bin.iterdir()
        self.assertEqual(kept.read_bytes(), self.original)
        self.assertIn("save12 is back", self.send("/bin/restore", name=kept.name).get_data(as_text=True))
        self.assertEqual((self.slot.read_bytes(), self.slot.stat().st_mtime), (self.original, 1_700_000_000))
        self.assertEqual(list(self.bin.iterdir()), [])

    def test_nothing_moves_while_the_game_runs(self):
        self.assertIn("Close the game", self.send("/s/save12/delete", game=True).get_data(as_text=True))
        self.assertTrue(self.slot.exists())
        self.assertFalse(self.bin.exists())

    def test_restoring_never_replaces_another_save(self):
        self.send("/s/save12/delete")
        [kept] = self.bin.iterdir()
        self.slot.write_bytes(b"a new career")
        self.assertIn("another save12", self.send("/bin/restore", name=kept.name).get_data(as_text=True))
        self.assertEqual(self.slot.read_bytes(), b"a new career")
        self.assertTrue(kept.exists())

    def test_only_saves_can_be_moved_and_only_from_the_panel(self):
        self.assertEqual(self.send("/s/player/delete").status_code, 404)  # the game's own settings
        self.assertEqual(self.client.post("/s/save12/delete", data={"token": "wrong"}).status_code, 403)
        self.assertIn("in the bin any more", self.send("/bin/restore", name="../SaveGames/save13.sav").get_data(as_text=True))
        self.assertEqual({p.name for p in self.saves.iterdir()}, {"save12.sav", "save13.sav", "player.sav"})


class SaveButtonTests(unittest.TestCase):
    def setUp(self):
        from f1mod import Save
        self.Save = Save
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.save_dir, self.backups = root / "SaveGames", root / "backups"
        self.save_dir.mkdir()
        self.slot = self.save_dir / "save12.sav"
        self.slot.write_bytes(make_career_save())
        (self.save_dir / "save13.sav").write_bytes(make_career_save())
        self.original = self.slot.read_bytes()
        self.app = create_app(self.save_dir, backup_dir=self.backups, check_game=False)
        self.client = self.app.test_client()
        page = self.client.get("/s/save12/suppliers").get_data(as_text=True)
        self.token = page.split('name="token" value="')[1].split('"')[0]

    def tearDown(self):
        self.tmp.cleanup()

    def test_page_preselects_the_car_engines(self):
        page = self.client.get("/s/save12/suppliers").get_data(as_text=True)
        williams = page.split('name="team-6"')[1].split("</select>")[0]
        self.assertIn('value="1" selected', williams)
        self.assertNotIn('name="team-5"', page)  # works team has no dropdown

    def test_save_writes_the_slot_and_keeps_a_backup(self):
        response = self.client.post("/s/save12/suppliers", data={"token": self.token, "team-6": "1", "team-32": ""},
                                    follow_redirects=True)
        page = response.get_data(as_text=True)
        self.assertIn("Saved to save12", page)
        self.assertIn("2025 supplier: Renault → Ferrari", page)
        self.assertNotEqual(self.slot.read_bytes(), self.original)
        with self.Save.load(self.slot).read() as con:
            self.assertEqual(queries.engines(con)["mismatches"], [])
        backups = list(self.backups.glob("*/save12.sav"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), self.original)
        self.assertEqual(sorted(p.name for p in self.save_dir.iterdir()), ["save12.sav", "save13.sav"])
        self.assertEqual(self.Save.load(self.slot).dbs[1:], self.Save.from_bytes(self.original).dbs[1:])

    def test_nothing_to_change_leaves_the_file_alone(self):
        response = self.client.post("/s/save12/suppliers", data={"token": self.token, "team-6": ""},
                                    follow_redirects=True)
        self.assertIn("Nothing to save", response.get_data(as_text=True))
        self.assertEqual(self.slot.read_bytes(), self.original)
        self.assertFalse(self.backups.exists())

    def test_save_without_the_page_token_is_refused(self):
        response = self.client.post("/s/save12/suppliers", data={"team-6": "1"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.slot.read_bytes(), self.original)

    def test_refuses_while_the_game_runs(self):
        import f1mod.panel as panel
        app = create_app(self.save_dir, backup_dir=self.backups, check_game=True)
        client = app.test_client()
        token = client.get("/s/save12/suppliers").get_data(as_text=True).split('name="token" value="')[1].split('"')[0]
        real = panel.game_running
        panel.game_running = lambda: True
        try:
            page = client.post("/s/save12/suppliers", data={"token": token, "team-6": "1"},
                               follow_redirects=True).get_data(as_text=True)
        finally:
            panel.game_running = real
        self.assertIn("Not saved", page)
        self.assertIn("Close the game", page)
        self.assertEqual(self.slot.read_bytes(), self.original)


class MoneyAndRuleEditTests(unittest.TestCase):
    def setUp(self):
        self.con = open_db()

    def tearDown(self):
        self.con.close()

    def one(self, sql, *args):
        return self.con.execute(sql, args).fetchone()[0]

    def test_rule_within_the_games_range(self):
        from f1mod import edits
        self.assertEqual(edits.set_rule(self.con, "SpendingCap", 150_000_000), ["Cost cap: $139.2M → $150.0M"])
        self.assertEqual(self.one("SELECT CurrentValue FROM Regulations_Enum_Changes WHERE Name = 'SpendingCap'"),
                         150_000_000)
        self.assertEqual(edits.set_rule(self.con, "SpendingCap", 150_000_000), [])
        with self.assertRaises(ValueError):
            edits.set_rule(self.con, "SpendingCap", 200_000_000)
        with self.assertRaises(ValueError):
            edits.set_rule(self.con, "EngineLimit", 7)

    def test_prize_split_must_add_up(self):
        from f1mod import edits
        with self.assertRaises(ValueError):
            edits.set_prize_split(self.con, {1: 0.7})
        self.assertEqual(len(edits.set_prize_split(self.con, {1: 0.5, 2: 0.5})), 2)
        self.assertEqual(self.one("SELECT PrizeShare FROM Regulations_NonTechnical_PrizeShare "
                                  "WHERE DistributionSystem = 1 AND FinishPosition = 1"), 0.5)
        self.assertEqual(self.one("SELECT PrizeShare FROM Regulations_NonTechnical_PrizeShare "
                                  "WHERE DistributionSystem = 2 AND FinishPosition = 1"), 0.5)  # other table untouched

    def test_money_values(self):
        from f1mod import edits
        self.assertEqual(edits.set_season_money(self.con, prize_pool=600_000_000),
                         ["Prize pot 2025: $500.0M → $600.0M"])
        edits.set_board_payment(self.con, 7, 80_000_000)
        edits.set_balance(self.con, 5, 10_000_000)
        self.assertEqual(self.one("SELECT PrizePool FROM Seasons WHERE SeasonID = 2025"), 600_000_000)
        self.assertEqual(self.one("SELECT Budget FROM Board_Payments WHERE SeasonExpectation = 7"), 80_000_000)
        self.assertEqual(self.one("SELECT Balance FROM Finance_TeamBalance WHERE TeamID = 5"), 10_000_000)
        with self.assertRaises(ValueError):
            edits.set_balance(self.con, 5, 50_000_000_000)  # an extra zero or three

    def test_engine_stats_reach_works_and_customer_teams(self):
        from f1mod import edits
        summary = edits.set_engine_stats(self.con, 2, {(0, 10): 90, (1, 15): 65, (0, 6): 100})
        self.assertEqual(summary, ["Power: 80 → 90 (1 customer team too)",
                                   "ERS durability: 60 → 65 (1 customer team too)"])  # fuel was already 100
        unit_value = "SELECT UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = ?"
        self.assertEqual(self.con.execute(unit_value, (10, 10)).fetchone(), (90, 500))   # Renault master
        self.assertEqual(self.con.execute(unit_value, (100, 10)).fetchone(), (90, 500))  # Williams' engine
        # The save calls Renault's ERS 75, but the game goes by its score of 500 and shows 60
        self.assertEqual(self.con.execute(unit_value, (11, 15)).fetchone(), (65, 750))
        self.assertEqual(self.con.execute(unit_value, (102, 15)).fetchone(), (65, 750))  # Williams' ERS
        self.assertEqual(self.con.execute(unit_value, (1, 10)).fetchone()[0], 95)        # Ferrari untouched
        self.assertEqual(self.con.execute(unit_value, (101, 10)).fetchone()[0], 95)      # Ferrari customer too
        with self.assertRaises(ValueError):
            edits.set_engine_stats(self.con, 2, {(0, 10): 120})
        with self.assertRaises(ValueError):  # operational range tops out at 80 (score 1000)
            edits.set_engine_stats(self.con, 2, {(0, 14): 85})
        self.assertEqual(edits.shown_limits(0, 14), (60, 80))

    def test_durability_is_what_the_game_shows(self):
        from f1mod import queries, rnd
        renault = next(m for m in queries.engines(self.con)["manufacturers"] if m["id"] == 2)
        self.assertEqual((renault["ers_durability"], renault["gearbox_durability"]), (60, 70))  # the save says 75 and 100
        now = {m["id"]: m["stats"] for m in rnd.engine_state(self.con)}[2]
        self.assertEqual((now["1-15"], now["2-15"]), (60, 70))
        old = [[{"id": 2, "stats": {**now, "1-15": e, "2-15": g}}] for e, g in ((70, 90), (75, 100))]
        self.assertTrue(rnd.correct_steps(self.con, old))
        self.assertEqual([(s[0]["stats"]["1-15"], s[0]["stats"]["2-15"]) for s in old], [(58, 66), (60, 70)])
        self.assertFalse(rnd.correct_steps(self.con, old))  # only once

    def test_score_rule_matches_the_game(self):
        from f1mod.edits import stat_score
        self.assertEqual(stat_score(0, 10, 90), 500)   # the power edit tested in game
        self.assertEqual(stat_score(0, 6, 75), 500)
        self.assertEqual(stat_score(0, 14, 68), 400)
        self.assertEqual(stat_score(2, 15, 57), 350)

    def test_wind_tunnel_and_cfd(self):
        from f1mod import edits
        edits.set_part_resources(self.con, 2, 1, 80, 60)
        self.assertEqual(self.con.execute("SELECT WindTunnelBlocks, CfdBlocks FROM Regulations_NonTechnical_PartResources "
                                          "WHERE ResourcePackage = 2 AND StandingPos = 1").fetchone(), (80, 60))
        with self.assertRaises(ValueError):
            edits.set_part_resources(self.con, 2, 1, -1, 60)


def form_values(page: str) -> dict:
    """Every input and select on a page, as the browser would submit it untouched."""
    import re
    values = {}
    for tag in re.findall(r"<input[^>]*>", page, re.S):
        name, value = re.search(r'name="([^"]+)"', tag), re.search(r'value="([^"]*)"', tag)
        if not name or not value:
            continue
        if 'type="checkbox"' in tag:
            if re.search(r"\schecked", tag):  # ticked boxes only, all of them
                values.setdefault(name.group(1), []).append(value.group(1))
            continue
        values[name.group(1)] = value.group(1)
    for name, body in re.findall(r'<select name="([^"]+)"[^>]*>(.*?)</select>', page, re.S):
        chosen = re.search(r'<option value="([^"]*)" selected', body)
        values[name] = chosen.group(1) if chosen else ""
    return values


class EditPageTests(unittest.TestCase):
    def setUp(self):
        from f1mod import Save
        self.Save = Save
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.save_dir, self.backups = root / "SaveGames", root / "backups"
        self.save_dir.mkdir()
        self.slot = self.save_dir / "save12.sav"
        self.slot.write_bytes(make_career_save())
        self.original = self.slot.read_bytes()
        self.client = create_app(self.save_dir, backup_dir=self.backups, check_game=False).test_client()

    def tearDown(self):
        self.tmp.cleanup()

    def submit(self, page: str, **changes) -> str:
        values = form_values(self.client.get(f"/s/save12/{page}").get_data(as_text=True))
        values.update(changes)
        return self.client.post(f"/s/save12/{page}", data=values, follow_redirects=True).get_data(as_text=True)

    def read(self, sql):
        with self.Save.load(self.slot).read() as con:
            return con.execute(sql).fetchone()[0]

    def test_unchanged_pages_save_nothing(self):
        for page in ("money", "regulations", "suppliers", "engines", "development"):
            values = form_values(self.client.get(f"/s/save12/{page}").get_data(as_text=True))
            if page == "suppliers":
                values = {k: "" if k.startswith("team-") else v for k, v in values.items()}
            result = self.client.post(f"/s/save12/{page}", data=values, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Nothing to save", result, page)
        self.assertEqual(self.slot.read_bytes(), self.original)

    def test_the_season_report_page(self):
        self.assertIn("starts with your first engine project", self.client.get("/s/save12/report").get_data(as_text=True))
        copy = self.Save.load(self.slot)
        with copy.edit() as con:
            projects.turn_on(con)
            projects.advance(con, 1)
        self.slot.unlink()
        copy.write(self.slot)
        page = self.client.get("/s/save12/report").get_data(as_text=True)
        for text in ("Every engine", "Renault", "Who supplies whom"):
            self.assertIn(text, page)

    def test_selling_an_engine_you_dont_have(self):
        token = form_values(self.client.get("/s/save12/engine").get_data(as_text=True))["token"]
        result = self.client.post("/s/save12/engine/supply", data={"token": token, "team": "7", "years": "3"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("have an engine to sell", result)
        self.assertEqual(self.slot.read_bytes(), self.original)

    def test_your_engine_page_changes_prices(self):
        page = self.client.get("/s/save12/engine").get_data(as_text=True)
        self.assertIn("You already have your own engine: Renault", page)
        values = {**form_values(page), "price-factory": "72.5", "price-partner_share": "40"}
        result = self.client.post("/s/save12/engine/prices", data=values, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Engine factory: $50.0M → $72.5M", result)
        self.assertIn("Part of both that a partner pays: 50% → 40%", result)
        page = self.client.get("/s/save12/engine").get_data(as_text=True)
        self.assertIn("normally $50M", page)
        self.assertIn("Nothing to save", self.client.post("/s/save12/engine/prices", data=form_values(page), follow_redirects=True).get_data(as_text=True))

    def test_your_engine_cant_be_started_by_a_team_that_has_one(self):
        token = form_values(self.client.get("/s/save12/engine").get_data(as_text=True))["token"]
        result = self.client.post("/s/save12/engine/start", data={"token": token, "partner": "", "name": "X"}, follow_redirects=True).get_data(as_text=True)
        self.assertIn("You already have your own engine", result)
        self.assertEqual(self.slot.read_bytes(), self.original)
        self.assertEqual(self.client.post("/s/save12/engine/start", data={"partner": ""}).status_code, 403)

    def test_money_page_saves(self):
        result = self.submit("money", **{"balance-5": "12.5", "prize_pool": "600", "board-7": "80",
                                         "share-1": "50", "share-2": "50"})
        self.assertIn("Saved to save12", result)
        self.assertIn("Balance: -$26.6M → $12.5M", result)
        self.assertEqual(self.read("SELECT Balance FROM Finance_TeamBalance WHERE TeamID = 5"), 12_500_000)
        self.assertEqual(self.read("SELECT PrizePool FROM Seasons WHERE SeasonID = 2025"), 600_000_000)
        self.assertEqual(self.read("SELECT Budget FROM Board_Payments WHERE SeasonExpectation = 7"), 80_000_000)
        self.assertEqual(self.read("SELECT PrizeShare FROM Regulations_NonTechnical_PrizeShare "
                                   "WHERE DistributionSystem = 1 AND FinishPosition = 1"), 0.5)

    def test_bad_prize_split_saves_nothing(self):
        result = self.submit("money", **{"share-1": "70", "balance-5": "12.5"})
        self.assertIn("Not saved", result)
        self.assertIn("100%", result)
        self.assertEqual(self.slot.read_bytes(), self.original)

    def test_regulations_page_saves(self):
        result = self.submit("regulations", **{"rule-SpendingCap": "150", "rule-PointScheme": "2",
                                               "rule-FastestLapBonusPoint": "0", "res-1-1-wt": "70"})
        self.assertIn("Saved to save12", result)
        self.assertEqual(self.read("SELECT CurrentValue FROM Regulations_Enum_Changes WHERE Name = 'SpendingCap'"),
                         150_000_000)
        self.assertEqual(self.read("SELECT CurrentValue FROM Regulations_Enum_Changes WHERE Name = 'PointScheme'"), 2)
        self.assertEqual(self.read("SELECT WindTunnelBlocks FROM Regulations_NonTechnical_PartResources "
                                   "WHERE ResourcePackage = 1 AND StandingPos = 1"), 70)

    def test_rule_outside_the_games_range_saves_nothing(self):
        result = self.submit("regulations", **{"rule-SpendingCap": "300", "res-1-1-wt": "70"})
        self.assertIn("Not saved", result)
        self.assertEqual(self.slot.read_bytes(), self.original)

    def test_engines_page_saves(self):
        page = self.client.get("/s/save12/engines").get_data(as_text=True)
        self.assertIn('Gearbox durability <small class="muted">50 to 70</small>', page)
        self.assertRegex(page, r'min="50" max="70" data-low="50" data-high="70" name="stat-2-2-15"\s+value="70"')  # Renault's is the best there is
        result = self.submit("engines", **{"stat-2-0-10": "90"})
        self.assertIn("Saved to save12", result)
        self.assertIn("Power: 80 → 90 (1 customer team too)", result)
        self.assertEqual(self.read("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = 100 "
                                   "AND PartStat = 10"), 90)  # Williams, a Renault customer
        self.assertEqual(self.read("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = 1 "
                                   "AND PartStat = 10"), 95)  # Ferrari untouched

    def test_development_run_saves_what_the_preview_showed(self):
        self.manual()
        page = self.client.get("/s/save12/development").get_data(as_text=True)
        self.assertIn("3 races finished this season", page)
        values = form_values(page)
        from f1mod import development
        with self.Save.load(self.slot).read() as con:
            preview = development.plan_run(con, int(values["seed"]))
        out = self.client.post("/s/save12/development/run", data={"token": values["token"], "seed": values["seed"]},
                               follow_redirects=True).get_data(as_text=True)
        self.assertIn("Saved to save12", out)
        with self.Save.load(self.slot).read() as con:
            for maker_id, _, masters in development.makers(con):
                for c in next(p for p in preview if p["maker_id"] == maker_id)["changes"]:
                    got = con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ? "
                                      "AND PartStat = ?", (masters[c["part_type"]], c["stat"])).fetchone()[0]
                    self.assertAlmostEqual(got, c["after"])
            self.assertEqual(development.races_since_last_run(con)[0], 0)
        self.assertIn("Run 1", self.client.get("/s/save12/development").get_data(as_text=True))

    def manual(self):
        """Engine projects turned off, which is when development and eras are run from the panel."""
        save = self.Save.load(self.slot)
        with save.edit() as con:
            con.execute("CREATE TABLE IF NOT EXISTS F1Mod_Settings (Key TEXT PRIMARY KEY, Value TEXT)")
            con.execute("INSERT OR REPLACE INTO F1Mod_Settings VALUES ('EngineProjects', '0')")
        self.slot.unlink()  # saves are never overwritten
        save.write(self.slot)

    def test_the_manual_controls_make_way_for_the_rules_calendar(self):
        page = self.client.get("/s/save12/development").get_data(as_text=True)
        self.assertIn("Engine rules by season", page)
        self.assertNotIn("development/run", page)
        self.manual()
        page = self.client.get("/s/save12/development").get_data(as_text=True)
        self.assertNotIn("Engine rules by season", page)
        self.assertIn("development/run", page)

    def test_era_edit_and_reset_from_the_page(self):
        self.manual()
        out = self.submit("development", **{"era-2025": "newregs"})
        self.assertIn("2025: carry on → New regulations", out)
        page = self.client.get("/s/save12/development").get_data(as_text=True)
        self.assertIn("all-new engines", page)
        self.assertNotIn("development/run", page)  # the reset comes first
        values = form_values(page)
        out = self.client.post("/s/save12/development/reset", data={"token": values["token"], "seed": values["seed"]},
                               follow_redirects=True).get_data(as_text=True)
        self.assertIn("All-new engine for the new regulations", out)
        self.assertIn("development/run", self.client.get("/s/save12/development").get_data(as_text=True))

    def test_new_regs_options_from_the_page(self):
        self.manual()
        out = self.submit("development", **{"era-2027": "newregs", "regs-2027-focus": "efficiency",
                                            "regs-2027-favoured": "2", "regs-2027-prepared": ["1"]})
        self.assertIn("2027 new regulations focus: Balanced → Efficiency", out)
        self.assertIn("2027 new regulations favoured: nobody → Renault", out)
        self.assertIn("2027 new regulations prepared early: nobody → Ferrari", out)
        page = self.client.get("/s/save12/development").get_data(as_text=True)
        values = form_values(page)
        self.assertEqual((values["regs-2027-focus"], values["regs-2027-prepared"]), ("efficiency", ["1"]))
        out = self.client.post("/s/save12/development", data=values, follow_redirects=True).get_data(as_text=True)
        self.assertIn("Nothing to save", out)
        # options for a season that isn't new regulations are ignored
        out = self.submit("development", **{"regs-2029-focus": "power"})
        self.assertIn("Nothing to save", out)

    def test_trait_edit_saves(self):
        out = self.submit("development", **{"trait-2-RnD": "10"})
        self.assertIn("R&amp;D strength: 5 → 10", out)
        self.assertEqual(self.read("SELECT RnD FROM F1Mod_EngineTraits WHERE ManufacturerID = 2"), 10)
        out = self.submit("development", **{"trait-2-Risk": "11"})
        self.assertIn("Not saved", out)

    def test_typo_saves_nothing(self):
        result = self.submit("money", **{"prize_pool": "lots"})
        self.assertIn("isn&#39;t a number", result)
        self.assertEqual(self.slot.read_bytes(), self.original)


class DevelopmentModelTests(unittest.TestCase):
    def setUp(self):
        from f1mod import development
        self.dev = development
        self.con = open_db()

    def unit(self, design, stat):
        return self.con.execute("SELECT UnitValue, Value FROM Parts_Designs_StatValues WHERE DesignID = ? "
                                "AND PartStat = ?", (design, stat)).fetchone()

    def test_same_seed_same_result(self):
        self.assertEqual(self.dev.plan_run(self.con, 7), self.dev.plan_run(self.con, 7))

    def test_stats_stay_in_range_and_gains_shrink_near_the_maximum(self):
        same = {"RnD": 8, "Budget": 8, "Consistency": 5, "Risk": 10}
        self.dev.set_traits(self.con, 1, same)
        self.dev.set_traits(self.con, 2, same)
        # Ferrari power 99 (score 950, near the maximum), Renault's 80 (score 0)
        self.con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = 99, Value = 950 WHERE DesignID = 1 "
                         "AND PartStat = 10")
        gains = {"Ferrari": [], "Renault": []}
        for seed in range(300):
            for m in self.dev.plan_run(self.con, seed):
                for c in m["changes"]:
                    low, high = shown_range = self.dev_limits(m["maker_id"], c)
                    self.assertTrue(low - 1e-6 <= c["after"] <= high + 1e-6, (m["name"], c, shown_range))
                    if c["stat"] == 10:
                        gains[m["name"]].append(c["after"] - c["before"])
        average = {k: sum(v) / 300 for k, v in gains.items()}
        self.assertLess(average["Ferrari"], average["Renault"] / 3)

    def dev_limits(self, maker_id, change):
        from f1mod.edits import shown_limits
        return shown_limits(change["part_type"], change["stat"])

    def test_works_first_customers_next_run(self):
        self.dev.set_traits(self.con, 2, {"RnD": 10, "Budget": 10})
        # Williams is recorded as Renault but carries Ferrari parts: catching up copies Renault's exactly
        self.con.execute("UPDATE Parts_Designs_StatValues SET Value = 750 WHERE DesignID = 1 AND PartStat = 10")
        self.con.execute("UPDATE Parts_Designs_StatValues SET Value = 0 WHERE DesignID = 10 AND PartStat = 10")
        self.dev.set_traits(self.con, 2, {"Budget": 1, "RnD": 1})
        self.dev.apply_run(self.con, 0)
        self.assertEqual(self.unit(100, 10), (80, 0))
        self.dev.set_traits(self.con, 2, {"RnD": 10, "Budget": 10})
        self.con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = 80, Value = 0 WHERE DesignID IN (10, 100) "
                         "AND PartStat = 10")
        seed = next(s for s in range(100) if any(c["stat"] == 10 for m in self.dev.plan_run(self.con, s)
                                                 if m["maker_id"] == 2 for c in m["changes"]))
        before = self.unit(100, 10)
        self.dev.apply_run(self.con, seed)
        renault_power = self.unit(10, 10)
        self.assertGreater(renault_power[0], 80)
        # the internal score moves with the shown value: 50 per point of power
        self.assertAlmostEqual(renault_power[1], (renault_power[0] - 80) * 50)
        self.assertEqual(self.unit(100, 10), before)  # Williams (Renault customer) not yet
        self.assertIn({"team": "Williams", "maker": "Renault"}, self.dev.customers_behind(self.con))
        williams = next(t for t in queries.engines(self.con)["teams"] if t["team"] == "Williams")
        self.assertEqual((williams["on_car"], williams["source"]), ("Renault", "waiting"))
        self.assertNotIn("Williams", [m["team"] for m in queries.engines(self.con)["mismatches"]])
        groups = self.dev.apply_run(self.con, seed + 1)
        self.assertEqual(self.unit(100, 10)[0], renault_power[0])  # caught up
        self.assertIn("Williams now has Renault's upgrade from the last run", groups[0]["changes"])

    def test_runs_are_logged(self):
        self.dev.apply_run(self.con, 1)
        self.dev.apply_run(self.con, 2)
        runs = self.dev.history(self.con)
        self.assertEqual([r["run"] for r in runs], [2, 1])
        self.assertEqual({r["maker"] for r in runs[0]["rows"]}, {"Ferrari", "Renault"})

    def test_traits_checked(self):
        with self.assertRaises(ValueError):
            self.dev.set_traits(self.con, 1, {"Risk": 0})
        with self.assertRaises(ValueError):
            self.dev.set_traits(self.con, 99, {"Risk": 5})
        self.assertEqual(self.dev.set_traits(self.con, 1, {"Risk": 5}), [])  # Ferrari's default already


class EraTests(unittest.TestCase):
    def setUp(self):
        from f1mod import development
        self.dev = development
        self.con = open_db()

    def all_changes(self, plan):
        return [c for m in plan for c in m["changes"]]

    def test_default_is_development_and_eras_last_until_the_next(self):
        self.assertEqual(self.dev.current_era(self.con), "development")
        self.assertEqual(self.dev.set_era(self.con, 2027, "freeze"), ["2027: carry on → Engine freeze"])
        self.dev.set_era(self.con, 2030, "newregs")
        eras = {r["season"]: r["era"] for r in self.dev.timeline(self.con)}
        self.assertEqual((eras[2026], eras[2027], eras[2029], eras[2030], eras[2035]),
                         ("development", "freeze", "freeze", "newregs", "newregs"))
        self.assertEqual(self.dev.set_era(self.con, 2027, "freeze"), [])
        self.dev.set_era(self.con, 2027, None)
        self.assertEqual(self.dev.era_for(self.con, 2028), "development")
        with self.assertRaises(ValueError):
            self.dev.set_era(self.con, 2024, "freeze")  # the past
        with self.assertRaises(ValueError):
            self.dev.set_era(self.con, 2026, "chaos")

    def test_freeze_stops_performance_gains_only(self):
        self.dev.set_era(self.con, 2025, "freeze")
        changes = [c for s in range(200) for c in self.all_changes(self.dev.plan_run(self.con, s))]
        self.assertFalse([c for c in changes if c["part_type"] == 0 and c["after"] != c["before"]])
        self.assertTrue([c for c in changes if c["stat"] == 15 and c["after"] > c["before"]])  # reliability fixes

    def test_catch_up_helps_whoever_is_behind(self):
        self.assertEqual(self.dev.catch_up_multiplier(50), 1)     # score behind the best
        self.assertEqual(self.dev.catch_up_multiplier(500), 2.5)
        self.assertEqual(self.dev.catch_up_multiplier(2000), 2.5)

        def renault_power_gain():
            gains = [c["after"] - c["before"] for s in range(300) for m in self.dev.plan_run(self.con, s)
                     if m["name"] == "Renault" for c in m["changes"] if c["stat"] == 10 and not c["note"].startswith("big")]
            return sum(gains)
        normal = renault_power_gain()
        self.dev.set_era(self.con, 2025, "catchup")  # Renault power 80, best is Ferrari 95: 15 behind
        self.assertGreater(renault_power_gain(), normal * 2)

    def test_new_regs_reset_once_and_customers_get_it(self):
        self.assertFalse(self.dev.reset_due(self.con))
        self.dev.set_era(self.con, 2025, "newregs")
        self.assertTrue(self.dev.reset_due(self.con))
        plan = self.dev.plan_reset(self.con, 3)
        self.assertEqual(plan, self.dev.plan_reset(self.con, 3))
        self.dev.apply_reset(self.con, 3)
        self.assertFalse(self.dev.reset_due(self.con))
        with self.assertRaises(ValueError):
            self.dev.apply_reset(self.con, 4)
        unit = "SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ? AND PartStat = 10"
        renault = next(m for m in plan if m["name"] == "Renault")
        new_power = next(c["after"] for c in renault["changes"] if c["stat"] == 10)
        self.assertEqual(self.con.execute(unit, (10,)).fetchone()[0], new_power)
        self.assertEqual(self.con.execute(unit, (100,)).fetchone()[0], new_power)  # Williams, straight away
        scores = [s for (s,) in self.con.execute("SELECT Value FROM Parts_Designs_StatValues")]
        self.assertTrue(all(-1e-6 <= s <= 1000 + 1e-6 for s in scores), scores)

    def reset_spread(self, seeds=200, **options):
        """Average absolute change per stat over many resets with these options."""
        self.dev.set_era(self.con, 2025, "newregs")
        settings = dict(focus="balanced", shake_up="medium", reliability="some", favoured="none", prepared=[])
        settings.update(options)
        self.dev.set_regs_options(self.con, 2025, **settings)
        totals = {}
        for seed in range(seeds):
            for m in self.dev.plan_reset(self.con, seed):
                for c in m["changes"]:
                    key = (m["name"], c["label"])
                    totals[key] = totals.get(key, 0) + (c["after"] - c["before"]) / seeds
        return totals

    def test_regs_options_shape_the_reset(self):
        def change(totals, label):
            return sum(abs(v) for (_, l), v in totals.items() if l == label)

        small, big = self.reset_spread(shake_up="small"), self.reset_spread(shake_up="big")
        # Renault power starts at 80 and Ferrari's at 95: a small shake-up keeps more of that gap
        gap = lambda t: abs((95 + t[("Ferrari", "Power")]) - (80 + t[("Renault", "Power")]))
        self.assertGreater(gap(small), gap(big))
        none, harsh = self.reset_spread(reliability="none"), self.reset_spread(reliability="big")
        self.assertGreater(change(harsh, "ERS durability"), change(none, "ERS durability") + 5)
        neutral = self.reset_spread()
        favoured = self.reset_spread(favoured="2")
        self.assertGreater(favoured[("Renault", "Power")], neutral[("Renault", "Power")] + 1)
        prepared = self.reset_spread(prepared=[1])
        self.assertGreater(prepared[("Ferrari", "Fuel efficiency")], neutral[("Ferrari", "Fuel efficiency")])

    def test_regs_options_checked(self):
        ok = dict(focus="power", shake_up="big", reliability="none", favoured="behind", prepared=[1, 2])
        self.assertEqual(len(self.dev.set_regs_options(self.con, 2026, **ok)), 5)
        self.assertEqual(self.dev.set_regs_options(self.con, 2026, **ok), [])
        self.assertEqual(self.dev.regs_options(self.con, 2026)["prepared"], [1, 2])
        for bad in ({"focus": "speed"}, {"favoured": "99"}, {"prepared": [99]}):
            with self.assertRaises(ValueError):
                self.dev.set_regs_options(self.con, 2026, **{**ok, **bad})

    def test_random_mode_plans_secret_eras_and_keeps_yours(self):
        self.dev.set_era(self.con, 2027, "freeze")
        self.dev.set_random_mode(self.con, True, seed=5)
        rows = self.dev.timeline(self.con)
        self.assertTrue(any(r["secret"] for r in rows))
        self.assertEqual(next(r for r in rows if r["season"] == 2027)["set"], "freeze")
        self.assertIn("newregs", {e for (e,) in self.con.execute("SELECT Era FROM F1Mod_Eras WHERE Hidden = 1")})
        self.assertEqual(self.dev.set_random_mode(self.con, True, seed=6), [])
        self.dev.set_random_mode(self.con, False, seed=0)
        self.assertEqual(self.con.execute("SELECT Season, Era FROM F1Mod_Eras").fetchall(), [(2027, "freeze")])


class ResultsTests(unittest.TestCase):
    def setUp(self):
        from f1mod import results
        self.results = results
        self.con = open_db()
        self.data = results.season_results(self.con)

    def test_standings_use_names_and_leave_out_f2(self):
        self.assertEqual([(d["position"], d["driver"], d["team"], d["points"]) for d in self.data["drivers"]],
                         [(1, "Test Driver", "Alpine", 51), (2, "Sergio Perez", "Williams", 50),
                          (3, "Nyck de Vries", "Williams", 15)])
        self.assertEqual([t["team"] for t in self.data["teams"]], ["Alpine", "Williams", "Ferrari"])

    def test_names_that_run_together(self):
        for key, name in (("Forename_Male_AndreaKimi", "Andrea Kimi"), ("Surname_vanderEijk", "van der Eijk"),
                          ("Surname_MacPherson", "MacPherson"), ("Surname_OWard", "O'Ward"), ("Surname_Perez1", "Perez")):
            self.assertEqual(self.results._person_name(f"[StaffName_{key}]"), name)

    def test_wins_and_podiums(self):
        self.assertEqual([(d["wins"], d["podiums"]) for d in self.data["drivers"]], [(1, 2), (2, 3), (0, 1)])
        # Perez's wins count for the team he drove for at the time
        self.assertEqual({t["team"]: t["wins"] for t in self.data["teams"]}, {"Alpine": 1, "Williams": 1, "Ferrari": 1})

    def test_race_result(self):
        rows = self.results.race_result(self.con, 1)
        self.assertEqual([r["finish"] for r in rows], ["1:18:34.513", "+5.428", "+1 lap"])
        self.assertEqual([r["gained"] for r in rows], [1, -1, 0])
        self.assertEqual([r["best_lap"] for r in rows], ["1:21.500", "1:21.200", ""])
        self.assertEqual([r["fastest_lap"] for r in rows], [False, True, False])
        self.assertEqual(self.results.race_result(self.con, 2)[1]["finish"], "Retired, lap 40")

    def test_sprint_is_f1_only(self):
        rows = self.results.sprint_result(self.con, 2)
        self.assertEqual([(r["driver"], r["finish"]) for r in rows],
                         [("Test Driver", "0:27:19.744"), ("Sergio Perez", "+6.170")])
        self.assertEqual(self.results.sprint_result(self.con, 1), [])

    def test_practice(self):
        rows = self.results.practice_result(self.con, 1, 1)
        self.assertEqual([(r["driver"], r["time"], r["gap"], r["tyre"]) for r in rows], [
            ("Test Driver", "1:21.500", "", "Soft"), ("Sergio Perez", "1:22.000", "+0.500", "Medium"),
            ("Nyck de Vries", "", "", "")])  # no time set: last

    def test_qualifying(self):
        rows = self.results.qualifying_result(self.con, 1)
        self.assertEqual([(r["position"], r["driver"], r["times"]) for r in rows], [
            (1, "Test Driver", ["1:20.900", "1:20.100", ""]), (2, "Sergio Perez", ["1:20.500", "No time", ""]),
            (3, "Nyck de Vries", ["1:21.000", "", ""])])
        self.assertEqual(rows[0]["laps"], 12)
        self.assertEqual(len(self.results.qualifying_result(self.con, 1, sprint=True)), 1)

    def test_fastest_times(self):
        view = lambda session: self.results.season_results(self.con, 1, session=session)["fastest"]
        self.assertEqual(view("practice1"), ["1:21.500"])
        self.assertEqual(view("qualifying"), ["1:20.500", "1:20.100", ""])  # Q1 went to the driver who came second
        self.assertEqual(self.results.fastest_times([{"time": "10:00.000"}, {"time": "9:59.999"}, {"time": ""}]), ["9:59.999"])
        self.assertEqual(self.results.fastest_times([]), [])

    def test_pole_bonus_points_are_explained(self):
        self.assertFalse(self.data["pole_points"])
        self.con.execute("UPDATE Races_DriverStandings SET Points = Points + 3 WHERE DriverID = 17")  # three races
        self.assertTrue(self.results.season_results(self.con)["pole_points"])

    def test_sessions_offered(self):
        data = self.results.season_results(self.con, 1, session="practice1")
        self.assertEqual([k for k, _ in data["sessions"]], ["practice1", "sprint_qualifying", "qualifying", "race"])
        self.assertEqual((data["session"], data["rows"][0]["laps"]), ("practice1", 25))
        self.assertEqual(self.results.season_results(self.con, 2, session="practice1")["session"], "race")  # not held

    def test_earlier_season(self):
        self.con.execute("INSERT INTO Races VALUES (90, 2024, 45400, 2, 1)")
        self.con.execute("INSERT INTO Races_Results VALUES (2024, 90, 1, 30, 6, 50, 3600.0, 70.0, 25, 0, 1)")
        for season in (2023, 2024):
            self.con.execute("INSERT INTO Races_DriverStandings VALUES (?, 30, 25, 1, 1)", (season,))
        data = self.results.season_results(self.con, season=2024)
        self.assertEqual((data["season"], data["seasons"], data["current"]), (2024, [2025, 2024], False))  # not 2023
        self.assertEqual([(d["driver"], d["wins"]) for d in data["drivers"]], [("Nyck de Vries", 1)])
        self.assertEqual(self.results.season_results(self.con, season=2023)["season"], 2025)

    def test_season_grid(self):
        self.assertEqual([r["code"] for r in self.data["races"]], ["AUS", "AUT", "NEW"])  # unknown track: a fallback
        de_vries = self.data["drivers"][2]["cells"]
        self.assertEqual((de_vries[0]["position"], de_vries[1], de_vries[2]), (3, None, None))
        self.assertEqual(self.data["drivers"][0]["cells"][1]["sprint"], 1)
        self.assertTrue(self.data["drivers"][1]["cells"][1]["retired"])

    def test_chosen_race_and_bad_choices(self):
        self.assertEqual(self.data["race"]["id"], 3)  # the latest finished race
        self.assertEqual(self.results.season_results(self.con, 1)["race"]["name"], "Australia")
        self.assertEqual(self.results.season_results(self.con, 4)["race"]["id"], 3)  # not run yet
        self.assertEqual(self.results.season_results(self.con, 999)["race"]["id"], 3)

    def test_times_round_up_cleanly(self):
        self.assertEqual(self.results.lap_time(59.9996), "1:00.000")
        self.assertEqual(self.results.race_time(3599.9996), "1:00:00.000")

    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "save12.sav").write_bytes(make_career_save())
            client = create_app(tmp, check_game=False).test_client()
            page = client.get("/s/save12/results?race=2").get_data(as_text=True)
            self.assertIn("Austria", page)
            self.assertIn("session=sprint#race", page)
            self.assertIn("Retired, lap 40", page)
            self.assertEqual(client.get("/s/save12/results?race=nonsense").status_code, 200)

    def test_before_the_first_race(self):
        self.con.execute("UPDATE Races SET State = 0")
        for table in ("Races_Results", "Races_SprintResults", "Races_DriverStandings", "Races_TeamStandings"):
            self.con.execute(f"DELETE FROM {table}")
        data = self.results.season_results(self.con)
        self.assertEqual((data["races"], data["race"], data["drivers"], data["rows"]), ([], None, [], []))


class HistoryTests(unittest.TestCase):
    def setUp(self):
        from f1mod import history
        self.history = history
        self.con = open_db()
        # The player ran Lamborghini for a few days, then moved to Alpine for the 2024 season
        self.con.executemany("INSERT INTO Player_History VALUES (?, ?, ?)", [(32, 45340, 45343), (5, 45344, None)])
        self.con.executemany("INSERT INTO Races_DriverStandings VALUES (?, ?, ?, ?, ?)", [
            (2024, 30, 43, 1, 1), (2024, 17, 40, 2, 1), (2023, 17, 90, 1, 1), (2023, 552, 80, 2, 1),
            (2022, 30, 10, 1, 2)])  # F2 only: not an F1 season
        self.con.executemany("INSERT INTO Races_TeamStandings VALUES (?, ?, ?, ?, ?)",
                             [(2024, 6, 43, 1, 1), (2024, 5, 40, 2, 1), (2023, 1, 90, 1, 1)])
        self.con.executemany("INSERT INTO Parts_TeamHistory VALUES (2024, ?, ?)", [(6, 1), (5, 2)])
        self.con.executemany("INSERT INTO Races_Results VALUES (?, ?, ?, ?, ?, 50, 3600.0, 70.0, ?, 0, 1)", [
            (2024, 90, 1, 30, 6, 25), (2024, 90, 2, 17, 5, 18), (2024, 91, 2, 30, 6, 18), (2024, 91, 1, 17, 5, 22),
            (2023, 80, 1, 17, 1, 25)])
        self.con.executemany("INSERT INTO Staff_Driver_RaceRecordBeforeGameStart VALUES (?, ?, ?, ?, ?, ?, ?)",
                             [(17, 1, 0, 6, 35, 3, 11), (30, 2, 1, 11, 30, 5, 9)])
        self.con.executemany("INSERT INTO Staff_Driver_RaceRecordSinceGameStart VALUES (?, ?, ?, ?, ?, ?, ?)",
                             [(17, 1, 0, 3, 5, 1, None), (30, 1, 1, 1, 3, 0, 0)])
        self.con.execute("INSERT INTO Teams_RaceRecordBeforeGameStart VALUES (6, 9, 114, 313, 128, 133)")
        self.con.execute("INSERT INTO Teams_RaceRecordSinceGameStart VALUES (6, 1, 2, 3, 0, 0)")
        self.con.executemany("INSERT INTO Staff_GameData VALUES (?, ?)", [(17, 0), (30, 0), (552, 0), (50, 2)])
        self.con.executemany("INSERT INTO Staff_Contracts VALUES (?, ?, ?, ?)", [
            (30, 0, 6, 1), (552, 0, 5, 3), (552, 3, 5, 1),  # a reserve who has signed for a race seat next year
            (50, 0, 5, 1)])  # a race engineer
        self.data = self.history.career_history(self.con)

    def test_only_finished_f1_seasons_newest_first(self):
        self.assertEqual([s["season"] for s in self.data["seasons"]], [2024, 2023])

    def test_champions_and_engines(self):
        season = self.data["seasons"][0]
        self.assertEqual([(d["driver"], d["team"], d["wins"], d["podiums"]) for d in season["drivers"]],
                         [("Nyck de Vries", "Williams", 1, 2), ("Sergio Perez", "Alpine", 1, 2)])
        self.assertEqual([(t["team"], t["engine"]) for t in season["teams"]], [("Williams", "Ferrari"), ("Alpine", "Renault")])

    def test_your_finish(self):
        self.assertEqual(self.data["seasons"][0]["you"]["position"], 2)  # Alpine, not the team left in February
        self.assertIsNone(self.data["seasons"][1]["you"])  # before the career

    def test_player_changing_teams(self):
        self.con.execute("UPDATE Player_History SET EndDay = 45658 WHERE TeamID = 5")  # leaves on 1 January 2025
        self.con.execute("INSERT INTO Player_History VALUES (6, 45658, NULL)")
        self.assertEqual([self.history.player_team(self.con, s) for s in (2023, 2024, 2025)], [None, 5, 6])

    def test_seasons_before_the_career_dont_count_wins(self):
        season = self.history.career_history(self.con, 2023)["chosen"]
        self.assertEqual((season["season"], season["complete"], season["drivers"][0]["wins"]), (2023, False, None))
        self.assertEqual(season["drivers"][1]["team"], "–")       # no result left to tell their team
        self.assertEqual(season["teams"][0]["engine"], "–")       # no supplier recorded that year

    def test_records_add_before_and_since(self):
        from f1mod import stats
        found = stats.records(self.con, by="titles")["rows"]
        drivers = {d["name"]: d for d in found}
        self.assertEqual(found[0]["name"], "Nyck de Vries")
        self.assertEqual((drivers["Sergio Perez"]["wins"], drivers["Sergio Perez"]["fastest_laps"]), (9, 11))
        self.assertEqual(drivers["Nyck de Vries"]["wins"], 1)  # his F2 wins aren't mixed in
        teams = stats.records(self.con, by="titles", teams=True)["rows"]
        self.assertEqual((teams[0]["name"], teams[0]["titles"], teams[0]["wins"]), ("Williams", 10, 116))
        self.assertEqual(len(teams), 4)  # teams without records are still listed

    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "save12.sav").write_bytes(make_career_save())
            client = create_app(tmp, check_game=False).test_client()
            page = client.get("/s/save12/history").get_data(as_text=True)  # a first season: nothing finished yet
            self.assertIn("no finished seasons yet", page)
            self.assertIn("All-time records", page)
            for page in ("records", "records?by=titles&who=teams", "records?season=2025", "analysis", "analysis?season=all", "teammates", "teammates?a=nonsense&season=1", "ratings", "ratings?season=all&driver=17"):
                self.assertEqual(client.get(f"/s/save12/{page}").status_code, 200, page)
            self.assertEqual(client.get("/s/save12/history?season=nonsense").status_code, 200)


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        from f1mod import archive, results
        self.results = results
        self.tmp = tempfile.TemporaryDirectory()
        self.archive = archive.Archive(Path(self.tmp.name) / "results.sqlite")
        self.con = open_db()
        # A finished 2024 season, so the career was already in its second year when first recorded
        self.con.execute("INSERT INTO Races VALUES (90, 2024, 45400, 2, 1)")
        self.con.execute("INSERT INTO Races_Results VALUES (2024, 90, 1, 30, 6, 50, 3600.0, 70.0, 25, 0, 1)")
        self.con.execute("INSERT INTO Races_DriverStandings VALUES (2024, 30, 25, 1, 1)")

    def tearDown(self):
        self.con.close()
        self.tmp.cleanup()

    def view(self, slot="save12", con=None, **chosen):
        return self.results.season_results(con or self.con, kept=self.archive.shelf(slot), **chosen)

    def next_season(self, con, year=2026):
        """What the game does at the end of a season."""
        con.execute("UPDATE Player_State SET CurrentSeason = ?, Day = ?", (year, 46023 + 365 * (year - 2026)))
        con.execute("DELETE FROM Races_PracticeResults")
        con.execute("DELETE FROM Races_QualifyingResults")

    def forget_2025(self, con):
        """What the game does once a season is five years old."""
        for table, column in (("Races", "SeasonID"), ("Races_Results", "Season"), ("Races_SprintResults", "SeasonID"),
                              ("Races_DriverStandings", "SeasonID"), ("Races_TeamStandings", "SeasonID")):
            con.execute(f"DELETE FROM {table} WHERE {column} <= 2025")

    def test_recording_starts_with_the_season_the_save_is_in(self):
        self.archive.capture("save12", self.con)
        shelf = self.archive.shelf("save12")
        self.assertEqual((shelf.start(), list(shelf.seasons())), (2025, [2025]))
        self.assertEqual([w["id"] for w in shelf.weekends(2025)], [1, 2, 3])
        self.assertEqual(shelf.weekends(2024), [])

    def test_sessions_survive_the_end_of_the_season(self):
        self.archive.capture("save12", self.con)
        self.next_season(self.con)
        self.assertNotIn("practice1", dict(self.results.season_results(self.con, 1, 2025)["sessions"]))
        self.archive.capture("save12", self.con)  # recording again must not lose them
        data = self.view(race_id=1, season=2025, session="qualifying")
        self.assertEqual((data["session"], data["rows"][0]["driver"]), ("qualifying", "Test Driver"))

    def test_whole_seasons_survive_being_deleted(self):
        before = self.view(race_id=2, session="sprint")
        self.archive.capture("save12", self.con)
        self.next_season(self.con)
        self.archive.capture("save12", self.con)
        self.forget_2025(self.con)
        self.assertEqual(self.results.season_results(self.con)["seasons"], [2026])
        after = self.view(race_id=2, season=2025, session="sprint")
        for key in ("drivers", "teams", "rows", "race", "total_races", "player_team"):
            if key == "race":
                self.assertEqual(after[key]["date"], before[key]["date"])
            else:
                self.assertEqual(after[key], before[key], key)

    def test_history_page_keeps_deleted_seasons(self):
        from f1mod import history
        self.archive.capture("save12", self.con)
        self.next_season(self.con)
        self.archive.capture("save12", self.con)
        self.forget_2025(self.con)
        kept = {s: d["history"] for s, d in self.archive.shelf("save12").seasons().items()}
        season = history.career_history(self.con, 2025, kept)["chosen"]
        self.assertEqual((season["season"], season["drivers"][0]["driver"], season["teams"][0]["engine"]),
                         (2025, "Test Driver", "Renault"))

    def test_a_race_run_again_replaces_the_old_result(self):
        self.archive.capture("save12", self.con)
        self.con.execute("UPDATE Races_Results SET FinishingPos = 3 - FinishingPos WHERE RaceID = 1 AND FinishingPos < 3")
        self.con.execute("DELETE FROM Races_PracticeResults")
        self.assertNotIn("practice1", dict(self.view(race_id=1)["sessions"]))  # that session led to a different race
        self.archive.capture("save12", self.con)
        race = self.archive.shelf("save12").weekends(2025)[0]["sessions"]["race"]
        self.assertEqual(race[0]["driver"], "Test Driver")

    def test_loading_an_earlier_save_forgets_what_has_not_happened(self):
        self.archive.capture("save12", self.con)
        self.con.execute("UPDATE Player_State SET Day = 45835")
        self.con.execute("UPDATE Races SET State = 0 WHERE RaceID = 3")
        self.con.execute("DELETE FROM Races_Results WHERE RaceID = 3")
        self.archive.capture("save12", self.con)
        self.assertEqual([w["id"] for w in self.archive.shelf("save12").weekends(2025)], [1, 2])

    def new_career(self, seed=900):
        """A career on its first day: February 2024, before any race."""
        con = open_db()
        con.execute("UPDATE Player SET UniqueSeed = ?", (seed,))
        con.execute("UPDATE Player_State SET Day = 45340, CurrentSeason = 2024")
        for table in ("Races_Results", "Races_SprintResults", "Races_PracticeResults", "Races_QualifyingResults",
                      "Races_DriverStandings", "Races_TeamStandings", "Races"):
            con.execute(f"DELETE FROM {table}")
        con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = 70, Value = -500 WHERE DesignID = 10 AND PartStat = 10")
        self.addCleanup(con.close)
        return con

    def power(self, slot):
        return [s["makers"][1]["stats"]["0-10"] for s in self.archive.shelf(slot).engines()]

    def test_a_new_career_over_an_old_slot_starts_clean(self):
        self.archive.capture("autosave", self.con)
        new = self.new_career()
        self.archive.capture("autosave", new)
        shelf = self.archive.shelf("autosave")
        self.assertEqual((shelf.start(), shelf.weekends(2025), list(shelf.seasons())), (2024, [], [2024]))
        self.assertEqual(self.power("autosave"), [70])
        # Two new careers with no races yet: only the game's seed tells them apart
        newer = self.new_career(seed=901)
        newer.execute("UPDATE Parts_Designs_StatValues SET UnitValue = 60, Value = -1000 WHERE DesignID = 10 AND PartStat = 10")
        self.archive.capture("autosave", newer)
        self.assertEqual(self.power("autosave"), [60])
        # Back to the first career: everything it had is still there, and nothing from the others
        self.archive.capture("autosave", self.con)
        self.assertEqual((shelf.start(), [w["id"] for w in shelf.weekends(2025)]), (2025, [1, 2, 3]))
        self.assertEqual((self.power("autosave"), list(shelf.seasons())), ([80], [2025]))

    def test_a_new_career_saved_by_name_brings_what_the_autosave_recorded(self):
        new = self.new_career()
        self.archive.capture("autosave", new)
        new.execute("UPDATE Parts_Designs_StatValues SET UnitValue = 75, Value = -250 WHERE DesignID = 10 AND PartStat = 10")
        self.archive.capture("save1", new)
        self.assertEqual(self.power("save1"), [70, 75])

    def test_running_the_only_race_again_keeps_everything_else(self):
        new = self.new_career()
        self.archive.capture("save1", new)
        new.execute("UPDATE Player_State SET Day = 45370")
        new.execute("INSERT INTO Races VALUES (90, 2024, 45360, 2, 1)")
        new.execute("INSERT INTO Races_Results VALUES (2024, 90, 1, 30, 6, 50, 3600.0, 70.0, 25, 0, 1)")
        new.execute("UPDATE Parts_Designs_StatValues SET UnitValue = 75, Value = -250 WHERE DesignID = 10 AND PartStat = 10")
        self.archive.capture("save1", new)
        new.execute("UPDATE Races_Results SET DriverID = 17")
        self.archive.capture("save1", new)
        self.assertEqual(self.power("save1"), [70, 75])
        self.assertEqual([w["sessions"]["race"][0]["driver_id"] for w in self.archive.shelf("save1").weekends(2024)], [17])

    def test_results_files_from_before_careers_were_noted(self):
        self.archive.capture("save12", self.con)
        with self.archive._open() as db:
            db.execute("ALTER TABLE Slots DROP COLUMN Career")
        self.archive.capture("save12", self.con)
        self.assertEqual(len(self.archive.shelf("save12").weekends(2025)), 3)
        self.archive.capture("save12", self.new_career())
        self.assertEqual(self.archive.shelf("save12").weekends(2025), [])

    def test_a_different_career_in_the_same_slot(self):
        self.archive.capture("save12", self.con)
        other = open_db()
        other.execute("UPDATE Races_Results SET DriverID = 1000 + DriverID")
        self.archive.capture("save12", other)
        self.archive.capture("save12", self.con)  # and back again: nothing was lost or mixed up
        self.assertEqual(self.archive.shelf("save12").weekends(2025)[0]["sessions"]["race"][0]["driver"], "Sergio Perez")
        other.close()

    def test_saving_a_career_into_a_new_slot_brings_its_records(self):
        self.archive.capture("save12", self.con)
        self.next_season(self.con)
        self.archive.capture("save14", self.con)
        shelf = self.archive.shelf("save14")
        self.assertEqual((shelf.start(), sorted(shelf.seasons())), (2025, [2025, 2026]))
        self.assertIn("practice1", shelf.weekends(2025)[0]["sessions"])

    def test_backups_one_a_day_and_one_a_month(self):
        from datetime import timedelta
        a = self.archive
        a.backup_dir = Path(self.tmp.name) / "backups"
        self.assertFalse(a.backup())  # nothing recorded yet
        stamp = 1_700_000_000
        for n in range(45):  # 1 October to 14 November
            a.capture("save12", self.con)
            stamp += 100
            os.utime(a.path, (stamp, stamp))
            self.assertTrue(a.backup(date(2026, 10, 1) + timedelta(days=n)))
        self.assertFalse(a.backup(date(2026, 11, 14)))  # unchanged since
        self.assertEqual([p.stem[8:] for p in a.backups()],
                         ["2026-10-31"] + [f"2026-11-{d:02d}" for d in range(8, 15)])

    def test_a_lost_or_damaged_file_comes_back(self):
        a = self.archive
        a.backup_dir = Path(self.tmp.name) / "backups"
        self.assertIsNone(a.restore_if_needed())  # first ever start
        a.capture("save12", self.con)
        a.backup(date(2026, 12, 1))
        self.assertIsNone(a.restore_if_needed())  # nothing wrong
        a.path.unlink()
        self.assertIn("missing", a.restore_if_needed())
        self.assertEqual(len(a.shelf("save12").weekends(2025)), 3)
        a.path.write_bytes(b"SQLite format 3\0" + bytes(5000))
        self.assertFalse(a.backup(date(2026, 12, 1)))  # never copies damage over a good backup
        self.assertIn("damaged", a.restore_if_needed())
        self.assertEqual(len(a.shelf("save12").weekends(2025)), 3)
        self.assertEqual(len(list(a.path.parent.glob("*-damaged-*"))), 1)

    def test_an_emptied_file_does_not_replace_good_backups(self):
        a = self.archive
        a.backup_dir = Path(self.tmp.name) / "backups"
        a.capture("save12", self.con)
        def backup(day):  # times set by hand: real ones can be equal when changes are this quick
            os.utime(a.path, (1_700_000_000 + day * 100,) * 2)
            return a.backup(date(2026, 12, day))
        self.assertTrue(all([backup(day) for day in range(1, 8)]))
        a.path.unlink()
        a.capture("save1", self.new_career())  # deleted while the panel is open: it's back before anything is added
        self.assertEqual(len(a.shelf("save12").weekends(2025)), 3)
        with a._open() as db:
            db.execute("DELETE FROM Weekends")
        self.assertFalse(a.backup(date(2026, 12, 7)))
        self.assertTrue(all([backup(day) for day in range(8, 20)]))
        self.assertEqual(len(a.backups()), 19)  # nothing thrown away

    def test_pages_and_watching_the_folder(self):
        import threading
        from f1mod.archive import watch
        with tempfile.TemporaryDirectory() as tmp:
            save, broken = Path(tmp) / "save12.sav", Path(tmp) / "save3.sav"
            save.write_bytes(make_career_save())
            before = save.read_bytes()
            self.assertFalse(self.archive.capture_file(save, settle=60))  # may still be being written
            self.assertTrue(self.archive.capture_file(save))
            self.assertFalse(self.archive.capture_file(save))             # unchanged since
            broken.write_bytes(b"half a file")
            stop = threading.Event()
            stop.wait = lambda _: stop.set()  # one round only
            watch(self.archive, Path(tmp), set(), stop)
            client = create_app(tmp, check_game=False, archive=self.archive).test_client()
            page = client.get("/s/save12/results?race=1&session=practice1").get_data(as_text=True)
            self.assertIn("1:21.500", page)
            self.assertIn("from 2025 on is kept for good", page)
            self.assertEqual(page.count('title="Fastest lap of the session"'), 1)
            page_q = client.get("/s/save12/results?race=1&session=qualifying").get_data(as_text=True)
            self.assertIn('title="Fastest in Q1">1:20.500<', page_q)
            self.assertNotIn("Fastest in Q3", page_q)  # nobody set a time there
            self.assertIn("kept for good", client.get("/s/save12/history").get_data(as_text=True) + page)
            self.assertEqual(save.read_bytes(), before)


class PeopleTests(unittest.TestCase):
    """Players' team is 5 (Alpine), the day is 4 August 2025."""

    def setUp(self):
        from f1mod import people
        self.people = people
        self.con = open_db()
        self.add_people(self.con)

    def tearDown(self):
        self.con.close()

    @staticmethod
    def add_people(con):
        con.executescript("""
            DROP TABLE Staff_BasicData; DROP TABLE Staff_GameData; DROP TABLE Staff_Contracts;
            CREATE TABLE Staff_BasicData (StaffID INTEGER, FirstName TEXT, LastName TEXT, DOB INTEGER, CountryID INTEGER);
            CREATE TABLE Staff_GameData (StaffID INTEGER, StaffType INTEGER, Retired INTEGER);
            CREATE TABLE Staff_Contracts (StaffID INTEGER, ContractType INTEGER, TeamID INTEGER, PosInTeam INTEGER,
                StartDay INTEGER, EndSeason INTEGER, Salary INTEGER, StartingBonus INTEGER, RaceBonus INTEGER,
                RaceBonusTargetPos INTEGER, BreakoutClause REAL);
            CREATE TABLE Staff_DriverData (StaffID INTEGER, Improvability INTEGER, Aggression INTEGER, Marketability INTEGER,
                TargetMarketability INTEGER DEFAULT 90, MarketabilityProgress INTEGER DEFAULT 7);
            CREATE TABLE Scouting_Staff_PerformanceStats (StaffID INTEGER, StatID INTEGER, Val INTEGER, TeamID INTEGER);
            CREATE TABLE Scouting_Staff_CommonData (StaffID INTEGER, AnnualSalary INTEGER, TeamID INTEGER);
            CREATE TABLE Scouting_Staff_Bonuses (StaffID INTEGER, RaceBonus INTEGER, RaceBonusTargetPos INTEGER);
            CREATE TABLE Staff_PerformanceStats (StaffID INTEGER, StatID INTEGER, Val INTEGER, Max INTEGER);
            CREATE TABLE Countries (CountryID INTEGER, EnumName TEXT);
            INSERT INTO Countries VALUES (1, 'NewZealand');
            INSERT INTO Teams VALUES (20, 'Junior Team', '', 2);""")
        # Verstappen's official skills: his official overall is 92, although 91.75 is the exact number
        best = {2: 96, 3: 96, 9: 89, 4: 90, 5: 89, 6: 89, 7: 92, 8: 98, 10: 86}
        people = [(1, 0, "Quick", 0, best), (2, 0, "Mine", 0, dict.fromkeys(best, 80)), (3, 0, "Junior", 0, dict.fromkeys(best, 60)),
                  (4, 0, "Free", 0, dict.fromkeys(best, 70)), (5, 0, "Retired", 1, dict.fromkeys(best, 99)),
                  (6, 2, "Engineer", 0, {13: 80, 25: 70, 43: 61}), (7, 0, "Unrated", 0, {2: 50})]
        for staff, job, name, retired, skills in people:
            con.execute("INSERT INTO Staff_BasicData VALUES (?, 'Test', ?, 36375, 1)", (staff, name))  # born 3 August 1999
            con.execute("INSERT INTO Staff_GameData VALUES (?, ?, ?)", (staff, job, retired))
            con.executemany("INSERT INTO Staff_PerformanceStats VALUES (?, ?, ?, 100)", [(staff, k, v) for k, v in skills.items()])
            if job == 0:
                con.execute("INSERT INTO Staff_DriverData (StaffID, Improvability, Aggression, Marketability) VALUES (?, 40, 50, 60)", (staff,))
        con.executemany("INSERT INTO Staff_Contracts VALUES (?, ?, ?, ?, 45658, ?, ?, 1000, ?, ?, 1.5)", [
            (1, 0, 1, 1, 2025, 50_000_000, 200_000, 3), (1, 3, 5, 2, 2028, 60_000_000, 0, 1),
            (2, 0, 5, 1, 2027, 5_000_000, 0, 1), (3, 0, 20, 2, 2025, 90_000, 0, 1), (3, 0, 5, 3, 2025, 100_000, 0, 1),
            (6, 0, 5, 2, 2025, 900_000, 0, 1)])

    def test_overall_rating_matches_the_game(self):
        verstappen = next(p for p in self.people.everyone(self.con) if p["id"] == 1)
        self.assertEqual((verstappen["exact"], verstappen["rating"]), (91.75, 92))
        self.assertEqual(self.people._shown(88.5), 89)
        self.assertEqual(sum(self.people.OVERALL_WEIGHTS.values()), 5)

    def test_who_is_listed(self):
        data = self.people.overview(self.con)
        self.assertEqual([p["name"] for p in data["drivers"]], ["Test Quick", "Test Mine"])
        group = lambda g: [p["name"] for p in self.people.overview(self.con, group=g)["drivers"]]
        self.assertEqual((group("reserve"), group("free"), group("junior")), (["Test Junior"], ["Test Free"], []))
        self.assertEqual([p["name"] for p in self.people.overview(self.con, "staff", job=2)["staff"]], ["Test Engineer"])
        self.assertNotIn("Test Retired", [p["name"] for p in data["choices"]])

    def test_age_country_and_second_seat(self):
        junior = next(p for p in self.people.everyone(self.con) if p["id"] == 3)
        self.assertEqual((junior["age"], junior["country"], junior["contract"]["team_id"], junior["also"]),
                         (26, "New Zealand", 5, "Junior Team"))  # the F1 deal comes first
        self.con.execute("UPDATE Player_State SET Day = 45871")  # the day before their birthday
        self.assertEqual(self.people.everyone(self.con)[0]["age"], 25)

    def test_contracts(self):
        data = self.people.overview(self.con, "contracts")
        self.assertEqual([p["name"] for p in data["ending"]], ["Test Quick", "Test Engineer"])  # affiliates aren't listed here
        self.assertEqual(data["ending"][0]["next"]["team_id"], 5)
        self.assertEqual(data["payroll"], 56_000_000)
        mine = self.people.overview(self.con, "contracts", team=5)
        self.assertEqual([(p["name"], p["role"]) for p in mine["contracts"]],
                         [("Test Engineer", "Race engineer 2"), ("Test Junior", "Reserve or affiliate"), ("Test Mine", "Driver 1")])

    def test_compare(self):
        names = lambda **k: tuple(self.people.overview(self.con, **k)[x]["name"] for x in "ab")
        self.assertEqual(names(), ("Test Mine", "Test Quick"))
        self.assertEqual(names(a=3, b=4), ("Test Junior", "Test Free"))
        self.assertEqual(names(a=1, b=1), ("Test Quick", "Test Mine"))  # never against themselves
        self.assertEqual(names(a=999, b=5), ("Test Mine", "Test Quick"))

    def ratings(self):
        return set(self.con.execute("SELECT StaffID, StatID, Val FROM Staff_PerformanceStats"))

    def test_editing_a_driver(self):
        self.con.executemany("INSERT INTO Scouting_Staff_PerformanceStats VALUES (?, 2, 70, 5)", [(2,), (3,)])
        before = self.ratings()
        lines = self.people.set_ratings(self.con, 2, {2: 100, 3: 80}, {"marketability": 75, "growth": 40})
        self.assertEqual(lines, ["Cornering: 80 → 100", "Overall: 80 → 84", "Marketability: 60 → 75",
                                 "The scout report on them was updated to match"])
        self.assertEqual(before ^ self.ratings(), {(2, 2, 80), (2, 2, 100)})  # nothing else moved
        self.assertEqual(self.con.execute("SELECT StaffID, Val FROM Scouting_Staff_PerformanceStats").fetchall(), [(2, 100), (3, 70)])
        self.assertEqual(self.con.execute("SELECT Marketability, TargetMarketability, MarketabilityProgress, Improvability "
                                          "FROM Staff_DriverData WHERE StaffID = 2").fetchone(), (75, 75, 0, 40))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM Staff_DriverData WHERE TargetMarketability = 90").fetchone()[0], 5)

    def test_editing_staff(self):
        self.assertEqual(self.people.set_ratings(self.con, 6, {43: 91}), ["Composure: 61 → 91", "Average: 70 → 80"])
        self.assertEqual(self.people.set_ratings(self.con, 6, {43: 91}), [])

    def contract_rows(self):
        return self.con.execute("SELECT StaffID, ContractType, TeamID, EndSeason, Salary, RaceBonus, RaceBonusTargetPos "
                                "FROM Staff_Contracts ORDER BY 1, 2, 3").fetchall()

    def test_editing_a_contract(self):
        self.con.executemany("INSERT INTO Scouting_Staff_CommonData VALUES (?, 1, ?)", [(2, 1), (2, 5), (1, 5)])
        self.con.execute("INSERT INTO Scouting_Staff_Bonuses VALUES (2, 1, 1)")
        before = self.contract_rows()
        lines = self.people.set_contract(self.con, 2, end=2029, salary=6_000_000, race_bonus=250_000, bonus_place=10)
        self.assertEqual(lines, ["Ends after season: 2027 → 2029", "Salary a year: $5,000,000 → $6,000,000",
                                 "Race bonus: $0 → $250,000", "Race bonus place: P1 → P10",
                                 "The scout report on them was updated to match"])
        self.assertEqual([r for r in self.contract_rows() if r not in before], [(2, 0, 5, 2029, 6_000_000, 250_000, 10)])
        self.assertEqual(self.con.execute("SELECT * FROM Scouting_Staff_CommonData").fetchall(), [(2, 6_000_000, 1), (2, 6_000_000, 5), (1, 1, 5)])
        self.assertEqual(self.con.execute("SELECT * FROM Scouting_Staff_Bonuses").fetchall(), [(2, 250_000, 10)])

    def test_only_the_f1_contract_changes(self):
        self.people.set_contract(self.con, 3, salary=700_000)  # they also have an F2 seat
        self.assertEqual([r[4] for r in self.contract_rows() if r[0] == 3], [700_000, 90_000])

    def test_bad_contracts_change_nothing(self):
        before = self.contract_rows()
        for who, terms in [(2, {"salary": 6_000_000, "end": 2024}), (2, {"end": 2031}), (2, {"salary": -1}), (2, {"salary": 100_000_001}),
                           (2, {"salary": 5.5}), (2, {"bonus_place": 23}), (2, {"bonus_place": 0}), (4, {"salary": 1}), (5, {"salary": 1}),
                           (3, {"race_bonus": 5}), (6, {"race_bonus": 5}), (2, {"TeamID": 1}),
                           (1, {"salary": 1, "end": 2027})]:  # already signed for next season
            with self.assertRaises(ValueError, msg=(who, terms)):
                self.people.set_contract(self.con, who, **terms)
        self.assertEqual(self.contract_rows(), before)
        self.assertEqual(self.people.set_contract(self.con, 1, end=2025, salary=50_000_000), [])

    def test_bad_ratings_change_nothing(self):
        before = self.ratings()
        for who, skills, extras in [(2, {2: 90, 3: 101}, {}), (2, {2: 0}, {}), (2, {2: 80.5}, {}), (2, {13: 80}, {}), (5, {2: 80}, {}),
                                    (99, {2: 80}, {}), (6, {}, {"growth": 50}), (2, {2: 90}, {"growth": -1}), (2, {2: 90}, {"x": 1})]:
            with self.assertRaises(ValueError, msg=(who, skills, extras)):
                self.people.set_ratings(self.con, who, skills, extras)
        self.assertEqual(self.ratings(), before)

    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = self.con.serialize()
            compressed = zlib.compress(db * 3, 6)
            path = Path(tmp) / "save12.sav"
            path.write_bytes(b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), *[len(db)] * 3) + compressed)
            before = path.read_bytes()
            client = create_app(tmp, check_game=False).test_client()
            text = lambda q: client.get(f"/s/save12/people?{q}").get_data(as_text=True)
            self.assertIn("Test Quick", text(""))
            self.assertIn("Test Engineer", text("view=staff&job=2"))
            self.assertIn("1 season left, counting this one", text("view=contracts"))
            self.assertIn('for P3<span class="long"> or better', text("view=contracts"))
            self.assertIn("Compare two drivers", text("view=x&group=y&job=z&a=q"))
            self.assertEqual(path.read_bytes(), before)

            backups = Path(tmp) / "backups"
            client = create_app(tmp, backup_dir=backups, check_game=False).test_client()
            url = "/s/save12/people/2"
            values = form_values(client.get(url).get_data(as_text=True))
            post = lambda **v: client.post(url, data={**values, **v}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Nothing to save", post())
            self.assertIn("between 1 and 100", post(**{"skill-2": "95", "skill-3": "900"}))
            self.assertIn("whole number", post(**{"skill-2": "95.5"}))
            self.assertIn("a number", post(**{"extra-growth": "lots"}))
            self.assertEqual(client.post(url, data={"skill-2": "95"}).status_code, 403)  # no token
            self.assertEqual(client.get("/s/save12/people/5").status_code, 404)  # retired
            self.assertEqual(path.read_bytes(), before)
            result = post(**{"skill-2": "95"})
            self.assertIn("Cornering: 80 → 95", result)
            self.assertIn('href="/s/save12/people/2"', result)
            self.assertEqual([b.read_bytes() for b in backups.rglob("*.sav")], [before])
            self.assertEqual(form_values(client.get(url).get_data(as_text=True))["skill-2"], "95")

            before, url = path.read_bytes(), "/s/save12/people/2/contract"
            self.assertIn(url, client.get("/s/save12/people?view=contracts").get_data(as_text=True))
            values = form_values(client.get(url).get_data(as_text=True))
            self.assertIn("2027 (3 seasons)", client.get(url).get_data(as_text=True))
            self.assertIn("Nothing to save", post())
            self.assertIn("between $0 and $100,000,000", post(end="2028", salary="999999999"))
            self.assertIn("between 2025 and 2030", post(end="2040"))
            self.assertEqual(client.get("/s/save12/people/4/contract").status_code, 404)  # no contract
            self.assertEqual(client.post(url, data={"end": "2028"}).status_code, 403)
            self.assertEqual(path.read_bytes(), before)
            self.assertIn("Ends after season: 2027 → 2028", post(end="2028"))
            self.assertIn("so the end year can&#39;t be changed", client.get("/s/save12/people/1/contract").get_data(as_text=True).replace("can't", "can&#39;t"))


class SwapTests(unittest.TestCase):
    """1 Quick: Ferrari (team 1) driver 1. 2 Mine: Alpine (5) driver 1. 3 Junior: Alpine reserve and F2 seat.
    8 Spare: Alpine reserve. 9 Mate: Alpine driver 2. Engineers: 6 Alpine, 7 Ferrari, 10 Alpine."""

    def setUp(self):
        from f1mod import transfers
        self.transfers = transfers
        self.con = open_db()
        PeopleTests.add_people(self.con)
        con = self.con
        skills = [2, 3, 9, 4, 5, 6, 7, 8, 10]
        for staff, job, name in [(8, 0, "Spare"), (9, 0, "Mate"), (10, 2, "Second")]:
            con.execute("INSERT INTO Staff_BasicData VALUES (?, 'Test', ?, 36375, 1)", (staff, name))
            con.execute("INSERT INTO Staff_GameData VALUES (?, ?, 0)", (staff, job))
            con.executemany("INSERT INTO Staff_PerformanceStats VALUES (?, ?, 75, 100)",
                            [(staff, s) for s in (skills if job == 0 else (13, 25, 43))])
        con.executemany("INSERT INTO Staff_DriverData (StaffID, Improvability, Aggression, Marketability) VALUES (?, 1, 1, 1)", [(8,), (9,)])
        con.execute("DELETE FROM Staff_Contracts WHERE ContractType = 3")
        con.executemany("INSERT INTO Staff_Contracts VALUES (?, 0, 5, ?, 45658, 2026, ?, 0, 0, 1, 0.5)", [(8, 4, 400_000), (9, 2, 900_000), (10, 1, 1)])
        con.executescript("""
            ALTER TABLE Staff_DriverData ADD COLUMN AssignedCarNumber INTEGER;
            ALTER TABLE Staff_DriverData ADD COLUMN HasSuperLicense INTEGER DEFAULT 1;
            UPDATE Staff_DriverData SET AssignedCarNumber = 1 WHERE StaffID IN (1, 2);
            UPDATE Staff_DriverData SET AssignedCarNumber = 2 WHERE StaffID = 9;
            CREATE TABLE Staff_DriverNumbers (Number INTEGER PRIMARY KEY, CurrentHolder INTEGER);
            INSERT INTO Staff_DriverNumbers VALUES (1, NULL), (10, 1), (20, 2), (30, NULL), (40, NULL), (50, 9);
            CREATE TABLE Staff_CareerHistory (StaffID INTEGER, TeamID INTEGER, StartDay INTEGER, EndDay INTEGER NOT NULL,
                PosInTeam INTEGER, PRIMARY KEY (StaffID, TeamID, StartDay));
            CREATE TABLE Staff_RaceEngineerDriverAssignments (RaceEngineerID INTEGER, DriverID INTEGER, DaysTogether INTEGER,
                RelationshipLevel REAL, IsCurrentAssignment INTEGER, PRIMARY KEY (DriverID, RaceEngineerID));
            INSERT INTO Staff_RaceEngineerDriverAssignments VALUES (7, 1, 90, 30, 1), (6, 2, 80, 20, 1), (10, 9, 70, 10, 1), (6, 1, 5, 4, 0);
            CREATE TABLE Save_Weekend (ID INTEGER);
            ALTER TABLE Staff_Contracts ADD COLUMN AffiliateDualRoleClause INTEGER DEFAULT 0;
            ALTER TABLE Staff_GameData ADD COLUMN RetirementAge INTEGER DEFAULT 40;
            CREATE TABLE Staff_ContractOffers (StaffID INTEGER, OfferType INTEGER, ContractState INTEGER, TeamID INTEGER,
                PosInTeam INTEGER, PRIMARY KEY (StaffID, OfferType, TeamID));""")
        self.today = con.execute("SELECT Day FROM Player_State").fetchone()[0]

    def tearDown(self):
        self.con.close()

    def seats(self):
        return {r[0]: r[1:] for r in self.con.execute(
            "SELECT StaffID, TeamID, PosInTeam, StartDay, EndSeason, Salary, AssignedCarNumber FROM Staff_Contracts "
            "JOIN Staff_DriverData USING (StaffID) WHERE ContractType = 0 AND TeamID != 20")}

    def engineers(self):
        return dict(self.con.execute("SELECT DriverID, RaceEngineerID FROM Staff_RaceEngineerDriverAssignments WHERE IsCurrentAssignment = 1"))

    def dump(self):
        return list(self.con.iterdump())

    def test_swapping_two_teams(self):
        before = self.seats()
        self.transfers.swap_drivers(self.con, 1, 2)
        after = self.seats()
        self.assertEqual(after[1], (5, 1, self.today, 2025, 50_000_000, 1))  # pay and end year stay with the driver
        self.assertEqual(after[2], (1, 1, self.today, 2027, 5_000_000, 1))
        self.assertEqual({k: v for k, v in after.items() if k > 2}, {k: v for k, v in before.items() if k > 2})
        self.assertEqual(self.engineers(), {1: 6, 2: 7, 9: 10})
        self.assertEqual(self.con.execute("SELECT DaysTogether, RelationshipLevel FROM Staff_RaceEngineerDriverAssignments "
                                          "WHERE DriverID = 1 AND RaceEngineerID = 6").fetchone(), (5, 4))  # they've worked together before
        self.assertEqual(sorted(self.con.execute("SELECT * FROM Staff_CareerHistory")),
                         [(1, 1, 45658, self.today, 1), (2, 5, 45658, self.today, 1)])

    def test_swapping_back_the_same_day(self):
        before, engineers = self.seats(), self.engineers()
        for _ in range(4):
            self.transfers.swap_drivers(self.con, 1, 2)
        no_start = lambda seats: {k: v[:2] + v[3:] for k, v in seats.items()}
        self.assertEqual((no_start(self.seats()), self.engineers()), (no_start(before), engineers))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM Staff_CareerHistory").fetchone()[0], 2)

    def test_promoting_a_reserve(self):
        out = self.transfers.swap_drivers(self.con, 9, 8)
        after = self.seats()
        self.assertEqual((after[8], after[9]), ((5, 2, 45658, 2026, 400_000, 2), (5, 4, 45658, 2026, 900_000, None)))
        self.assertEqual(self.engineers(), {1: 7, 2: 6, 8: 10})
        self.assertEqual(self.con.execute("SELECT Number FROM Staff_DriverNumbers WHERE CurrentHolder = 8").fetchall(), [(30,)])  # 1 is the champion's
        self.assertIn("Gets race number 30", out[1]["changes"])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM Staff_CareerHistory").fetchone()[0], 0)  # nobody left the team

    def test_teammates_keep_their_engineers(self):
        engineers = self.engineers()
        self.transfers.swap_drivers(self.con, 2, 9)
        self.assertEqual([self.seats()[d][1] for d in (2, 9)], [2, 1])
        self.assertEqual(self.engineers(), engineers)

    def test_refused_swaps_change_nothing(self):
        self.con.execute("UPDATE Staff_DriverData SET HasSuperLicense = 0 WHERE StaffID = 8")
        for a, b, why in [(1, 1, "different"), (1, 3, "F2 or F3"), (1, 8, "super licence"), (3, 8, "race seat"), (1, 4, "F1 team"),
                          (1, 6, "F1 team"), (1, None, "F1 team"), (1, 999, "F1 team")]:
            before = self.dump()
            with self.assertRaisesRegex(ValueError, why, msg=(a, b)):
                self.transfers.swap_drivers(self.con, a, b)
            self.assertEqual(self.dump(), before)
        self.con.execute("INSERT INTO Staff_Contracts VALUES (1, 3, 5, 1, 46023, 2028, 1, 0, 0, 1, 0.5, 0)")
        with self.assertRaisesRegex(ValueError, "already signed"):
            self.transfers.plan_swap(self.con, 1, 2)
        self.con.execute("INSERT INTO Save_Weekend VALUES (1)")
        with self.assertRaisesRegex(ValueError, "race weekend"):
            self.transfers.plan_swap(self.con, 2, 9)

    TERMS = {"end": 2027, "salary": 7_000_000, "signing_bonus": 700_000, "race_bonus": 50_000, "bonus_place": 8}

    def test_signing_for_next_season(self):
        """Quick (Ferrari 1, ends 2025) signs for Alpine 1 once Mine's contract there ends."""
        self.con.execute("UPDATE Staff_Contracts SET EndSeason = 2025 WHERE StaffID = 2")
        self.con.executemany("INSERT INTO Staff_ContractOffers VALUES (?, ?, ?, ?, ?)", [
            (1, 0, 0, 1, 2), (1, 1, 2, 1, 1), (9, 0, 0, 5, 1), (9, 0, 0, 1, 1), (6, 0, 0, 5, 1), (9, 1, 4, 5, 2)])
        now = self.seats()
        plan = self.transfers.plan_signing(self.con, 1, 5, 1)
        self.assertEqual((plan["holder"], plan["offers"], plan["retiring"]), ("Test Mine", 2, False))
        out = self.transfers.sign_driver(self.con, 1, 5, 1, **self.TERMS)
        self.assertIn("2 open offers cancelled", out[0]["changes"])
        self.assertEqual(self.con.execute("SELECT * FROM Staff_Contracts WHERE ContractType = 3").fetchall(),
                         [(1, 3, 5, 1, 46023, 2027, 7_000_000, 700_000, 50_000, 8, 0.5, 0)])  # 46023 is 1 January 2026
        self.assertEqual({k: v for k, v in self.seats().items() if k != 1}, {k: v for k, v in now.items() if k != 1})
        # their own offer and the rival offer for the seat are cancelled; an engineer's and another seat's are not
        self.assertEqual(sorted(self.con.execute("SELECT * FROM Staff_ContractOffers")),
                         [(1, 1, 3, 1, 2), (6, 0, 0, 5, 1), (9, 0, 0, 1, 1), (9, 1, 3, 5, 1)])
        self.assertEqual([p["name"] for p in self.transfers.signings(self.con)["signed"]], ["Test Quick"])
        for a, b in [(1, 1), (9, 5)]:  # signed twice; seat already promised
            with self.assertRaises(ValueError):
                self.transfers.sign_driver(self.con, a, b, 1, **self.TERMS)
        self.transfers.cancel_signing(self.con, 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM Staff_Contracts WHERE ContractType = 3").fetchone()[0], 0)
        with self.assertRaises(ValueError):
            self.transfers.cancel_signing(self.con, 1)

    def test_a_promised_seat_is_protected(self):
        from f1mod import people
        self.con.execute("UPDATE Staff_Contracts SET EndSeason = 2025 WHERE StaffID = 9")
        self.transfers.sign_driver(self.con, 1, 5, 2, **self.TERMS)
        with self.assertRaisesRegex(ValueError, "Test Quick has already signed"):
            people.set_contract(self.con, 9, end=2026)
        with self.assertRaisesRegex(ValueError, "Test Quick has already signed for Alpine driver 2"):
            self.transfers.swap_drivers(self.con, 9, 2)  # Mine is signed until 2027
        self.assertEqual(people.set_contract(self.con, 10, end=2027), ["Ends after season: 2026 → 2027"])  # an engineer isn't affected

    def test_refused_signings_change_nothing(self):
        cases = [(1, 5, 1, {}, "isn't free"), (2, 1, 1, {}, "runs past 2025"), (1, 1, 1, {}, "already has this seat"), (6, 1, 1, {}, "Pick a driver"),
                 (4, 1, 1, {"end": 2025}, "between 2026 and 2030"), (4, 1, 1, {"end": 2031}, "between 2026"), (4, 1, 1, {"salary": -1}, "Salary"),
                 (4, 1, 1, {"signing_bonus": 10**9}, "Signing bonus"), (4, 1, 1, {"bonus_place": 0}, "place"), (4, 1, 3, {}, "isn't free"), (4, 20, 1, {}, "isn't free")]
        for driver, team, pos, terms, why in cases:
            before = self.dump()
            with self.assertRaisesRegex(ValueError, why, msg=(driver, team, pos, terms)):
                self.transfers.sign_driver(self.con, driver, team, pos, **{**self.TERMS, **terms})
            self.assertEqual(self.dump(), before)
        self.con.execute("UPDATE Staff_DriverData SET HasSuperLicense = 0 WHERE StaffID = 4")
        with self.assertRaisesRegex(ValueError, "super licence"):
            self.transfers.plan_signing(self.con, 4, 1, 1)
        self.assertNotIn(4, [p["id"] for p in self.transfers.signings(self.con)["drivers"]])

    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.con.commit()
            db = self.con.serialize()
            compressed = zlib.compress(db * 3, 6)
            path = Path(tmp) / "save12.sav"
            path.write_bytes(b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), *[len(db)] * 3) + compressed)
            before, url = path.read_bytes(), "/s/save12/people/swap"
            client = create_app(tmp, backup_dir=Path(tmp) / "b", check_game=False).test_client()
            get = lambda q="": client.get(url + q).get_data(as_text=True)
            self.assertNotIn("What will happen", get())
            self.assertIn("possible", get("?a=1&b=3"))
            self.assertIn("possible", get("?a=1&b=77"))
            values = form_values(get("?a=1&b=2"))
            self.assertEqual(client.post(url, data={"a": 1, "b": 2}).status_code, 403)
            bad = client.post(url, data={**values, "a": "1", "b": "3"}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Nothing was changed", bad)
            self.assertEqual(path.read_bytes(), before)
            out = client.post(url, data={**values, "a": "1", "b": "2"}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Saved to save12", out)
            self.assertIn("Alpine driver 1", out)

            url = "/s/save12/people/sign"
            before = path.read_bytes()
            self.assertIn("Nobody yet", get())
            self.assertIn("possible", get("?driver=2&seat=5-1"))
            self.assertNotIn("possible", get("?driver=x&seat=junk"))
            values = form_values(get("?driver=4&seat=5-1"))
            self.assertEqual(values["signing_bonus"], "100000")
            self.assertEqual(client.post(url, data={"driver": 4, "seat": "5-1"}).status_code, 403)
            send = lambda where=url, **v: client.post(where, data={**values, **v}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Nothing was changed", send(end="2027", salary="", driver="4", seat="5-1"))
            self.assertEqual(path.read_bytes(), before)
            self.assertIn("Joins Alpine driver 1 in 2026", send(end="2027", driver="4", seat="5-1"))
            self.assertIn("Test Free", get())
            self.assertIn("No longer joining", send(url + "/cancel", driver="4"))


class FacilitiesTests(unittest.TestCase):
    """Alpine (5): wind tunnel 3, CFD 2 (being refurbished), no race simulator. Ferrari (1): wind tunnel 5."""

    def setUp(self):
        from f1mod import facilities
        self.facilities = facilities
        self.con = open_db()
        self.con.executescript("""
            CREATE TABLE Buildings (BuildingID INTEGER PRIMARY KEY, Type INTEGER, UpgradeLevel INTEGER, UpkeepCost INTEGER);
            CREATE TABLE Buildings_HQ (BuildingID INTEGER NOT NULL, BuildingType INTEGER, TeamID INTEGER, DegradationValue REAL,
                BuildingState INTEGER, WorkDone INTEGER, PRIMARY KEY (BuildingType, TeamID));
            CREATE TABLE Buildings_HQ_History (BuildingID INTEGER, Type INTEGER, TeamID INTEGER, DayConstructed INTEGER,
                PRIMARY KEY (BuildingID, Type, TeamID));
            INSERT INTO Buildings_HQ VALUES (53, 5, 5, 0.834, 2, NULL), (62, 6, 5, 0.7, 3, 4), (40, 4, 5, 1, 2, NULL), (55, 5, 1, 0.9, 2, NULL);
            INSERT INTO Buildings_HQ_History VALUES (52, 5, 5, 100), (53, 5, 5, 200), (55, 5, 1, 300);""")
        self.con.executemany("INSERT INTO Buildings VALUES (?, ?, ?, ?)", [
            (kind * 10 + level, kind, level, kind * level * 1000) for kind in self.facilities.BUILDINGS for level in range(6)])

    def tearDown(self):
        self.con.close()

    def rows(self, table="Buildings_HQ"):
        return set(self.con.execute(f"SELECT * FROM {table}"))

    def test_overview(self):
        alpine = next(t for t in self.facilities.overview(self.con)["teams"] if t["id"] == 5)
        self.assertEqual((alpine["levels"], alpine["condition"], alpine["upkeep"]), (5, 76, 27_000))  # an unbuilt one has no condition
        self.assertEqual(alpine["buildings"][5], {"level": 3, "condition": 83, "work": None, "upkeep": 15_000})
        self.assertEqual(alpine["buildings"][6]["work"], "being refurbished")

    def test_upgrading(self):
        before = self.rows()
        lines = self.facilities.set_buildings(self.con, 5, {5: (5, 83), 6: (2, 70), 4: (1, 100)})
        self.assertEqual(lines, ["Wind tunnel: level 3 → 5", "Race simulator: level 0 → 1", "Running cost a month: $27,000 → $41,000"])
        self.assertEqual(self.rows() - before, {(55, 5, 5, 0.834, 2, None), (41, 4, 5, 1, 2, None)})  # exact condition kept
        self.assertIn((55, 5, 5, 45873), self.rows("Buildings_HQ_History"))

    def test_lowering_forgets_finished_levels(self):
        self.facilities.set_buildings(self.con, 5, {5: (1, 83)})
        self.assertEqual(self.rows("Buildings_HQ_History"), {(51, 5, 5, 45873), (55, 5, 1, 300)})
        self.con.execute("INSERT INTO Buildings_HQ_History VALUES (52, 5, 5, 45900)")  # the game can finish level 2 again
        self.facilities.set_buildings(self.con, 5, {5: (0, 40)})
        self.assertEqual(self.rows("Buildings_HQ_History"), {(55, 5, 1, 300)})
        self.assertIn((50, 5, 5, 1, 2, None), self.rows())

    def test_changing_a_building_stops_its_work(self):
        lines = self.facilities.set_buildings(self.con, 5, {6: (2, 100)})
        self.assertEqual(lines, ["CFD simulator: condition 70% → 100%, it was being refurbished, and that work was stopped"])
        self.assertIn((62, 6, 5, 1, 2, None), self.rows())

    def test_bad_values_change_nothing(self):
        before, history = self.rows(), self.rows("Buildings_HQ_History")
        for team, changes in [(5, {5: (5, 90), 6: (6, 90)}), (5, {5: (-1, 90)}), (5, {5: (3, 0)}), (5, {5: (3, 101)}), (5, {5: (3, 50.5)}),
                              (1, {4: (1, 100)}), (5, {99: (1, 100)}), (99, {5: (1, 100)})]:
            with self.assertRaises(ValueError, msg=(team, changes)):
                self.facilities.set_buildings(self.con, team, changes)
        self.assertEqual((self.rows(), self.rows("Buildings_HQ_History")), (before, history))

    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.con.commit()
            db = self.con.serialize()
            compressed = zlib.compress(db * 3, 6)
            path = Path(tmp) / "save12.sav"
            path.write_bytes(b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), *[len(db)] * 3) + compressed)
            before, url = path.read_bytes(), "/s/save12/teams/5/facilities"
            client = create_app(tmp, backup_dir=Path(tmp) / "b", check_game=False).test_client()
            self.assertIn(url, client.get("/s/save12/teams").get_data(as_text=True))
            page = client.get(url).get_data(as_text=True)
            self.assertEqual(page.count(" selected>"), 3)
            token = form_values(page)["token"]
            post = lambda **v: client.post(url, data={"token": token, **v}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Nothing to save", post(**{"level-5": "3", "condition-5": "83"}))
            self.assertIn("between 0 and 5", post(**{"level-5": "9"}))
            self.assertIn("a number", post(**{"condition-5": "good"}))
            self.assertEqual(client.post(url, data={"level-5": "4"}).status_code, 403)
            self.assertEqual(client.get("/s/save12/teams/99/facilities").status_code, 404)
            self.assertEqual(path.read_bytes(), before)
            self.assertIn("Wind tunnel: level 3 → 4", post(**{"level-5": "4", "condition-5": "83"}))


class TeamsTests(unittest.TestCase):
    """The player is Alpine (5), the season is 2025."""

    def setUp(self):
        from f1mod import teams
        self.teams = teams
        self.con = open_db()
        self.con.executescript("""
            DROP TABLE IF EXISTS Board_SeasonObjectives;
            CREATE TABLE Staff_PitCrew_PerformanceStats (TeamID INTEGER, StatID INTEGER, Val REAL, MonthStartVal REAL, PRIMARY KEY (TeamID, StatID));
            CREATE TABLE Board_Confidence (Season INTEGER PRIMARY KEY, Confidence INTEGER);
            CREATE TABLE Board_SeasonObjectives (TeamID INTEGER, SeasonID INTEGER, TargetPos INTEGER, State INTEGER DEFAULT 0);
            CREATE TABLE Board_Objectives (TeamID INTEGER, Type INTEGER, StartYear INTEGER, TargetEndYear INTEGER, State INTEGER, EndYear INTEGER);
            CREATE TABLE Board_Enum_ConfidenceLevels (Value INTEGER, Name TEXT, UpperBound INTEGER);
            CREATE TABLE Board_TeamRating (TeamID INTEGER, SeasonID INTEGER, PtsFromConstructorResults INTEGER, PtsFromDriverResults INTEGER,
                PtsFromSeasonsEntered INTEGER, PtsFromChampionshipsWon INTEGER, PtsFromNewTeamHype INTEGER);
            INSERT INTO Board_Enum_ConfidenceLevels VALUES (0, 'LostConfidence', 0), (1, 'Low', 34), (2, 'Medium', 70), (3, 'High', 100);
            INSERT INTO Board_Confidence VALUES (2024, 32), (2025, 60);
            INSERT INTO Board_SeasonObjectives VALUES (5, 2024, 8, 1), (5, 2025, 7, 0), (1, 2025, 1, 0);
            INSERT INTO Board_Objectives VALUES (1, 0, 2024, 2026, 1, 2024), (1, 0, 2025, 2027, 0, NULL), (5, 1, 2024, 2027, 0, NULL);
            INSERT INTO Board_TeamRating VALUES (5, 2024, 1, 1, 1, 1, 1), (5, 2025, 500, 20, 9, 7, 0), (1, 2025, 700, 200, 25, 100, 0);""")
        for team, value in [(1, 70), (5, 60.4)]:
            self.con.executemany("INSERT INTO Staff_PitCrew_PerformanceStats VALUES (?, ?, ?, 50)",
                                 [(team, s, value) for s in teams.PIT_SKILLS] + [(team, 38, 527)])

    def tearDown(self):
        self.con.close()

    def dump(self):
        return list(self.con.iterdump())

    def test_pit_crews(self):
        rows = self.teams.pit_crews(self.con)["teams"]
        self.assertEqual([(r["id"], r["average"], r["fatigue"]) for r in rows], [(1, 70, 53), (5, 60, 53)])
        self.assertEqual(self.teams.set_pit_crew(self.con, 5, {40: 95, 41: 60}), ["Wheel gun: 60 → 95"])
        values = dict(self.con.execute("SELECT StatID, Val FROM Staff_PitCrew_PerformanceStats WHERE TeamID = 5"))
        month_start = dict(self.con.execute("SELECT StatID, MonthStartVal FROM Staff_PitCrew_PerformanceStats WHERE TeamID = 5"))
        self.assertEqual((month_start[40], month_start[41], month_start[38]), (95, 50, 50))  # the game's forecast starts from this one
        self.assertEqual((values[40], values[41], values[38]), (95, 60.4, 527))  # the exact number is kept if it wasn't changed
        self.assertEqual(self.con.execute("SELECT DISTINCT Val FROM Staff_PitCrew_PerformanceStats WHERE TeamID = 1 AND StatID != 38").fetchall(), [(70,)])

    def test_board(self):
        data = self.teams.board(self.con)
        self.assertEqual((data["confidence"], data["level"]), (60, "Medium"))
        self.assertEqual([(t["id"], t["rating"], t["target"], t["goal"]) for t in data["teams"] if t["rating"]],
                         [(1, 1025, 1, {"start": 2025, "kind": 0, "end": 2027}), (5, 536, 7, {"start": 2024, "kind": 1, "end": 2027})])
        self.assertEqual(self.teams.set_confidence(self.con, 90), ["Board confidence: 60 → 90"])
        self.assertEqual(self.teams.set_targets(self.con, 1, target=4, goal=2, end=2028),
                         ["Target in 2025: P1 → P4", "Long-term goal: Win the championship → Top 5", "Goal deadline: 2027 → 2028"])
        self.assertEqual(self.con.execute("SELECT Confidence FROM Board_Confidence ORDER BY Season").fetchall(), [(32,), (90,)])
        self.assertEqual(self.con.execute("SELECT TargetPos FROM Board_SeasonObjectives").fetchall(), [(8,), (7,), (4,)])
        self.assertEqual(self.con.execute("SELECT * FROM Board_Objectives WHERE TeamID = 1").fetchall(),
                         [(1, 0, 2024, 2026, 1, 2024), (1, 2, 2025, 2028, 0, None)])  # a finished goal isn't touched

    def test_bad_values_change_nothing(self):
        t, before = self.teams, self.dump()
        for call in [lambda: t.set_pit_crew(self.con, 5, {40: 90, 41: 101}), lambda: t.set_pit_crew(self.con, 5, {40: 0}), lambda: t.set_pit_crew(self.con, 5, {38: 1}),
                     lambda: t.set_pit_crew(self.con, 99, {40: 50}), lambda: t.set_confidence(self.con, 0), lambda: t.set_confidence(self.con, 101),
                     lambda: t.set_targets(self.con, 5, target=0), lambda: t.set_targets(self.con, 5, target=11), lambda: t.set_targets(self.con, 5, target=3, goal=9),
                     lambda: t.set_targets(self.con, 5, target=3, end=2024), lambda: t.set_targets(self.con, 5, end=2031), lambda: t.set_targets(self.con, 6, target=3),
                     lambda: t.set_targets(self.con, 6, goal=1), lambda: t.set_targets(self.con, 99, target=1)]:
            with self.assertRaises(ValueError):
                call()
        self.assertEqual(self.dump(), before)

    def test_pages(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.con.commit()
            db = self.con.serialize()
            compressed = zlib.compress(db * 3, 6)
            path = Path(tmp) / "save12.sav"
            path.write_bytes(b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), *[len(db)] * 3) + compressed)
            before = path.read_bytes()
            client = create_app(tmp, backup_dir=Path(tmp) / "b", check_game=False).test_client()
            pit, board = "/s/save12/teams/pit-crews", "/s/save12/teams/board"
            token = form_values(client.get(pit).get_data(as_text=True))["token"]
            post = lambda url, **v: client.post(url, data={"token": token, **v}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("medium now", client.get(board).get_data(as_text=True))
            self.assertIn("Nothing to save", post(pit, **{"pit-5-40": "60"}))
            self.assertIn("Nothing to save", post(board, **{"confidence": "60", "target-5": "7", "goal-5": "1", "end-5": "2027"}))
            self.assertIn("between 1 and 100", post(pit, **{"pit-1-40": "80", "pit-5-40": "200"}))
            self.assertIn("between 1 and 100", post(board, **{"target-5": "3", "confidence": "0"}))
            for url in (pit, board):
                self.assertEqual(client.post(url, data={"confidence": "5"}).status_code, 403)
            self.assertEqual(path.read_bytes(), before)
            self.assertIn("Wheel gun: 60 → 80", post(pit, **{"pit-5-40": "80"}))
            self.assertIn("Target in 2025: P7 → P3", post(board, **{"target-5": "3"}))


class SponsorsTests(unittest.TestCase):
    """The player is Alpine (5), the season is 2025, which starts on day 45658."""

    def setUp(self):
        self.con = open_db()
        self.con.executescript("""
            DROP TABLE IF EXISTS Finance_Transactions; DROP TABLE IF EXISTS Races;
            CREATE TABLE Finance_Transactions (TeamID INTEGER, Day INTEGER, Value INTEGER, TransactionType INTEGER, Reference INTEGER, AffectsCostCap INTEGER);
            CREATE TABLE Races (RaceID INTEGER, SeasonID INTEGER);
            CREATE TABLE Sponsorship_ActivePackages (TeamID INTEGER, SponsorID TEXT, SponsorType INTEGER, Engagement INTEGER, Slot INTEGER);
            CREATE TABLE Sponsorship_RaceBonuses (DriverID INTEGER, RaceID INTEGER, Difficulty INTEGER, Position INTEGER, Selected INTEGER, Achieved INTEGER);
            INSERT INTO Races VALUES (1, 2024), (2, 2025), (3, 2025);
            INSERT INTO Sponsorship_RaceBonuses VALUES (10, 1, 0, 1, 1, 1), (10, 2, 0, 1, 1, 1), (10, 2, 1, 3, 0, 0), (10, 3, 0, 1, 1, 0);
            INSERT INTO Sponsorship_ActivePackages VALUES (1, 'EuroWireExchange', 1, NULL, 1), (1, 'MMOX', 1, NULL, 0), (1, 'Vaonv', 0, 13532, NULL);
            INSERT INTO Finance_Transactions VALUES (1, 45657, 999, 36, -1, 0), (1, 45658, 7000000, 36, -1, 0), (1, 45658, 1000000, 36, -1, 0),
                (1, 45749, 2000000, 37, -1, 0), (1, 45760, 500000, 38, -1, 0), (1, 45760, 5, 10, -1, 0), (1, 46023, 999, 38, -1, 0);""")

    def tearDown(self):
        self.con.close()

    def test_overview(self):
        from f1mod import sponsors
        data = sponsors.overview(self.con)
        first = data["teams"][0]
        self.assertEqual((first["id"], first["title"], first["engagement"], first["others"]), (1, "Vaonv", 13532, ["MMOX", "Euro Wire Exchange"]))
        # last year's, next year's and other kinds of payment don't count
        self.assertEqual((first["up_front"], first["engagement_paid"], first["bonus"], first["hits"], first["total"]), (8000000, 2000000, 500000, 1, 10500000))
        self.assertEqual(data["targets"], 4)
        alpine = next(t for t in data["teams"] if t["id"] == 5)  # a new career hasn't picked its sponsors yet
        self.assertEqual((alpine["title"], alpine["others"], alpine["total"]), (None, [], 0))

    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.con.commit()
            db = self.con.serialize()
            compressed = zlib.compress(db * 3, 6)
            (Path(tmp) / "save12.sav").write_bytes(b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), *[len(db)] * 3) + compressed)
            page = create_app(tmp, backup_dir=Path(tmp) / "b", check_game=False).test_client().get("/s/save12/teams/sponsors").get_data(as_text=True)
        for text in ("Not chosen yet", "Euro Wire Exchange", "13,532", "(of 4)"):
            self.assertIn(text, page)


class CarsTests(unittest.TestCase):
    """Stats are 0-1000 in the save and 0-100 on the page."""

    def setUp(self):
        from f1mod import cars
        self.cars, self.con = cars, open_db()
        self.con.executescript("DELETE FROM Parts_CarLoadout;")
        designs = [(5, 7, 1, 901, 400, 600), (5, 7, 2, 902, 600, 800), (5, 3, 1, 903, 300, 300), (5, 3, 2, 903, 300, 300),
                   (1, 7, 1, 904, 900, 900), (1, 7, 2, 904, 900, 900), (1, 3, 1, 905, 700, 700), (1, 3, 2, 905, 700, 700)]
        for team, part, car, design, low, medium in designs:
            self.con.execute("INSERT INTO Parts_CarLoadout VALUES (?, ?, ?, ?)", (team, car, part, design))
            self.con.execute("DELETE FROM Parts_Designs_StatValues WHERE DesignID = ?", (design,))
            self.con.executemany("INSERT INTO Parts_Designs_StatValues VALUES (?, ?, ?, 0)", [(design, 7, low), (design, 8, medium), (design, 15, 50)])

    def tearDown(self):
        self.con.close()

    def test_scores(self):
        first, second = self.cars.overview(self.con)["by_part"]
        self.assertEqual((first["id"], second["id"]), (1, 5))
        self.assertEqual(second["cells"][7], {"value": 60, "each": [50, 70], "level": 1})  # different floors: both shown, and averaged
        self.assertEqual((second["cells"][3]["value"], second["cells"][3]["each"]), (30, None))  # durability doesn't count
        self.assertEqual((second["cells"]["all"]["value"], first["cells"]["all"]["level"]), (45, 5))

    def test_stats(self):
        whole = {t["id"]: t["cells"] for t in self.cars.overview(self.con)["by_stat"]}
        floor = {t["id"]: t["cells"] for t in self.cars.overview(self.con, 7)["by_stat"]}
        self.assertEqual((whole[5][7]["value"], floor[5][7]["value"], floor[5][7]["each"]), (40, 50, [40, 60]))
        self.assertEqual(list(floor[5]), [7, 8, 15])
        self.assertIsNone(self.cars.overview(self.con, 99)["part"])

    def values(self, design):
        return {s: (v, u) for s, v, u in self.con.execute("SELECT PartStat, Value, UnitValue FROM Parts_Designs_StatValues WHERE DesignID = ?", (design,))}

    def add_weekend(self, rows=0):
        self.con.executescript("DROP TABLE IF EXISTS Save_Weekend; DROP TABLE IF EXISTS Races; CREATE TABLE Save_Weekend (ID INTEGER); CREATE TABLE Races (RaceID INTEGER, State INTEGER);")
        self.con.executemany("INSERT INTO Save_Weekend VALUES (?)", [(i,) for i in range(rows)])

    def test_edit(self):
        self.add_weekend()
        data = self.cars.car(self.con, 5)
        self.assertEqual([(c["label"], c["design"]) for c in data["columns"]], [("Body", 903), ("Floor (car 1)", 901), ("Floor (car 2)", 902)])
        self.con.execute("UPDATE Parts_Designs_StatValues SET Value = 600.4 WHERE DesignID = 901 AND PartStat = 8")
        lines = self.cars.set_stats(self.con, 5, {(901, 7): 75, (901, 8): 60.0, (901, 15): 50, (902, 7): 60})
        self.assertEqual(lines, ["Floor (car 1) low-speed downforce: 40.0 → 75.0", "Floor (car 1) durability: 5 → 50"])
        # both forms change together: 75 is 4.5 G in slow corners, and an unchanged stat keeps its exact value
        self.assertEqual(self.values(901), {7: (750, 4.5), 8: (600.4, 0), 15: (500, 3550)})
        self.assertEqual(self.values(902), {7: (600, 0), 8: (800, 0), 15: (50, 0)})
        self.assertIsNone(self.cars.car(self.con, 99))

    def add_expertise(self):
        """Know-how for both floors, plus one unfinished floor for this season and one for next."""
        self.add_weekend()
        self.con.executescript("""
            ALTER TABLE Parts_Designs_StatValues ADD COLUMN ExpertiseEffect REAL;
            CREATE TABLE Parts_TeamExpertise (TeamID INTEGER, PartType INTEGER, PartStat INTEGER, Expertise REAL, NextSeasonExpertise REAL, SeasonStartExpertise REAL);
            INSERT INTO Parts_TeamExpertise VALUES (5, 7, 7, 520, 90, 400), (1, 7, 7, 995, 90, 400), (5, 7, 8, 700, 90, 400);
            DELETE FROM Parts_Designs WHERE DesignID IN (911, 912);
            INSERT INTO Parts_Designs (DesignID, TeamID, PartType, ValidFrom, DayCompleted) VALUES (911, 5, 7, 2025, -1), (912, 5, 7, 2026, -1);
            INSERT INTO Parts_Designs_StatValues (DesignID, PartStat, Value, UnitValue, ExpertiseEffect) VALUES (911, 7, 540, 0, 0.52), (912, 7, 300, 0, 0.3);""")

    def know_how(self):
        return self.con.execute("SELECT Expertise, NextSeasonExpertise, SeasonStartExpertise FROM Parts_TeamExpertise WHERE TeamID = 5 AND PartStat = 7").fetchone()

    def test_bring_the_grid_closer(self):
        self.add_expertise()
        lines = self.cars.balance(self.con, closer=50)
        # Alpine 45 and Ferrari 80 meet halfway to 62.5, so the 35 point gap is halved and the order stays
        self.assertEqual(lines, ["Ferrari car: 80.0 → 71.2", "Alpine car: 45.0 → 53.8"])
        # low-speed: Alpine's floors average 50 and Ferrari's 90, so Alpine gains 10 and its two versions stay 20 apart
        self.assertEqual((self.values(901)[7], self.values(902)[7], self.values(904)[7]), ((500, 4.0), (700, 4.4), (800, 4.6)))
        self.assertEqual(self.know_how(), (620, 90, 400))
        self.assertEqual(self.con.execute("SELECT DesignID, Value, UnitValue, ROUND(ExpertiseEffect, 6) FROM Parts_Designs_StatValues WHERE DesignID IN (911, 912)").fetchall(),
                         [(911, 640, 4.28, 0.62), (912, 300, 0, 0.3)])  # next season's car is left alone
        self.assertEqual(self.values(901)[15], (50, 0))
        self.cars.balance(self.con, closer=100)
        scores = [t["cells"]["all"]["value"] for t in self.cars.overview(self.con)["by_part"]]
        self.assertAlmostEqual(scores[0], scores[1])

    def test_boost_and_penalty(self):
        self.add_expertise()
        self.assertEqual(self.cars.balance(self.con, adjust={5: -2.5, 1: 0}, lasting=False), ["Alpine car: 45.0 → 42.5"])
        self.assertEqual((self.know_how()[0], self.values(911)[7]), (520, (540, 0)))  # not lasting: future parts are left alone
        self.assertEqual(self.values(904)[7], (900, 0))
        self.cars.balance(self.con, adjust={1: 10})
        self.cars.balance(self.con, adjust={1: 10})
        self.assertEqual(self.values(904)[7], (1000, 5))  # never above 100
        self.assertEqual(self.con.execute("SELECT Expertise FROM Parts_TeamExpertise WHERE TeamID = 1").fetchone(), (1000,))

    def test_bad_balance_changes_nothing(self):
        self.add_expertise()
        before = list(self.con.iterdump())
        for bad in [{"closer": 33}, {"closer": -10}, {"adjust": {5: 1, 1: 11}}, {"adjust": {99: 1}}, {"adjust": {5: float("nan")}}]:
            with self.assertRaises(ValueError):
                self.cars.balance(self.con, **bad)
        self.assertEqual(self.cars.balance(self.con, adjust={5: 0}), [])
        self.assertEqual(list(self.con.iterdump()), before)

    def test_bad_edits_change_nothing(self):
        self.add_weekend()
        before = list(self.con.iterdump())
        for scores in [{(901, 7): 50, (901, 8): 101}, {(901, 7): 9}, {(901, 15): 45}, {(904, 7): 50}, {(901, 4): 50}, {(901, 7): float("nan")}]:
            with self.assertRaises(ValueError):
                self.cars.set_stats(self.con, 5, scores)
        self.add_weekend(rows=1)
        with self.assertRaisesRegex(ValueError, "race weekend"):
            self.cars.set_stats(self.con, 5, {(901, 7): 50})
        self.con.execute("DELETE FROM Save_Weekend")
        self.assertEqual(list(self.con.iterdump()), before)

    def test_a_save_with_nothing_fitted(self):
        self.con.execute("DELETE FROM Parts_CarLoadout")
        self.assertEqual(self.cars.overview(self.con)["by_part"], [])

    def test_page(self):
        self.add_weekend()
        with tempfile.TemporaryDirectory() as tmp:
            self.con.commit()
            db = self.con.serialize()
            compressed = zlib.compress(db * 3, 6)
            (Path(tmp) / "save12.sav").write_bytes(b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), *[len(db)] * 3) + compressed)
            client = create_app(tmp, backup_dir=Path(tmp) / "b", check_game=False).test_client()
            self.assertIn("Car 1: 50.0, car 2: 70.0", client.get("/s/save12/teams/cars").get_data(as_text=True))
            self.assertIn("Every stat: floor", client.get("/s/save12/teams/cars?part=7").get_data(as_text=True))
            url, path = "/s/save12/teams/5/car", Path(tmp) / "save12.sav"
            before, html = path.read_bytes(), client.get(url).get_data(as_text=True)
            self.assertIn("different versions", html)
            token = form_values(html)["token"]
            post = lambda **v: client.post(url, data={"token": token, **v}, follow_redirects=True).get_data(as_text=True)
            self.assertIn("Nothing to save", post(**{"stat-901-7": "40.0", "stat-901-15": "5"}))
            self.assertIn("between 10 and 100", post(**{"stat-901-7": "400"}))
            self.assertEqual(client.post(url, data={"stat-901-7": "50"}).status_code, 403)
            self.assertEqual(client.get("/s/save12/teams/99/car").status_code, 404)
            self.assertEqual(path.read_bytes(), before)
            self.assertIn("low-speed downforce: 40.0 → 55.5", post(**{"stat-901-7": "55.5"}))
            url = "/s/save12/teams/cars/balance"
            self.assertIn("Bring the grid closer", client.get(url).get_data(as_text=True))
            self.assertIn("Nothing to save", post(**{"closer": "0", "adjust-5": "0"}))
            self.assertIn("between -10 and 10", post(**{"adjust-5": "12"}))
            self.assertIn("Ferrari car: 80.0 → 77.0", post(**{"adjust-1": "-3"}))


class ChangelogTests(unittest.TestCase):
    def setUp(self):
        from f1mod import changelog
        from f1mod.diff import diff_databases
        self.log, self.diff = changelog, diff_databases
        self.con = sqlite3.connect(":memory:")
        self.con.executescript("""
            CREATE TABLE Save_Weekend (ID INTEGER); CREATE TABLE Races (RaceID INTEGER, State INTEGER);
            CREATE TABLE Staff (ID INTEGER PRIMARY KEY, Name TEXT, Number INTEGER UNIQUE, Skill REAL);
            CREATE TABLE Jobs (StaffID INTEGER REFERENCES Staff (ID), Team INTEGER, PRIMARY KEY (StaffID, Team));
            CREATE TABLE Money (Team INTEGER, Balance INTEGER);
            INSERT INTO Staff VALUES (1, 'A', 10, 70.123456789), (2, 'B', 20, 60), (3, 'C', NULL, 50);
            INSERT INTO Jobs VALUES (1, 5), (2, 6); INSERT INTO Money VALUES (5, 100), (5, 100), (6, 200);""")

    def tearDown(self):
        self.con.close()

    def edit(self, script):
        """Run some SQL and return what it changed, after a trip through JSON like the real log."""
        before = sqlite3.connect(":memory:")
        self.con.commit()
        self.con.backup(before)
        self.con.executescript(script)
        changes = self.log.row_changes(self.diff(before, self.con), before, self.con)
        before.close()
        return json.loads(json.dumps(changes))

    def rows(self):
        return [self.con.execute(f"SELECT * FROM {t} ORDER BY 1, 2").fetchall() for t in ("Staff", "Jobs", "Money")]

    def test_only_the_cells_that_changed_are_kept(self):
        self.assertEqual(self.edit("UPDATE Staff SET Skill = 99 WHERE ID = 1"),
                         [{"table": "Staff", "key": {"ID": 1}, "before": {"Skill": 70.123456789}, "after": {"Skill": 99}}])

    def test_undo_restores_everything_exactly(self):
        before = self.rows()
        changes = self.edit("""UPDATE Staff SET Number = NULL WHERE ID = 1; UPDATE Staff SET Number = 10 WHERE ID = 2; UPDATE Staff SET Number = 20, Skill = 1 WHERE ID = 1;
            DELETE FROM Jobs WHERE StaffID = 2; INSERT INTO Jobs VALUES (3, 6); UPDATE Money SET Balance = 250 WHERE Team = 6;""")
        self.assertEqual(self.log.conflicts(self.con, changes), 0)
        self.log.undo(self.con, changes)
        self.assertEqual(self.rows(), before)

    def test_newer_changes_to_other_things_survive(self):
        changes = self.edit("UPDATE Staff SET Skill = 99 WHERE ID = 1")
        self.con.execute("UPDATE Staff SET Name = 'New' WHERE ID = 1")
        self.con.execute("UPDATE Staff SET Skill = 80 WHERE ID = 2")
        self.log.undo(self.con, changes)
        self.assertEqual(self.rows()[0], [(1, "New", 10, 70.123456789), (2, "B", 20, 80), (3, "C", None, 50)])

    def test_nothing_is_undone_if_anything_changed_again(self):
        changes = self.edit("UPDATE Staff SET Skill = 99 WHERE ID IN (1, 2); INSERT INTO Jobs VALUES (3, 6); DELETE FROM Jobs WHERE StaffID = 1; UPDATE Money SET Balance = 1 WHERE Team = 6")
        for later, back in [("UPDATE Staff SET Skill = 98 WHERE ID = 1", "UPDATE Staff SET Skill = 99 WHERE ID = 1"),
                            ("DELETE FROM Jobs WHERE StaffID = 3", "INSERT INTO Jobs VALUES (3, 6)"),
                            ("INSERT INTO Jobs VALUES (1, 5)", "DELETE FROM Jobs WHERE StaffID = 1"),
                            ("UPDATE Money SET Balance = 2 WHERE Team = 6", "UPDATE Money SET Balance = 1 WHERE Team = 6"),
                            ("ALTER TABLE Money RENAME TO Gone", "ALTER TABLE Gone RENAME TO Money")]:
            self.con.execute(later)
            self.assertEqual(self.log.conflicts(self.con, changes), 1, later)
            with self.assertRaisesRegex(ValueError, "changed again since"):
                self.log.undo(self.con, changes)
            self.con.execute(back)
        self.con.execute("INSERT INTO Save_Weekend VALUES (1)")
        with self.assertRaisesRegex(ValueError, "race weekend"):
            self.log.undo(self.con, changes)

    def test_undo_never_breaks_a_link(self):
        changes = self.edit("INSERT INTO Staff VALUES (4, 'D', 40, 1)")
        self.con.execute("INSERT INTO Jobs VALUES (4, 7)")
        with self.assertRaisesRegex(ValueError, "depends on this edit"):
            self.log.undo(self.con, changes)

    def test_identical_rows_and_changed_columns(self):
        changes = [{"table": "Money", "key": None, "before": None, "after": {"Team": 5, "Balance": 100}}]
        self.log.undo(self.con, changes)
        self.assertEqual(self.rows()[2], [(5, 100), (6, 200)])  # only one of the two went
        self.assertIsNone(self.edit("ALTER TABLE Money ADD COLUMN Extra INTEGER; UPDATE Money SET Extra = 1"))

    def panel(self, tmp):
        from f1mod.archive import Archive
        con = open_db()
        con.executescript("DROP TABLE IF EXISTS Save_Weekend; CREATE TABLE Save_Weekend (ID INTEGER);")
        con.commit()
        db = con.serialize()
        con.close()
        compressed = zlib.compress(db * 3, 6)
        self.path = Path(tmp) / "save12.sav"
        self.path.write_bytes(b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), *[len(db)] * 3) + compressed)
        self.archive = Archive(Path(tmp) / "results.sqlite")
        self.client = create_app(tmp, backup_dir=Path(tmp) / "b", check_game=False, archive=self.archive).test_client()
        self.token = form_values(self.client.get("/s/save12/money").get_data(as_text=True))["token"]

    def post(self, url, **data):
        return self.client.post(url, data={"token": self.token, **data}, follow_redirects=True).get_data(as_text=True)

    def dump(self):
        from f1mod import Save
        with Save.load(self.path).read() as con:
            return sorted(con.iterdump())

    def test_the_whole_way_round(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.panel(tmp)
            self.assertIn("Nothing yet", self.client.get("/s/save12/changes").get_data(as_text=True))
            values = form_values(self.client.get("/s/save12/money").get_data(as_text=True))
            before = self.dump()
            field = next(k for k in values if k.startswith("balance-"))
            self.assertIn("where you can undo it", self.post("/s/save12/money", **{**values, field: "123"}))
            edited = self.dump()
            self.assertNotEqual(edited, before)
            first = self.archive.edits("save12")[0]
            self.assertEqual((first["undone"], bool(first["summary"]), str(first["game_date"])[:4]), (False, True, "2025"))
            undo = lambda e: self.post(f"/s/save12/changes/{e['code']}/undo")
            self.assertIn("(put back)", undo(first))
            self.assertEqual(self.dump(), before)
            self.assertIn("already been undone", undo(first))
            second, first = self.archive.edits("save12")
            self.assertEqual((second["undone"], first["undone"]), (False, True))
            undo(second)  # undoing the undo brings the edit back
            self.assertEqual(self.dump(), edited)
            self.assertEqual([e["undone"] for e in self.archive.edits("save12")], [False, True, False])
            page = self.client.get("/s/save12/changes").get_data(as_text=True)
            self.assertEqual((page.count(">Undone<"), page.count(">Undo<")), (1, 2))

    def test_who_can_undo_what(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.panel(tmp)
            values = form_values(self.client.get("/s/save12/money").get_data(as_text=True))
            field = next(k for k in values if k.startswith("balance-"))
            self.post("/s/save12/money", **{**values, field: "123"})
            code = self.archive.edits("save12")[0]["code"]
            self.post("/s/save12/money", **{**values, field: "456"})
            self.assertIn("Can't undo", self.client.get("/s/save12/changes").get_data(as_text=True).replace("&#39;", "'"))
            before = self.path.read_bytes()
            self.assertIn("changed again since", self.post(f"/s/save12/changes/{code}/undo"))
            self.assertEqual(self.client.post(f"/s/save12/changes/{code}/undo").status_code, 403)
            self.assertEqual(self.client.post("/s/save12/changes/nope/undo", data={"token": self.token}).status_code, 404)
            self.assertEqual(self.client.get(f"/s/save12/changes/{code}/undo").status_code, 405)
            self.assertEqual(self.path.read_bytes(), before)
            self.assertEqual(len(self.archive.edits("save12")), 2)  # a refused undo isn't an edit

    def test_a_failed_record_never_stops_a_save(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.panel(tmp)
            values = form_values(self.client.get("/s/save12/money").get_data(as_text=True))
            field = next(k for k in values if k.startswith("balance-"))
            self.archive.record_edit = lambda *a: 1 / 0
            with self.assertLogs("f1mod.panel", "ERROR"):
                page = self.post("/s/save12/money", **{**values, field: "123"})
            self.assertIn("Saved to save12", page)
            self.assertIn("couldn", page)


class RndTests(unittest.TestCase):
    START, TODAY = 45658, 45873

    def setUp(self):
        from f1mod import development, rnd
        self.rnd, self.development = rnd, development
        self.con = open_db()
        self.next_id = 1000

    def tearDown(self):
        self.con.close()

    def design(self, team, part, day, score, season=2025):
        """One design with two stats averaging `score`, plus durability, which mustn't count."""
        self.next_id += 1
        self.con.execute("INSERT INTO Parts_Designs VALUES (?, ?, ?, ?, ?)", (self.next_id, team, part, season, day))
        self.con.executemany("INSERT INTO Parts_Designs_StatValues VALUES (?, ?, ?, 0)",
                             [(self.next_id, 7, score - 50), (self.next_id, 8, score + 50), (self.next_id, 15, 0)])
        return self.next_id

    def add_cars(self):
        for team, score in ((5, 500), (1, 600), (6, 550)):
            for part in range(3, 9):
                design = self.design(team, part, self.START, score)
                self.con.executemany("INSERT INTO Parts_CarLoadout VALUES (?, ?, ?, ?)",
                                     [(team, car, part, design) for car in (1, 2)])
        self.floor = self.design(5, 7, 45700, 560)
        self.design(5, 7, 45750, 620)
        self.design(5, 3, 45750, 530)
        self.design(5, 4, -1, 900)                 # still being designed
        self.design(5, 4, 45760, 100, season=2026)  # next year's car
        self.design(5, 5, -1, 100, season=2026)

    def test_whole_car_steps_up_with_each_finished_design(self):
        self.add_cars()
        data = self.rnd.car_development(self.con)
        self.assertEqual([t["team"] for t in data["teams"]], ["Ferrari", "Williams", "Alpine"])
        alpine = data["you"]
        self.assertEqual([(d, round(v, 2)) for d, v in alpine["points"]],
                         [(self.START, 50.0), (45700, 51.0), (45750, 52.5)])  # two designs on one day are one step
        self.assertEqual((round(alpine["gain"], 2), alpine["upgrades"]), (2.5, 3))
        self.assertEqual(alpine["designing"], {"now": 1, "next": 1})
        self.assertEqual(data["compare"]["team"], "Ferrari")  # the best rival unless one is picked

    def test_newest_design_must_be_on_both_cars(self):
        self.add_cars()
        self.assertEqual(self.rnd.car_development(self.con)["you"]["not_fitted"], 2)  # floor and body
        newest = {3: self.next_id - 3, 7: self.next_id - 4}
        for part, design in newest.items():
            self.con.execute("UPDATE Parts_CarLoadout SET DesignID = ? WHERE TeamID = 5 AND PartType = ? AND LoadoutID = 1",
                             (design, part))
        self.assertEqual(self.rnd.car_development(self.con)["you"]["not_fitted"], 2)  # one car isn't enough
        self.con.execute("UPDATE Parts_CarLoadout SET DesignID = ? WHERE TeamID = 5 AND PartType = 3", (newest[3],))
        self.assertEqual(self.rnd.car_development(self.con)["you"]["not_fitted"], 1)

    def test_one_part_and_a_chosen_rival(self):
        self.add_cars()
        data = self.rnd.car_development(self.con, team=6, part=7)
        self.assertEqual((data["part_name"], data["compare"]["team"]), ("Floor", "Williams"))
        self.assertEqual([round(v, 1) for _, v in data["you"]["points"]], [50.0, 56.0, 62.0])
        rows = data["upgrades"][0]["rows"]
        self.assertEqual([(r["date"], round(r["gain"], 1)) for r in rows],
                         [(date(2025, 4, 3), 6.0), (date(2025, 2, 12), 6.0)])
        self.assertEqual(data["upgrades"][1]["rows"], [])
        # A team or part that doesn't exist falls back to the defaults
        data = self.rnd.car_development(self.con, team=999, part=42)
        self.assertEqual((data["part_name"], data["compare"]["team"]), ("Whole car", "Ferrari"))

    def test_lines_use_team_colours(self):
        self.add_cars()
        self.development.apply_run(self.con, 1)
        data = self.rnd.overview(self.con)
        self.assertEqual({s["name"]: (s["colour"], s["main"]) for s in data["chart"]["series"]},
                         {"Alpine": ("#0093CC", True), "Ferrari": ("#E8002D", True), "Williams": ("#64C4FF", False)})
        self.assertEqual([s["colour"] for s in data["engine_chart"]["series"]], ["#E8002D", "#0093CC"])
        self.assertNotEqual(self.rnd.line_colour("#101010"), "#101010")  # would be invisible on the dark card

    def test_gap_to_the_leader(self):
        self.add_cars()
        for part in range(3, 9):
            self.design(6, part, 45750, 650)  # Williams passes Ferrari on the day Alpine improves too
        data = self.rnd.overview(self.con, gap=True)
        lines = {s["name"]: s["points"] for s in data["chart"]["series"]}
        self.assertEqual(lines, {
            "Ferrari": [[self.START, 0.0], [45750, -5.0]],
            "Williams": [[self.START, -5.0], [45750, 0.0]],
            "Alpine": [[self.START, -10.0], [45700, -9.0], [45750, -12.5]]})
        alpine = data["car"]["you"]
        self.assertEqual((round(alpine["gap_start"], 2), round(alpine["gap_now"], 2)), (-10.0, -12.5))
        self.assertFalse(self.rnd.overview(self.con)["chart"]["gap"])  # the score is still the default

    def test_engine_history(self):
        self.assertEqual(self.rnd.engine_development(self.con)["changes"], 0)
        power = lambda maker: maker["stats"][0]["values"]
        before = self.con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = 10 AND PartStat = 10").fetchone()[0]
        self.development.apply_run(self.con, 1)
        self.development.apply_run(self.con, 2)
        after = self.con.execute("SELECT UnitValue FROM Parts_Designs_StatValues WHERE DesignID = 10 AND PartStat = 10").fetchone()[0]
        data = self.rnd.engine_development(self.con)
        self.assertEqual(data["notes"], ["first recorded", "development run", "development run"])
        renault = next(m for m in data["makers"] if m["name"] == "Renault")
        self.assertAlmostEqual(power(renault)[0], before, 3)
        self.assertAlmostEqual(power(renault)[-1], after, 3)

    def test_engine_history_shows_hand_edits(self):
        self.development.apply_run(self.con, 1)
        self.con.execute("UPDATE Parts_Designs_StatValues SET UnitValue = 99, Value = 950 WHERE DesignID = 10 AND PartStat = 10")
        data = self.rnd.engine_development(self.con)
        renault = next(m for m in data["makers"] if m["name"] == "Renault")
        self.assertEqual((data["notes"][-1], renault["stats"][0]["values"][-1]), ("other change", 99))
        self.assertTrue(all(len(s["values"]) == len(data["labels"]) for m in data["makers"] for s in m["stats"]))

    def test_one_stat(self):
        self.add_cars()  # stat 7 is always 50 points (5.0) below the average
        data = self.rnd.car_development(self.con, stat=7)
        self.assertEqual((data["stat_name"], round(data["you"]["now"], 2)), ("Low-speed downforce", 47.5))
        self.con.execute("DELETE FROM Parts_Designs_StatValues WHERE PartStat = 7 AND DesignID IN "
                         "(SELECT DesignID FROM Parts_Designs WHERE PartType = 3)")
        data = self.rnd.car_development(self.con, stat=7)  # the average of the five parts that still have it
        self.assertEqual(round(data["compare"]["now"], 2), 55.0)
        self.assertNotIn("Body", {r["part"] for r in data["upgrades"][0]["rows"]})
        self.assertIsNone(self.rnd.car_development(self.con, part=3, stat=7)["stat"])  # back to the overall score

    def archive(self):
        from f1mod.archive import Archive
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        return Archive(Path(tmp.name) / "results.sqlite")

    def end_season(self):
        self.con.execute("DELETE FROM Parts_Designs WHERE ValidFrom = 2025 AND PartType > 2")
        self.con.execute("UPDATE Player_State SET CurrentSeason = 2026, Day = 46023")

    def test_past_seasons_are_kept(self):
        self.add_cars()
        archive = self.archive()
        view = lambda **k: self.rnd.overview(self.con, kept=archive.shelf("save12"), **k)
        archive.capture("save12", self.con)
        before = view(season=2025, part=7, stat=8)
        self.con.execute("DELETE FROM Parts_Designs WHERE DesignID = ?", (self.floor,))  # clearing up has begun
        archive.capture("save12", self.con)
        self.end_season()
        for part in range(3, 9):
            self.design(5, part, 46000, 700, season=2026)
        archive.capture("save12", self.con)
        self.assertEqual(view()["car"]["seasons"], [2026, 2025])
        after = view(season=2025, part=7, stat=8)
        self.assertEqual(after["chart"], before["chart"])
        self.assertEqual([u["rows"] for u in after["car"]["upgrades"]], [u["rows"] for u in before["car"]["upgrades"]])
        self.assertFalse(after["car"]["current"])
        self.assertEqual(view()["car"]["you"]["now"], 70.0)

    def test_loading_an_earlier_save_forgets_later_parts(self):
        self.add_cars()
        archive = self.archive()
        archive.capture("save12", self.con)
        self.con.execute("DELETE FROM Parts_Designs WHERE DayCompleted >= 45750 AND ValidFrom = 2025")
        self.con.execute("UPDATE Player_State SET Day = 45720")
        archive.capture("save12", self.con)
        self.assertEqual(max(d["day"] for d in archive.shelf("save12").cars()[2025]["designs"]), 45700)

    def test_every_engine_change_is_recorded(self):
        archive = self.archive()
        steps = lambda: [(s["date"], s["run"], s["makers"][1]["stats"]["0-10"]) for s in archive.shelf("save12").engines()]
        change = lambda power: self.con.execute(
            "UPDATE Parts_Designs_StatValues SET UnitValue = ?1, Value = (?1 - 80) * 50 WHERE DesignID = 10 AND PartStat = 10", (power,))
        archive.capture("save12", self.con)
        archive.capture("save12", self.con)  # nothing changed, nothing added
        self.assertEqual(steps(), [("2025-08-04", None, 80.0)])
        change(90)
        archive.capture("save12", self.con)
        self.development.apply_run(self.con, 1)
        self.development.apply_run(self.con, 2)
        archive.capture("save12", self.con)  # both runs, although it only looked once
        self.assertEqual([run for _, run, _ in steps()], [None, None, 1, 2])
        self.end_season()
        change(85)  # the game's winter changes
        self.con.execute("DROP TABLE F1Mod_DevelopmentLog")
        archive.capture("save12", self.con)
        self.assertEqual(steps()[-1], ("2026-01-01", None, 85.0))
        data = self.rnd.overview(self.con, kept=archive.shelf("save12"), engine_stat="0-10")
        self.assertEqual([y for _, y in data["engine_chart"]["series"][1]["points"]][:2], [80.0, 90.0])
        self.con.execute("UPDATE Player_State SET CurrentSeason = 2025, Day = 45873")
        change(80)  # an earlier save is loaded: the winter hasn't happened
        archive.capture("save12", self.con)
        self.assertEqual((steps()[-1], len(steps())), (("2025-08-04", None, 80.0), 5))

    def test_a_career_in_a_new_slot_brings_its_rnd(self):
        self.add_cars()
        archive = self.archive()
        archive.capture("save12", self.con)
        self.end_season()
        archive.capture("save14", self.con)
        self.assertIn(2025, archive.shelf("save14").cars())
        self.assertEqual([s["season"] for s in archive.shelf("save14").engines()], [2025, 2026])

    def test_what_changed_over_the_winter(self):
        self.add_cars()
        archive = self.archive()
        archive.capture("save12", self.con)
        self.end_season()
        self.con.execute("DELETE FROM Parts_Designs WHERE ValidFrom = 2026")
        for team, score in ((5, 650), (1, 640), (6, 500)):
            for part in range(3, 9):
                self.design(team, part, 46023, score, season=2026)
        self.design(5, 7, 46100, 950, season=2026)  # an upgrade during 2026 isn't a winter change
        self.con.execute("UPDATE Player_State SET Day = 46110")
        power = "UPDATE Parts_Designs_StatValues SET UnitValue = UnitValue + ?1, Value = Value + ?1 * 50 WHERE DesignID = 10 AND PartStat = 10"
        self.con.execute(power, (6,))
        self.development.apply_run(self.con, 1)  # nor is a development run before the panel first looked
        self.con.executemany("INSERT INTO Parts_TeamHistory VALUES (?, ?, ?)",
                             [(2025, 6, 1), (2026, 6, 2), (2025, 1, 1), (2026, 1, 1)])
        archive.capture("save12", self.con)
        shelf = archive.shelf("save12")
        data = self.rnd.compare_seasons(self.con, cars=shelf.cars(), steps=shelf.engines())
        self.assertEqual((data["old"], data["new"], data["start_only"]), (2025, 2026, False))
        alpine = next(r for r in data["teams"] if r["player"])
        self.assertEqual([round(alpine[k], 2) for k in ("old_start", "old_end", "new_start", "during", "winter", "change")],
                         [50.0, 52.5, 65.0, 2.5, 12.5, 15.0])
        self.assertEqual({r["team"]: r["places"] for r in data["teams"]}, {"Alpine": 2, "Ferrari": -1, "Williams": -1, "Lamborghini Racing": None})  # no car, no place
        low = next(s for s in data["stats"] if s["label"] == "Low-speed downforce")
        self.assertEqual((round(low["old_end"], 2), round(low["new_start"], 2)), (47.5, 60.0))
        renault = next(m for m in data["engines"] if m["name"] == "Renault")
        self.assertAlmostEqual(renault["stats"][0]["change"], 6)
        self.assertIn(("Williams", "Ferrari", "Renault"), [(t["team"], t["old"], t["new"]) for t in data["suppliers"]])
        self.assertNotIn("Ferrari", [t["team"] for t in data["suppliers"]])

    def test_2024_is_compared_by_its_starting_cars(self):
        self.add_cars()
        with mock.patch.object(self.rnd, "career_start", return_value=2024):
            data = self.rnd.compare_seasons(self.con)
        alpine = next(r for r in data["teams"] if r["player"])
        self.assertTrue(data["start_only"])
        self.assertEqual((round(alpine["old_start"], 1), alpine["old_end"], alpine["winter"]), (41.7, None, None))
        self.assertEqual(data["engines"], [])  # never guessed

    def test_nothing_to_compare_in_the_first_season(self):
        with mock.patch.object(self.rnd, "career_start", return_value=2025):
            self.assertIsNone(self.rnd.compare_seasons(self.con))

    def test_results_files_from_before_seasons_were_noted(self):
        archive = self.archive()
        archive.capture("save12", self.con)
        with archive._open() as db:
            db.execute("ALTER TABLE SlotEngines DROP COLUMN Season")
        self.assertEqual([s["season"] for s in archive.shelf("save12").engines()], [2025])

    def test_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "save12.sav").write_bytes(make_career_save())
            client = create_app(tmp, check_game=False).test_client()
            page = client.get("/s/save12/rnd?part=x&team=y").get_data(as_text=True)
            self.assertIn("no finished car parts", page)
            self.assertIn("No engine changes yet", page)
            self.assertNotIn('name="season"', page)

    def test_page_for_a_past_season(self):
        self.add_cars()
        snap = self.rnd.car_snapshot(self.con)
        archive = self.archive()
        with archive._open() as db:
            db.execute("INSERT INTO SlotCars VALUES ('save12', 2024, ?)", (json.dumps({**snap, "season": 2024}),))
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "save12.sav").write_bytes(make_career_save())
            client = create_app(tmp, check_game=False, archive=archive).test_client()
            page = client.get("/s/save12/rnd?season=2024&part=7&stat=8&view=gap&engine_stat=0-6").get_data(as_text=True)
            self.assertIn("Floor medium-speed downforce, 2024", page)
            self.assertIn("Gap at end", page)
            self.assertIn("Between seasons", page)
            self.assertIn('action="/s/save12/rnd" class="toolbar', page)  # or the browser jumps to the last #section
            self.assertNotIn("Being designed", page)  # only known for the season in progress
            self.assertIn("no finished car parts", client.get("/s/save12/rnd").get_data(as_text=True))


class EmptySlotTests(unittest.TestCase):
    def test_empty_snapshot_round_trips_and_cant_be_opened(self):
        from f1mod import Save
        db = make_career_db()
        compressed = zlib.compress(db * 2, 6)
        data = b"GVAS" + bytes(60) + struct.pack("<4I", len(compressed), len(db), len(db), 0) + compressed
        save = Save.from_bytes(data)
        self.assertEqual(save.dbs[2], b"")
        self.assertEqual(save.to_bytes(), data)
        with self.assertRaises(ValueError):
            with save.read(3):
                pass


if __name__ == "__main__":
    unittest.main()
