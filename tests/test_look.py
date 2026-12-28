import unittest

from f1mod import home
from f1mod.panel import create_app
from f1mod.panel.look import CARD, INSIDE, TABS, contrast, shades, tabs
from test_panel import open_db


def parts(colour):
    return dict(p.split(": ") for p in shades(colour).split("; "))


class LookTests(unittest.TestCase):
    def test_text_is_readable_in_any_team_colour(self):
        for colour in ("#000000", "#FFFFFF", "#0093CC", "#27F4D2", "#FF8000", "#525261", "#FFCC00", "#E8002D", "#00008B", None):
            c = parts(colour)
            self.assertGreaterEqual(contrast(c["--bright"], CARD), 4.5, colour)
            self.assertGreaterEqual(contrast(c["--on-team"], c["--team"]), 3, colour)
            self.assertGreaterEqual(contrast("#F4F5F7", c["--deep"]), 4.5, colour)

    def test_a_readable_colour_is_left_alone(self):
        self.assertEqual(parts("#27F4D2")["--bright"], "#27F4D2")

    def test_every_page_has_a_tab(self):
        app = create_app(".")
        for pages in [[p for p, _ in pages] for _, pages in TABS] + [list(INSIDE)]:
            for page in pages:
                self.assertIn(page, app.view_functions)
                self.assertIsNotNone(tabs(page, None)[0], page)
        self.assertEqual(tabs("car_page", None), ("Teams", "teams_page"))
        self.assertEqual(tabs("saved", "money"), ("Rules", "money"))


class HomeTests(unittest.TestCase):
    def setUp(self):
        self.con = open_db()
        self.addCleanup(self.con.close)

    def test_your_team_is_always_shown(self):
        data = home.view(self.con)
        self.assertEqual(data["mine"]["team_id"], data["team_id"])
        self.assertIn(data["team_id"], [t["team_id"] for t in data["teams"]])
        self.assertEqual(data["raced"], sum(r["finished"] for r in data["races"]))

    def test_before_the_first_race(self):
        self.con.execute("UPDATE Races SET State = 0")
        for table in ("Races_Results", "Races_SprintResults"):
            self.con.execute(f"DELETE FROM {table}")
        driver = self.con.execute("SELECT DriverID FROM Races_DriverStandings WHERE SeasonID = 2025").fetchone()[0]
        self.con.execute("DELETE FROM Staff_Contracts WHERE StaffID = ?", (driver,))
        self.con.execute("INSERT INTO Staff_Contracts (StaffID, ContractType, TeamID, PosInTeam) VALUES (?, 0, (SELECT TeamID FROM Player), 1)", (driver,))
        data = home.view(self.con)
        self.assertEqual((data["raced"], data["podium"]), (0, []))
        self.assertEqual(next(d for d in data["drivers"] if d["driver_id"] == driver)["team_id"], data["team_id"])


if __name__ == "__main__":
    unittest.main()
