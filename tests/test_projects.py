import json
import os
import sqlite3
import struct
import tempfile
import time
import unittest
import zlib
from pathlib import Path
from unittest import mock

from f1mod import development, projects
from f1mod.archive import Archive
from f1mod.panel import apply_changes, autopilot, create_app, list_saves
from f1mod.queries import career_id
from f1mod.savefile import Save
from test_panel import open_db

POWER, ERS, GEARBOX = (0, 10), (1, 15), (2, 15)


def career(races: int = 12) -> sqlite3.Connection:
    """The test career, run by Renault's works team, with races to come this season."""
    con = open_db()
    con.executescript("DROP TABLE IF EXISTS Finance_Transactions; CREATE TABLE IF NOT EXISTS Save_Weekend (ID INTEGER); DELETE FROM Races; CREATE TABLE Finance_Transactions "
                      "(TeamID INTEGER, Day INTEGER, Value INTEGER, TransactionType INTEGER, Reference INTEGER, AffectsCostCap INTEGER);")
    day, season = con.execute("SELECT Day, CurrentSeason FROM Player_State").fetchone()
    works = con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers WHERE Name = 'Renault'").fetchone()[0]
    con.execute("UPDATE Player SET TeamID = ?", (works,))
    con.execute("DELETE FROM Finance_TeamBalance WHERE TeamID = ?", (works,))
    con.execute("INSERT INTO Finance_TeamBalance VALUES (?, 50000000)", (works,))
    for i in range(races):
        con.execute("INSERT INTO Races (RaceID, SeasonID, Day, State, TrackID) VALUES (?, ?, ?, 0, 1)", (900 + i, season, day + 7 * (i + 1)))
    con.commit()
    return con


def race(con: sqlite3.Connection, count: int = 1) -> None:
    for race_id, day in con.execute("SELECT RaceID, Day FROM Races WHERE State = 0 ORDER BY Day LIMIT ?", (count,)).fetchall():
        con.execute("UPDATE Races SET State = 2 WHERE RaceID = ?", (race_id,))
        con.execute("UPDATE Player_State SET Day = ?", (day + 1,))


def start(part=0, stat=10, push="safe", day=0, seed=1) -> dict:
    return {"kind": "start", "part": part, "stat": stat, "push": push, "day": day or 10**6, "seed": seed}


