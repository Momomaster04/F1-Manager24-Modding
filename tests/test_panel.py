"""Tests for the panel's data readers and pages, against a small fake career.

Run from the repo root: python -m unittest discover tests
"""
import sqlite3
import struct
import tempfile
import unittest
import zlib
from datetime import date
from pathlib import Path

from f1mod import queries
from f1mod.panel import create_app

SCHEMA = """
CREATE TABLE Player_State (Day INTEGER, CurrentSeason INTEGER);
CREATE TABLE Player (TeamID INTEGER);
CREATE TABLE Teams (TeamID INTEGER PRIMARY KEY, TeamName TEXT, TeamNameLocKey TEXT, Formula INTEGER);
CREATE TABLE Teams_Colours (ColourID INTEGER PRIMARY KEY, TeamID INTEGER, Colour INTEGER);
CREATE TABLE Parts_Enum_EngineManufacturers (Value INTEGER PRIMARY KEY, Name TEXT, TeamID INTEGER,
    EngineDesignID INTEGER, ErsDesignID INTEGER, GearboxDesignID INTEGER, Cost INTEGER,
    StartOfSeasonUpfrontCost INTEGER, StartOfSeasonMonthlyCost INTEGER, StartOfSeasonMonthlyCostNumMonths INTEGER);
CREATE TABLE Parts_Designs (DesignID INTEGER PRIMARY KEY, TeamID INTEGER, PartType INTEGER);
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
        con.execute("INSERT INTO Player VALUES (5)")
        con.executemany("INSERT INTO Parts_Enum_EngineManufacturers VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
            (1, "Ferrari", 1, 1, 2, 3, 23_000_000, 5_750_000, 1_725_000, 10),
            (2, "Renault", 5, 10, 11, 12, 20_000_000, 5_000_000, 1_500_000, 10),
        ])
        # Master designs (1-3 Ferrari, 10-12 Renault) and engine copies on each car
        con.executemany("INSERT INTO Parts_Designs VALUES (?, ?, ?)", [
            (1, 1, 0), (2, 1, 1), (3, 1, 2), (10, 5, 0), (11, 5, 1), (12, 5, 2),
            (100, 6, 0),   # Williams runs a Ferrari copy, but is recorded as Renault
            (101, 32, 0),  # Lamborghini runs a Ferrari copy, recorded as Ferrari
        ])
        ferrari_engine = [(10, 95), (6, 75), (14, 68)]
        renault_engine = [(10, 80), (6, 100), (14, 73)]
        rows = [(1, s, 0, v) for s, v in ferrari_engine] + [(10, s, 0, v) for s, v in renault_engine]
        rows += [(100, s, 0, v) for s, v in ferrari_engine] + [(101, s, 0, v) for s, v in ferrari_engine]
        rows += [(2, 15, 0, 50), (3, 15, 0, 57), (11, 15, 0, 75), (12, 15, 0, 100)]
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
                         {"season": 2025, "date": date(2025, 8, 4), "team_id": 5, "team": "Alpine"})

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
        for path, expected in (("engines", "Renault"), ("regulations", "Sidepods"), ("money", "-$26.6M")):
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
