import unittest

from f1mod import carrules, projects
from test_panel import open_db

FLOOR, WINGS, SIDEPODS, TINY = 24, 36, 23, carrules.STAND_IN
LOW, DRAG, TYRES = 7, 4, 2
WHOLE = (carrules.ANY, carrules.ANY)


def serial(year, month, day):
    from datetime import date
    return (date(year, month, day) - date(2025, 8, 4)).days + 45873


class CarRuleTests(unittest.TestCase):
    """August 2025. The teams voted for the sidepods change for 2026, and team 5 is designing a floor and sidepods for it."""

    def setUp(self):
        con = self.con = open_db()
        self.addCleanup(con.close)
        con.executescript("""
            DELETE FROM Regulations_ChangeGroups; DELETE FROM Regulations_Proposals; DELETE FROM Regulations_Proposals_ChangeGroups;
            DROP TABLE IF EXISTS Parts_TeamExpertise; DROP TABLE IF EXISTS Parts_Designs; DROP TABLE IF EXISTS Parts_Designs_StatValues; DROP TABLE IF EXISTS Regulations_TeamVotes;
            CREATE TABLE Regulations_Technical_SweepingReductions (GroupID INTEGER, SweepingReduction REAL);
            CREATE TABLE Regulations_Technical_TypeReductions (GroupID INTEGER, PartType INTEGER, TypeReduction REAL);
            CREATE TABLE Regulations_Technical_StatReductions (GroupID INTEGER, PartStat INTEGER, StatReduction REAL);
            CREATE TABLE Regulations_Technical_TypeStatComboReductions (GroupID INTEGER, PartType INTEGER, PartStat INTEGER, ComboReduction REAL);
            CREATE TABLE Regulations_TeamVotes (ProposalID INTEGER, TeamID INTEGER, GroupID INTEGER);
            CREATE TABLE Parts_TeamExpertise (TeamID INTEGER, PartType INTEGER, PartStat INTEGER, Expertise REAL, NextSeasonExpertise REAL, SeasonStartExpertise REAL);
            CREATE TABLE Parts_Designs (DesignID INTEGER PRIMARY KEY, PartType INTEGER, TeamID INTEGER, DayCreated INTEGER, DayCompleted INTEGER, ValidFrom INTEGER);
            CREATE TABLE Parts_Designs_StatValues (DesignID INTEGER, PartStat INTEGER, Value REAL, UnitValue REAL, ExpertiseGain REAL, ExpertiseEffect REAL);
            INSERT INTO Regulations_ChangeGroups VALUES (24, 1, '[Regulations_Technical_ChangeGroup_Floor_Major_01]'), (23, 1, '[Regulations_Technical_ChangeGroup_SidePods_Major_02]'),
                (20, 1, '[Regulations_Technical_ChangeGroup_Chassis_Major_01]'), (36, 0, '[Regulations_Technical_ChangeGroup_WingPackage_Minor_01]'), (17, 0, '[Regulations_Technical_ChangeGroup_SweepingChange_Minor_02]');
            INSERT INTO Regulations_Technical_SweepingReductions VALUES (24, 0.5), (23, 0.55), (20, 0.5), (17, 0.05);
            INSERT INTO Regulations_Technical_TypeReductions VALUES (24, 7, 0.7), (23, 6, 0.65), (20, 3, 0.7);
            INSERT INTO Regulations_Technical_TypeStatComboReductions VALUES (36, 4, 7, 0.1), (36, 5, 7, 0.1);
            INSERT INTO Regulations_Proposals VALUES (4, 1, 45754, 2026);
            INSERT INTO Regulations_Proposals_ChangeGroups VALUES (4, 20, 2), (4, 23, 1);
            INSERT INTO Regulations_TeamVotes VALUES (4, 1, 23), (4, 5, 20);
            INSERT INTO Parts_TeamExpertise VALUES (5, 7, 7, 800, 90, 600), (5, 6, 4, 600, 0, 500);
            INSERT INTO Parts_Designs VALUES (901, 7, 5, 45780, 45800, 2026), (902, 7, 5, 45810, -1, 2026), (903, 6, 5, 45810, -1, 2026), (904, 7, 5, 45700, 45720, 2025);
            INSERT INTO Parts_Designs_StatValues VALUES (901, 7, 420, 3.84, 90, 0.36), (902, 7, 510, 4.02, 30, 0.45), (903, 4, 300, 30, 20, 0.21), (904, 7, 700, 4.4, 50, 0.7);
        """)
        con.execute("UPDATE Player_State SET Day = 45873, CurrentSeason = 2025")

    def pick(self, group, losses=None, season=2026):
        choice = {"kind": projects.CARS, "season": season, "group": group, "losses": losses and [[*k, v] for k, v in losses.items()], "day": 45873}
        return projects.apply_choices(self.con, [choice])

    def effect(self, design):
        return round(self.con.execute("SELECT ExpertiseEffect * 1000 FROM Parts_Designs_StatValues WHERE DesignID = ?", (design,)).fetchone()[0], 3)

    def votes(self):
        return dict(self.con.execute("SELECT GroupID, State FROM Regulations_Proposals_ChangeGroups WHERE ProposalID = 4"))

    def test_the_most_exact_loss_counts(self):
        losses = {WHOLE: 0.5, (7, carrules.ANY): 0.7, (carrules.ANY, LOW): 0.3, (7, LOW): 0.1}
        self.assertEqual([carrules.lost(losses, *k) for k in ((7, LOW), (7, DRAG), (5, LOW), (5, DRAG))], [0.1, 0.7, 0.3, 0.5])
        self.assertEqual(carrules.lost({}, 5, 5), 0)

    def test_overruling_the_vote_changes_parts_already_being_designed(self):
        done, problems = self.pick(FLOOR)
        self.assertEqual(problems, [])
        self.assertIn("3 parts already being designed for 2026 now follow these rules", done)
        self.assertEqual(self.votes(), {20: carrules.REJECTED, FLOOR: carrules.PASSED})
        self.assertEqual(self.con.execute("SELECT GroupID FROM Regulations_TeamVotes WHERE TeamID = 1").fetchone()[0], FLOOR)
        # The floor kept 45% of 800, and now 30%. What the first design taught (90) stays in the second
        self.assertEqual((self.effect(901), self.effect(902), self.effect(903)), (240, 330, 300))
        self.assertEqual(self.con.execute("SELECT Value, UnitValue FROM Parts_Designs_StatValues WHERE DesignID = 901").fetchone(), (300, 3.6))
        self.assertEqual(self.effect(904), 700)  # this season's parts have nothing to do with it
        self.assertFalse(projects.carrules.due(self.con))

    def test_own_numbers_and_back_to_the_vote(self):
        start = [self.effect(d) for d in (901, 902, 903)]
        self.pick(SIDEPODS, {(6, carrules.ANY): 90, WHOLE: 0})
        self.assertEqual((self.effect(901), self.effect(903)), (800, 60))
        self.assertEqual(carrules.view(self.con)["chosen"], SIDEPODS)
        self.pick(None)
        self.assertEqual([self.effect(d) for d in (901, 902, 903)], start)
        self.assertEqual(carrules._in_the_save(self.con), carrules._defaults(self.con))
        self.assertEqual((carrules.view(self.con)["chosen"], carrules.view(self.con)["voted"]), (None, SIDEPODS))

    def test_no_change_means_nobody_loses_anything(self):
        self.pick(carrules.NO_CHANGE)
        self.assertEqual((self.effect(901), self.effect(902), self.effect(903)), (800, 890, 600))
        self.assertEqual(self.votes()[TINY], carrules.PASSED)

    def test_a_choice_waits_for_the_vote(self):
        self.con.execute("UPDATE Regulations_Proposals_ChangeGroups SET State = 0")
        self.con.execute("UPDATE Player_State SET Day = ?", (serial(2025, 4, 10),))
        self.pick(WINGS)
        self.assertEqual(self.votes(), {20: 0, 23: 0})
        self.assertFalse(carrules.due(self.con))
        self.con.execute("UPDATE Regulations_Proposals_ChangeGroups SET State = CASE GroupID WHEN 20 THEN 1 ELSE 2 END")
        self.assertTrue(projects.due(self.con))
        projects.advance(self.con, 1)
        self.assertEqual(self.votes(), {WINGS: carrules.PASSED, 23: carrules.REJECTED})
        self.assertEqual(self.con.execute("SELECT ChangeType FROM Regulations_Proposals").fetchone()[0], carrules.SMALL)

    def test_the_games_numbers_come_back_when_the_season_starts(self):
        self.pick(FLOOR, {(7, carrules.ANY): 95})
        self.con.execute("UPDATE Player_State SET CurrentSeason = 2026")
        self.assertTrue(carrules.due(self.con))
        self.assertEqual(carrules.carry_out(self.con), [])
        self.assertEqual(carrules._in_the_save(self.con), carrules._defaults(self.con))
        self.assertIn("can't be changed any more", self.pick(FLOOR)[1][0])

    def test_refused(self):
        for group, losses, season, why in ((99, None, 2026, "aren't car rules"), (FLOOR, {(7, carrules.ANY): 96}, 2026, "between 0% and 95%"),
                                           (FLOOR, {(5, carrules.ANY): 50}, 2026, "nothing to do with"), (FLOOR, None, 2027, "only next season")):
            self.assertIn(why, self.pick(group, losses, season)[1][0])
        self.con.execute("DELETE FROM Regulations_Proposals")
        self.assertIn("no vote", self.pick(FLOOR)[1][0])
        self.assertTrue(carrules.view(self.con)["missed"])

    def test_it_leaves_the_engines_alone(self):
        self.assertFalse(projects.is_on(self.con))
        self.assertEqual(self.pick(FLOOR)[1], [])
        self.assertFalse(projects.is_on(self.con))

    def test_from_the_game(self):
        choice = projects.read_choice(self.con, {"kind": "cars", "season": 2026, "group": FLOOR, "losses": [[7, -1, 80]]}, 1)
        self.assertEqual(choice["label"], "2026 car rules: Floor (big change)")
        for bad in ({"group": 99}, {"group": "24"}, {"group": True}, {"losses": [[7, -1]]}, {"losses": [[7, -1, "x"]]}, {"losses": 5}):
            with self.assertRaises(ValueError):
                projects.read_choice(self.con, {"kind": "cars", "season": 2026, "group": FLOOR, **bad}, 1)
        self.assertEqual(projects.view(self.con)["car_rules"]["season"], 2026)


if __name__ == "__main__":
    unittest.main()
