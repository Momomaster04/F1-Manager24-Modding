"""Tests for our cards on the engine supplier screen, and for names and prices reaching both menus in the game."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import f1mod.panel as panel
from f1mod import Save, contracts, development, programme, projects
from f1mod.panel import apply_changes, autopilot, create_app, list_saves
from f1mod.queries import career_id
from test_lineup import grid
from test_panel import form_values
from test_projects import as_save, serial

M = 1_000_000


class SupplierScreenTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saves, self.work = Path(tmp.name) / "saves", Path(tmp.name) / "work"
        self.saves.mkdir()
        self.choices = autopilot.Choices(self.work / "engine-choices.json")
        self.client = create_app(self.saves, backup_dir=self.work / "backups", choices=self.choices).test_client()
        self.playing(False)

    def playing(self, yes):
        for where in (panel, autopilot, panel.install_save.__globals__):
            name = "game_running"
            patch = mock.patch.dict(where, {name: lambda: yes}) if isinstance(where, dict) else mock.patch.object(where, name, lambda: yes)
            patch.start()
            self.addCleanup(patch.stop)

    def new_career(self, slot="autosave", player=6, age=60):
        con = grid(player=player, races=12)
        con.execute("CREATE TABLE IF NOT EXISTS Save_Weekend (ID INTEGER)")
        con.commit()
        self.career = career_id(con)
        path = self.saves / f"{slot}.sav"
        path.write_bytes(as_save(con))
        con.close()
        os.utime(path, (time.time() - age,) * 2)

    def close_game(self):
        self.playing(False)
        for path in self.saves.glob("*.sav"):
            os.utime(path, (time.time() - 60,) * 2)
        return autopilot.run_once(self.choices, self.saves, self.work / "backups", list_saves(self.saves, {})[0], apply_changes)

    def screen(self, page="start"):
        return self.client.get(f"/ingame/supplier.json?page={page}").get_json()

    def pick(self, partner=None, on=True, page="start"):
        return self.client.post("/ingame/supplier", json={"page": page, "on": on, "partner": partner}).get_json()

    def menu(self):
        return self.client.get("/ingame/engines.json").get_json()

    def read(self, view, slot="autosave"):
        with Save.load(self.saves / f"{slot}.sav").read() as con:
            return view(con)

    def post(self, page, **changes):
        values = form_values(self.client.get("/new-career" if page == "new-career" else "/s/autosave/engine").get_data(as_text=True))
        return self.client.post("/new-career" if page == "new-career" else f"/s/autosave/engine/{page}", data={**values, **changes}, follow_redirects=True).get_data(as_text=True)

    def plan_before_it_exists(self, partner):
        self.pick(partner)
        self.choices.set_new_career(plan={**self.choices.new_career()["plan"], "at": time.time() - 600})  # some time before the save was written

    def test_a_card_can_be_picked_and_let_go(self):
        self.assertIsNone(self.screen()["chosen"])
        self.assertEqual(self.pick("Porsche")["chosen"], {"partner": "Porsche"})
        self.assertEqual(self.pick()["chosen"], {"partner": None})
        self.assertIsNone(self.pick(on=False)["chosen"])
        self.assertEqual((self.screen()["debut"], self.screen()["seasons"]), (2026, 2))

    def test_the_new_career_starts_with_the_engine_that_was_picked(self):
        self.plan_before_it_exists("Porsche")
        self.new_career()
        self.playing(True)
        shown = self.menu()["programme"]  # at once, with the game still open
        self.assertEqual((shown["own"]["mine"]["partner"], shown["own"]["mine"]["debut"]), ("Porsche", 2026))
        self.assertEqual(self.close_game(), ["autosave"])
        self.assertEqual(self.read(lambda con: programme.partner_of(con, programme.player_builder(con))), "Porsche")
        self.assertIsNone(self.screen()["chosen"])  # only for that one career
        self.assertEqual([b[1] for b in self.read(development.builders)][:2], ["Honda", "Audi"])

    def test_a_career_from_before_isnt_a_new_one(self):
        self.new_career()
        self.plan_before_it_exists("BMW")
        self.close_game()
        self.assertIsNone(self.read(programme.player_builder))
        self.assertEqual(self.screen()["chosen"], {"partner": "BMW"})

    def test_a_team_with_its_own_engine_is_told_why_it_cant(self):
        self.plan_before_it_exists("BMW")
        self.new_career(player=1)
        self.assertIn("You already have your own engine: Ferrari", self.menu()["programme"]["problems"])

    def test_prices_changed_with_the_game_open_show_in_both_menus(self):
        self.new_career()
        self.playing(True)
        file = (self.saves / "autosave.sav").read_bytes()
        self.assertIn("Noted.", self.post("prices", **{"price-factory": "80", "price-normal": "12"}))
        self.assertEqual((self.saves / "autosave.sav").read_bytes(), file)
        for page in ("start", "career"):
            self.assertEqual(self.screen(page)["costs"]["alone"], {"upfront": 10 * M, "rest": 70 * M})
        self.pick(page="career")
        part = next(t for t in self.menu()["programme"]["targets"] if t["key"] == projects.REGS)["parts"][0]
        self.assertEqual(part["cost"]["normal"], 12 * M)
        self.close_game()
        self.assertEqual(self.read(lambda con: (programme.price(con, "factory"), programme.price(con, "normal"))), (80 * M, 12 * M))

    def test_a_name_changed_with_the_game_open_shows_in_both_menus(self):
        self.new_career()
        self.post("start", partner="", name="Grove Power")
        self.playing(True)
        self.post("name", name="Williams Power")
        self.assertEqual(self.screen("career")["mine"]["name"], "Williams Power")
        reply = self.menu()["programme"]
        self.assertEqual((reply["own"]["mine"]["name"], [m["name"] for m in reply["everyone"] if m["yours"]]), ("Williams Power",) * 1 + (["Williams Power"],))
        self.close_game()
        self.assertEqual(self.read(lambda con: programme.view(con)["own_name"]), "Williams Power")

    def test_the_new_career_page_and_the_cards_are_the_same_thing(self):
        self.assertIn("Saved.", self.post("new-career", engine="Bentley", name="Bentley Power", **{"price-Bentley": "30"}))
        shown = self.screen()
        self.assertEqual((shown["chosen"], shown["name"], shown["partners"][2]["pays"]), ({"partner": "Bentley"}, "Bentley Power", 30 * M))
        self.pick(on=False)
        self.assertIn('value="" id="p-none" checked', self.client.get("/new-career").get_data(as_text=True))
        self.assertIn("Not saved", self.post("new-career", **{"price-upfront": "90"}))
        self.assertEqual(self.client.post("/new-career", data={"engine": ""}).status_code, 403)

    def test_new_careers_start_with_the_new_prices_even_without_an_engine(self):
        self.post("new-career", **{"price-safe": "3"})
        self.new_career()
        self.close_game()
        self.assertEqual(self.read(lambda con: programme.price(con, "safe")), 3 * M)

    def test_picking_and_undoing_during_a_career(self):
        self.new_career()
        self.assertEqual(self.pick("BMW", page="career")["chosen"], {"partner": "BMW"})
        self.assertEqual(self.pick("Porsche", page="career")["chosen"], {"partner": "Porsche"})
        self.client.post("/ingame/choose", json={"kind": "start", "target": projects.REGS, "part": 0, "stat": 10, "push": "safe"})
        self.assertEqual(len(self.choices.waiting(self.career)), 2)
        self.assertIsNone(self.pick(on=False, page="career")["chosen"])
        self.assertEqual(self.choices.waiting(self.career), [])  # its project went with it

    def deal(self, page="career", **what):
        return self.client.post("/ingame/supplier", json={"page": page, **what}).get_json()

    def test_a_deal_picked_before_the_career_starts_goes_into_it(self):
        self.assertEqual([o["years"] for o in self.screen()["deal"]["options"]], [2, 3, 4, 5])
        self.assertEqual(self.deal("start", years=4)["deal"]["years"], 4)
        self.new_career()
        self.close_game()
        self.assertEqual({k: v for k, v in self.read(contracts.deal).items() if k != "maker_id"}, {"maker": "Mercedes", "first": 2024, "last": 2027})
        self.assertIsNone(self.screen()["deal"]["years"])  # only for that one career

    def test_a_deal_can_be_left_and_kept_after_all_in_the_winter(self):
        con = grid(player=6, races=2)
        projects.apply_choices(con, [{"kind": "deal", "years": 3, "season": 2024}])
        projects.advance(con, 1)
        con.execute("CREATE TABLE IF NOT EXISTS Save_Weekend (ID INTEGER)")
        con.execute("UPDATE Races SET State = 2")
        con.execute("UPDATE Player_State SET Day = ?", (serial(2024, 12, 31),))
        con.commit()
        (self.saves / "autosave.sav").write_bytes(as_save(con))
        con.close()
        shown = self.screen("career")["deal"]
        self.assertEqual((shown["locked"], shown["maker"], shown["last"], shown["season"], shown["leave"]), (True, "Mercedes", 2026, 2025, 20 * M))
        self.assertIn("signed with Mercedes", self.deal(years=5)["problem"])
        self.assertTrue(self.screen("career")["deal"]["locked"])
        left = self.deal(leave=True)
        self.assertEqual((left["deal"]["locked"], left["leaving"]), (False, True))
        self.assertEqual(self.deal(years=5)["deal"]["years"], 5)
        self.assertIn("Leave your engine supplier", self.client.get("/s/autosave/engine").get_data(as_text=True))
        self.assertTrue(self.deal(leave=False)["deal"]["locked"])
        self.assertIn("Leave after 2024 for $20", self.client.get("/s/autosave/engine").get_data(as_text=True))

    def test_nonsense_and_websites_are_refused(self):
        for bad in ({"years": 1}, {"years": 6, "page": "start"}, {"leave": 1}, {"on": True, "partner": "Audi"}, {"partner": None}, [1]):
            self.assertEqual(self.client.post("/ingame/supplier", json=bad).status_code, 400)
        self.assertEqual(self.client.post("/ingame/supplier", json={"on": True}, headers={"Origin": "https://example.com"}).status_code, 403)


if __name__ == "__main__":
    unittest.main()