class ProjectTests(unittest.TestCase):
    def setUp(self):
        self.con = career()
        self.addCleanup(self.con.close)
        self.mine = projects.player_maker(self.con)

    def stat(self, key, maker=None):
        design = dict((m, d) for m, _, d in development.makers(self.con))[maker or self.mine][key[0]]
        return development._stat(self.con, design, key[1])[0]

    def balance(self):
        return projects.view(self.con)["balance"]

    def test_a_project_costs_money_takes_races_and_then_improves_the_part(self):
        before = self.stat(POWER)
        done, problems = projects.apply_choices(self.con, [start()])
        self.assertEqual((problems, self.balance()), ([], 45_000_000))
        self.assertEqual(self.con.execute("SELECT Value, TransactionType FROM Finance_Transactions").fetchall(), [(-5_000_000, 0)])
        race(self.con, 2)
        projects.advance(self.con, 1)
        self.assertEqual(self.stat(POWER), before)
        race(self.con)
        projects.advance(self.con, 1)
        self.assertGreater(self.stat(POWER), before)
        self.assertEqual(projects.view(self.con)["parts"][0]["project"], None)

    def test_races_played_in_one_go_or_one_by_one_finish_the_same_project(self):
        other = career()
        self.addCleanup(other.close)
        for con in (self.con, other):
            projects.apply_choices(con, [start(seed=9)])
        for _ in range(4):
            race(self.con)
            projects.advance(self.con, 1)
        race(other, 4)
        projects.advance(other, 1)
        row = "SELECT EndDay, Before, After FROM F1Mod_EngineProjects WHERE ManufacturerID = ? AND Status = 'done'"
        self.assertEqual(self.con.execute(row, (self.mine,)).fetchall(), other.execute(row, (self.mine,)).fetchall())

    def test_results_stay_within_what_the_page_promised_most_of_the_time(self):
        low, high = projects.expected(self.con, self.mine, *POWER, "safe", "development")
        inside, before = 0, self.stat(POWER)
        for seed in range(100):
            self.con.execute("SAVEPOINT t")
            projects.apply_choices(self.con, [start(seed=seed)])
            race(self.con, 3)
            projects.advance(self.con, 1)
            inside += low - 0.05 <= self.stat(POWER) - before <= high + 0.05
            self.con.execute("ROLLBACK TO t")
        self.assertGreater(inside, 75)

    def test_the_cap_holds_for_everyone(self):
        _, problems = projects.apply_choices(self.con, [{"kind": "cap", "value": 12_000_000}, start(push="aggressive"), start(push="normal")])
        self.assertEqual(len(problems), 1)
        self.assertIn("cost cap", problems[0])
        for _ in range(12):
            race(self.con)
            projects.advance(self.con, 3)
        for maker in projects.view(self.con)["everyone"]:
            self.assertLessEqual(maker["spent"], 12_000_000)

    def test_rivals_develop_too_and_customers_get_it_a_race_later(self):
        projects.apply_choices(self.con, [start()])
        projects.advance(self.con, 1)
        rivals = [m for m in projects.view(self.con)["everyone"] if not m["yours"]]
        self.assertTrue(all(m["running"] for m in rivals))
        self.con.execute("DELETE FROM F1Mod_EngineProjects WHERE ManufacturerID != ?", (self.mine,))
        behind = len(development.customers_behind(self.con))
        race(self.con)
        projects.advance(self.con, 1)
        self.assertEqual(development.customers_behind(self.con), [], f"{behind} were behind")

    def test_only_one_project_per_part_and_only_real_ones(self):
        projects.apply_choices(self.con, [start()])
        for bad in (start(), start(part=0, stat=15), start(push="huge"), {"kind": "start"}, {"kind": "what"}, {"kind": "cancel", "project": 99}):
            done, problems = projects.apply_choices(self.con, [bad])
            self.assertEqual((done, len(problems)), ([], 1), bad)
        self.assertEqual(self.balance(), 45_000_000)

    def test_the_cap_is_the_real_one_until_you_set_your_own(self):
        self.assertEqual([projects.cap(self.con, s) for s in (2024, 2025, 2026, 2030)], [95_000_000, 95_000_000, 130_000_000, 130_000_000])
        projects.apply_choices(self.con, [{"kind": "cap", "value": 60_000_000}])
        self.assertEqual([projects.cap(self.con, s) for s in (2025, 2026)], [60_000_000, 60_000_000])

    def test_cancelling_before_a_race_gives_everything_back(self):
        projects.apply_choices(self.con, [start()])
        projects.apply_choices(self.con, [{"kind": "cancel", "project": 1}])
        self.assertEqual(self.balance(), 50_000_000)

    def test_cancelling_gives_half_back(self):
        projects.apply_choices(self.con, [start()])
        race(self.con)
        projects.apply_choices(self.con, [{"kind": "cancel", "project": 1}])
        self.assertEqual(self.balance(), 47_500_000)
        self.assertEqual(projects.spent(self.con, self.mine, projects.view(self.con)["season"]), 2_500_000)

    def test_a_freeze_stops_performance_work_and_returns_the_money(self):
        projects.apply_choices(self.con, [start(), start(part=1, stat=15)])
        season = projects.view(self.con)["season"]
        projects.apply_choices(self.con, [{"kind": "era", "season": season, "era": "freeze"}])
        self.assertEqual(projects.apply_choices(self.con, [start(part=0, stat=6)])[0], [])
        race(self.con)
        projects.advance(self.con, 1)
        view = projects.view(self.con)
        self.assertIsNone(view["parts"][0]["project"])
        self.assertIsNotNone(view["parts"][1]["project"])
        self.assertEqual(self.balance(), 50_000_000 - projects.cost(1, "safe"))

    def test_minor_changes_mean_smaller_gains(self):
        normal, minor = (projects._mean_gain(self.con, self.mine, *POWER, "normal", era)[0] for era in ("development", "minor"))
        self.assertAlmostEqual(minor, normal * 0.6)

    def test_an_overhaul_waits_for_a_new_season_then_gives_everyone_a_new_engine(self):
        season = projects.view(self.con)["season"]
        self.assertEqual(len(projects.apply_choices(self.con, [{"kind": "era", "season": season, "era": "newregs"}])[1]), 1)
        projects.apply_choices(self.con, [start(), {"kind": "era", "season": season + 1, "era": "newregs"}])
        self.con.execute("UPDATE Player_State SET CurrentSeason = CurrentSeason + 1, Day = Day + 365")
        self.con.execute("INSERT INTO Parts_TeamHistory SELECT SeasonID + 1, TeamID, EngineManufacturer FROM Parts_TeamHistory WHERE SeasonID = ?", (season,))
        projects.advance(self.con, 1)
        self.assertFalse(development.reset_due(self.con))
        self.assertEqual(self.balance(), 50_000_000)  # work on the old engine is refunded
        self.assertEqual(self.con.execute("SELECT DISTINCT Note FROM F1Mod_DevelopmentLog").fetchall(), [("new regulations",)])

    def test_customers_of_a_supplier_cant_develop(self):
        works = {t for t, in self.con.execute("SELECT TeamID FROM Parts_Enum_EngineManufacturers")}
        other = next(t for t, in self.con.execute("SELECT TeamID FROM Teams WHERE Formula = 1") if t not in works)
        self.con.execute("UPDATE Player SET TeamID = ?", (other,))
        self.assertEqual(projects.view(self.con)["parts"], [])
        self.assertIn("works team", projects.apply_choices(self.con, [start()])[1][0])

    def test_nothing_happens_in_careers_that_dont_use_them(self):
        before = list(self.con.iterdump())
        race(self.con, 0)
        self.assertFalse(projects.due(self.con))
        self.assertEqual(projects.advance(self.con, 1), [])
        projects.view(self.con)
        self.assertEqual(list(self.con.iterdump()), before)

    def test_turning_it_off_stops_everything(self):
        projects.apply_choices(self.con, [start()])
        projects.advance(self.con, 1)
        projects.turn_off(self.con)
        self.assertEqual(self.balance(), 50_000_000)
        race(self.con, 5)
        self.assertFalse(projects.due(self.con))
        projects.apply_choices(self.con, [start()])
        self.assertTrue(projects.due(self.con))


