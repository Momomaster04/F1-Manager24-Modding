import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from f1mod import development, ingame
from f1mod.panel import create_app
from f1mod.safety import GameRunningError
from test_panel import make_career_save, open_db

MOUNT = "../../../F1Manager24/Content/UIGameface/"
SCRIPT = b'define(["require"], function () { "original"; });'


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.game = Path(self.tmp.name)
        self.paks = self.game / "F1Manager24" / "Content" / "Paks"
        (self.paks / "Mentality" / "UI").mkdir(parents=True)
        self.source = self.paks / "Mentality" / "UI" / "UI_P.pak"
        self.source.write_bytes(ingame.build_pak(MOUNT, [("css/a.css", b"a"), (ingame.HOST_SCRIPT, SCRIPT)]))

    def installed(self) -> list:
        return ingame.read_pak(ingame.mods_folder(self.game) / ingame.MOD_FILE)[1]

    def test_a_mod_file_reads_back_the_same(self):
        self.assertEqual(ingame.read_pak(self.source), (MOUNT, [("css/a.css", b"a"), (ingame.HOST_SCRIPT, SCRIPT)]))

    def test_other_files_are_not_read_as_mods(self):
        for data in (b"", b"short", b"x" * 500, self.source.read_bytes()[:-1]):
            (self.paks / "other.pak").write_bytes(data)
            self.assertIsNone(ingame.read_pak(self.paks / "other.pak"))

    def test_install_adds_the_page_to_the_end_of_the_menu_script(self):
        target, source = ingame.install(self.game, check_game=False)
        self.assertEqual((target.name, source), (ingame.MOD_FILE, self.source))
        (name, script), = self.installed()
        self.assertEqual(name, ingame.HOST_SCRIPT)
        self.assertTrue(script.startswith(SCRIPT + b"\n"))
        self.assertIn(b"/ingame/engines.json", script)

    def test_installing_again_does_not_add_the_page_twice(self):
        ingame.install(self.game, check_game=False)
        first = self.installed()
        ingame.install(self.game, check_game=False)
        self.assertEqual(self.installed(), first)
        self.assertEqual(first[0][1].count(ingame.MARK.encode()), 1)

    def test_remove_leaves_the_other_mods_alone(self):
        before = self.source.read_bytes()
        ingame.install(self.game, check_game=False)
        self.assertTrue(ingame.remove(self.game, check_game=False))
        self.assertFalse(ingame.remove(self.game, check_game=False))
        self.assertEqual([p.name for p in self.paks.rglob("*") if p.is_file()], ["UI_P.pak"])
        self.assertEqual(self.source.read_bytes(), before)

    def test_nothing_is_changed_while_the_game_runs(self):
        with mock.patch.object(ingame, "game_running", return_value=True):
            for action in (ingame.install, ingame.remove):
                with self.assertRaises(GameRunningError):
                    action(self.game)
        self.assertFalse(ingame.mods_folder(self.game).exists())

    def test_a_missing_menu_script_is_explained(self):
        self.source.unlink()
        with self.assertRaisesRegex(FileNotFoundError, "mentality mod"):
            ingame.install(self.game, check_game=False)


