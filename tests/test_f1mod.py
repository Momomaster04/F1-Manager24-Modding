"""Tests run against a small fake save, so no real game files are needed.

Run from the repo root: python -m unittest discover tests
"""
import sqlite3
import struct
import tempfile
import unittest
import zlib
from pathlib import Path

from f1mod import Save, diff_databases, install_save
from f1mod.edits import set_part_stat

HEADER = b"GVAS\x03\x00\x00\x00" + b"++volta24+game+1.1\x00" + bytes(64)


def make_db(power: float) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "db.sqlite"
        con = sqlite3.connect(path)
        con.execute("CREATE TABLE Parts_Designs_StatValues (DesignID INTEGER, PartStat INTEGER, "
                    "Value REAL, UnitValue REAL, PRIMARY KEY (DesignID, PartStat))")
        con.execute("CREATE TABLE Teams (TeamID INTEGER PRIMARY KEY, TeamName TEXT)")
        con.executemany("INSERT INTO Parts_Designs_StatValues VALUES (?, ?, ?, ?)",
                        [(10, 10, 0, power), (10, 6, 1000, 100)])
        con.executemany("INSERT INTO Teams VALUES (?, ?)", [(5, "Alpine"), (1, "Ferrari")])
        con.commit()
        con.close()
        return path.read_bytes()


def make_save_bytes() -> bytes:
    dbs = [make_db(80), make_db(80), make_db(75)]
    compressed = zlib.compress(b"".join(dbs), 6)
    return HEADER + struct.pack("<4I", len(compressed), *(len(d) for d in dbs)) + compressed


class SaveFileTests(unittest.TestCase):
    def test_round_trip_is_byte_identical(self):
        data = make_save_bytes()
        self.assertEqual(Save.from_bytes(data).to_bytes(), data)

    def test_header_and_databases_split_correctly(self):
        save = Save.from_bytes(make_save_bytes())
        self.assertEqual(save.header, HEADER)
        with save.read(3) as con:
            self.assertEqual(con.execute("SELECT UnitValue FROM Parts_Designs_StatValues "
                                         "WHERE DesignID = 10 AND PartStat = 10").fetchone()[0], 75)

    def test_write_refuses_to_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out.sav"
            out.write_bytes(b"existing")
            with self.assertRaises(FileExistsError):
                Save.from_bytes(make_save_bytes()).write(out)
            self.assertEqual(out.read_bytes(), b"existing")

    def test_edit_is_stored_back(self):
        save = Save.from_bytes(make_save_bytes())
        with save.edit() as con:
            self.assertEqual(set_part_stat(con, 10, 10, 90, 500), (80, 0))
        reloaded = Save.from_bytes(save.to_bytes())
        with reloaded.read() as con:
            self.assertEqual(con.execute("SELECT UnitValue, Value FROM Parts_Designs_StatValues "
                                         "WHERE DesignID = 10 AND PartStat = 10").fetchone(), (90, 500))

    def test_failed_edit_is_thrown_away(self):
        save = Save.from_bytes(make_save_bytes())
        original = save.dbs[0]
        with self.assertRaises(ValueError):
            with save.edit() as con:
                set_part_stat(con, 10, 10, 90, 500)
                set_part_stat(con, 999, 10, 1, 1)  # no such design
        self.assertEqual(save.dbs[0], original)

    def test_edit_leaves_snapshots_alone(self):
        save = Save.from_bytes(make_save_bytes())
        snapshots = save.dbs[1:]
        with save.edit() as con:
            set_part_stat(con, 10, 10, 90, 500)
        self.assertEqual(save.dbs[1:], snapshots)


class DiffTests(unittest.TestCase):
    def test_reports_only_the_changed_row(self):
        before = Save.from_bytes(make_save_bytes())
        after = Save.from_bytes(make_save_bytes())
        with after.edit() as con:
            set_part_stat(con, 10, 10, 90, 500)
        with before.read() as a, after.read() as b:
            diffs = diff_databases(a, b)
        self.assertEqual(len(diffs), 1)
        self.assertEqual(diffs[0].table, "Parts_Designs_StatValues")
        self.assertEqual(diffs[0].removed, [(10, 10, 0, 80)])
        self.assertEqual(diffs[0].added, [(10, 10, 500, 90)])

    def test_no_changes(self):
        save = Save.from_bytes(make_save_bytes())
        with save.read() as a, save.read() as b:
            self.assertEqual(diff_databases(a, b), [])


class InstallTests(unittest.TestCase):
    def test_backs_up_then_installs(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            save_dir, backups = tmp / "SaveGames", tmp / "backups"
            save_dir.mkdir()
            (save_dir / "save12.sav").write_bytes(b"old test save")
            (save_dir / "save13.sav").write_bytes(b"real career")
            new = tmp / "new.sav"
            new.write_bytes(make_save_bytes())

            backup = install_save(new, "save12", save_dir, backups, check_game=False)

            self.assertEqual((save_dir / "save12.sav").read_bytes(), new.read_bytes())
            self.assertEqual((save_dir / "save13.sav").read_bytes(), b"real career")
            self.assertEqual((backup / "save12.sav").read_bytes(), b"old test save")
            self.assertEqual((backup / "save13.sav").read_bytes(), b"real career")
            self.assertEqual(sorted(p.name for p in save_dir.iterdir()), ["save12.sav", "save13.sav"])


if __name__ == "__main__":
    unittest.main()