def as_save(con: sqlite3.Connection) -> bytes:
    con.commit()
    db = con.serialize()
    packed = zlib.compress(db * 3, 6)
    return b"GVAS" + bytes(60) + struct.pack("<4I", len(packed), len(db), len(db), len(db)) + packed


class AutopilotTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saves, self.work = Path(tmp.name) / "saves", Path(tmp.name) / "work"
        self.saves.mkdir()
        self.con = career()
        self.addCleanup(self.con.close)
        self.career = career_id(self.con)
        self.write("autosave")
        self.choices = autopilot.Choices(self.work / "engine-choices.json")
        self.archive = Archive(self.work / "results.sqlite")
        self.client = create_app(self.saves, backup_dir=self.work / "backups", check_game=False, archive=self.archive, choices=self.choices).test_client()

    def write(self, slot, age=60):
        path = self.saves / f"{slot}.sav"
        path.write_bytes(as_save(self.con))
        os.utime(path, (time.time() - age,) * 2)

    def run_once(self, **options):
        return autopilot.run_once(self.choices, self.saves, self.work / "backups", list_saves(self.saves, {})[0], apply_changes, self.archive,
                                  **{"check_game": False, **options})

    def choose(self, origin="", **choice):
        return self.client.post("/ingame/choose", data=json.dumps(choice), headers={"Origin": origin} if origin else {})

    def programme(self, slot="autosave"):
        with Save.load(self.saves / f"{slot}.sav").read() as con:
            return projects.view(con)

    def test_a_choice_shows_at_once_but_waits_for_the_game_to_close(self):
        file = (self.saves / "autosave.sav").read_bytes()
        reply = self.choose(kind="start", part=0, stat=10, push="normal").get_json()["programme"]
        self.assertTrue(reply["parts"][0]["project"]["waiting"])
        self.assertEqual((reply["balance"], len(reply["waiting"])), (40_000_000, 1))
        with mock.patch.object(autopilot, "game_running", return_value=True):
            self.assertEqual(self.run_once(check_game=True), [])
        self.assertEqual((self.saves / "autosave.sav").read_bytes(), file)
        self.assertEqual(self.run_once(), ["autosave"])
        self.assertEqual(self.programme()["balance"], 40_000_000)
        self.assertEqual(self.choices.waiting(self.career), [])
        self.assertEqual(self.run_once(), [])  # and not twice

    def test_only_the_newest_save_of_the_career_changes(self):
        self.write("save13", age=5000)
        other = (self.saves / "save13.sav").read_bytes()
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.assertEqual(self.run_once(), ["autosave"])
        self.assertEqual((self.saves / "save13.sav").read_bytes(), other)

    def test_a_save_still_being_written_is_left_alone(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.write("autosave", age=1)
        self.assertEqual(self.run_once(), [])
        self.assertEqual(self.run_once(settle=0), ["autosave"])

    def test_a_save_from_the_middle_of_a_race_weekend_waits(self):
        self.con.execute("INSERT INTO Save_Weekend VALUES (1)")
        self.write("autosave")
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.assertEqual(self.run_once(), [])
        self.con.execute("DELETE FROM Save_Weekend")
        self.write("autosave", age=50)
        self.assertEqual(self.run_once(), ["autosave"])

    def test_races_move_projects_on_without_any_new_choice(self):
        self.choose(kind="start", part=0, stat=10, push="safe")
        self.run_once()
        with Save.load(self.saves / "autosave.sav").read() as con:
            con.backup(self.con)
        race(self.con, 3)
        self.write("autosave")
        self.assertEqual(self.run_once(), ["autosave"])
        self.assertIsNone(self.programme()["parts"][0]["project"])

    def test_it_can_be_undone_and_isnt_redone_by_itself(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.run_once()
        page = self.client.get("/s/autosave/changes").get_data(as_text=True)
        self.assertIn("Your choices in the game", page)
        token = page.split('name="token" value="')[1].split('"')[0]
        self.client.post(f"/s/autosave/changes/{self.archive.edits('autosave')[0]['code']}/undo", data={"token": token})
        self.assertEqual((self.programme()["balance"], self.programme()["on"]), (50_000_000, False))
        self.assertEqual(self.run_once(), [])

    def test_choices_can_be_changed_or_taken_back(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.choose(kind="start", part=0, stat=10, push="safe")
        waiting = self.choices.waiting(self.career)
        self.assertEqual([c["push"] for c in waiting], ["safe"])
        reply = self.choose(kind="forget", id=waiting[0]["id"]).get_json()["programme"]
        self.assertEqual((reply["waiting"], reply["balance"]), ([], 50_000_000))

    def test_impossible_choices_are_explained_and_not_kept(self):
        self.choose(kind="cap", value=1_000_000)
        for bad in ({"kind": "start", "part": 0, "stat": 10, "push": "normal"}, {"kind": "start", "part": 7, "stat": 1, "push": "safe"}, {"kind": "cap"},
                    {"kind": "cap", "value": True}, {"kind": "cap", "value": -5}, {"kind": "era", "season": 2050, "era": "freeze"}, {"kind": "zzz"}):
            reply = self.choose(**bad)
            self.assertEqual((reply.status_code, len(reply.get_json()["programme"]["problems"])), (200, 1), bad)
        self.assertEqual(len(self.choices.waiting(self.career)), 1)

    def test_websites_cant_choose_anything(self):
        self.assertEqual(self.choose(origin="https://example.com", kind="cap", value=1).status_code, 403)
        self.assertEqual(self.client.post("/ingame/choose", data="x" * 5000).status_code, 413)
        self.assertEqual(self.client.post("/ingame/choose", data="not json").status_code, 400)
        self.assertEqual(self.choices.waiting(self.career), [])

    def test_a_damaged_choices_file_is_put_aside(self):
        self.choices.path.parent.mkdir(parents=True, exist_ok=True)
        self.choices.path.write_text("{oops")
        self.assertEqual(self.choices.waiting(self.career), [])
        self.assertTrue(self.choices.path.with_suffix(".damaged").exists())

    def test_the_panel_lists_projects_and_can_turn_them_off(self):
        self.choose(kind="start", part=0, stat=10, push="normal")
        self.assertIn("Waiting for the game to close", self.client.get("/s/autosave/development").get_data(as_text=True))
        self.run_once()
        page = self.client.get("/s/autosave/development").get_data(as_text=True)
        self.assertIn("Turn off engine projects", page)
        self.client.post("/s/autosave/development/projects/off", data={"token": page.split('name="token" value="')[1].split('"')[0]})
        self.assertFalse(self.programme()["on"])


if __name__ == "__main__":
    unittest.main()