class EnginePageTests(unittest.TestCase):
    def test_every_maker_is_shown_with_who_they_supply(self):
        con = open_db()
        data = ingame.engine_page(con)
        names = [n for n, in con.execute("SELECT Name FROM Parts_Enum_EngineManufacturers ORDER BY Value")]
        self.assertEqual([m["name"] for m in data["makers"]], names)
        self.assertEqual(sum(m["yours"] for m in data["makers"]), 1)
        self.assertEqual((data["era"], data["runs"]), ("Frozen", []))
        teams = [t["name"] for m in data["makers"] for t in m["supplies"]]
        self.assertEqual(len(teams), len(set(teams)))
        for m in data["makers"]:
            self.assertEqual(m["supplies"][0]["name"], m["works"])
            self.assertEqual([s["label"] for s in m["stats"]], [s[2] for s in ingame.STATS])
            self.assertTrue(all(s["bar"] is None or 0 <= s["bar"] <= 1 for s in m["stats"]))

    def test_the_latest_run_is_shown_as_changes(self):
        con = open_db()
        before = ingame.engine_page(con)
        development.apply_run(con, seed=3)
        after = ingame.engine_page(con)
        self.assertEqual(len(after["runs"]), 1)
        changed = 0
        for old, new, run in zip(before["makers"], after["makers"], after["runs"][0]["makers"]):
            for a, b in zip(old["stats"], new["stats"]):
                self.assertEqual(run.get(b["label"], 0), b["change"])
                if a["value"] is not None:
                    self.assertAlmostEqual(b["value"] - a["value"], b["change"], delta=0.11)
                changed += bool(b["change"])
        self.assertTrue(changed)

    def test_the_game_gets_the_save_written_last(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = create_app(tmp, check_game=False).test_client()
            empty = client.get("/ingame/engines.json")
            self.assertEqual((empty.status_code, "error" in empty.json), (404, True))
            for slot, when in (("save1", 2000), ("autosave", 3000), ("save2", 1000)):
                path = Path(tmp) / f"{slot}.sav"
                path.write_bytes(make_career_save())
                os.utime(path, (when, when))
            reply = client.get("/ingame/engines.json?t=1")
            self.assertEqual((reply.status_code, reply.json["slot"]), (200, "autosave"))
            self.assertEqual(reply.headers["Access-Control-Allow-Origin"], "*")

    def test_the_screen_recorder_is_only_added_when_asked_for(self):
        with tempfile.TemporaryDirectory() as tmp:
            paks = Path(tmp)
            (paks / "ui.pak").write_bytes(ingame.build_pak(MOUNT, [(ingame.HOST_SCRIPT, SCRIPT)]))
            plain, recording = (ingame.build_mod(paks, record)[0] for record in (False, True))
        self.assertNotIn(b"/ingame/screen", plain)
        self.assertIn(b"/ingame/supplier", plain)
        self.assertIn(b"/ingame/screen", recording)
        self.assertIn(b"/ingame/engines.json", recording)

    def test_the_start_menu_page_is_the_games_own_with_our_script_added(self):
        page = "<!DOCTYPE html>\n<html>\n<script src=\"js/game.js\"></script>\n</html>\n"
        with tempfile.TemporaryDirectory() as tmp:
            screens, paks = Path(tmp) / "screens", Path(tmp) / "paks"
            for folder in (screens, paks):
                folder.mkdir()
            self.assertIsNone(ingame.recorded_start_page(screens))
            (screens / "001.json").write_text(json.dumps({"file": "FrontEnd.html", "text": page}), encoding="utf-8")
            (screens / "002.json").write_text("not json", encoding="utf-8")
            (screens / "004.json").write_text(json.dumps({"file": "FrontEnd.html", "text": ingame.add_to_page(page, "ours();")}), encoding="utf-8")
            (screens / "003.json").write_text(json.dumps({"parts": ["Home_root"]}), encoding="utf-8")
            self.assertEqual(ingame.recorded_start_page(screens), page)
            (paks / "ui.pak").write_bytes(ingame.build_pak(MOUNT, [(ingame.HOST_SCRIPT, SCRIPT)]))
            out = Path(tmp) / "ours.pak"
            out.write_bytes(ingame.build_mod(paks, True, page)[0])
            mount, files = ingame.read_pak(out)
            plain = ingame.build_mod(paks, False, page)[0]
        self.assertEqual((mount, [n for n, _ in files]), (MOUNT, [ingame.HOST_SCRIPT, "FrontEnd.html"]))
        ours = files[1][1].decode()
        self.assertTrue(ours.startswith(page.split("</html>")[0]))
        self.assertTrue(ours.rstrip().endswith("</html>"))
        self.assertIn("__f1modRecorder", ours)
        self.assertIn(b"FrontEnd.html", plain)  # an ordinary install has the engine cards there, and no recorder
        self.assertNotIn(b"__f1modRecorder", plain)

    def test_recorded_screens_are_kept_one_by_one(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = create_app(Path(tmp), backup_dir=Path(tmp) / "work" / "backups", check_game=False).test_client()
            for body in ('{"parts": ["a"]}', '{"parts": ["b"]}'):
                self.assertEqual(client.post("/ingame/screen", data=body, headers={"Origin": "coui://ui"}).status_code, 204)
            self.assertEqual(client.post("/ingame/screen", data="x", headers={"Origin": "https://example.com"}).status_code, 403)
            kept = [p.read_text(encoding="utf-8") for p in sorted((Path(tmp) / "work" / "screens").iterdir())]
        self.assertEqual(kept, ['{"parts": ["a"]}', '{"parts": ["b"]}'])

    def test_a_report_is_taken_from_the_game_but_not_from_websites(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = create_app(tmp, backup_dir=Path(tmp) / "work" / "backups", check_game=False).test_client()
            report = Path(tmp) / "work" / "ingame-report.txt"

            def send(origin, body="{}"):
                return client.post("/ingame/report", data=body, headers={"Origin": origin} if origin else {}).status_code
            self.assertEqual(send("https://example.com"), 403)
            self.assertEqual(send("http://127.0.0.1.example.com"), 403)
            self.assertEqual(send("", "x" * 300_000), 413)
            self.assertFalse(report.exists())
            for origin in ("", "coui://uiresources", "null"):
                self.assertEqual(send(origin, '{"found": true}'), 204)
            self.assertIn('{"found": true}', report.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
