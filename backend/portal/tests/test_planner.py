"""Pure-logic tests (no database). Run with:  python manage.py test portal.tests.test_planner"""
import unittest

from portal import planner


def unit(code, credits=3, prereqs=(), timeslot="", waived=()):
    return {"code": code, "credits": credits, "prereqs": list(prereqs), "timeslot": timeslot, "waived": list(waived)}


class PlanCheckTests(unittest.TestCase):
    def test_clean_plan_is_ok(self):
        r = planner.plan_check([unit("A", timeslot="Mon 08:00"), unit("B", timeslot="Tue 08:00")], set(), 0, 24)
        self.assertTrue(r["ok"])
        self.assertEqual(r["total_credits"], 6)

    def test_missing_prerequisite_blocks(self):
        r = planner.plan_check([unit("B", prereqs=["A"])], set(), 0, 24)
        self.assertFalse(r["ok"])
        self.assertEqual(r["units"][0]["issues"][0]["code"], "PREREQ_MISSING")

    def test_prerequisite_in_same_plan_does_not_count(self):
        r = planner.plan_check([unit("A"), unit("B", prereqs=["A"])], set(), 0, 24)
        self.assertFalse(r["ok"])

    def test_passed_prerequisite_and_waiver_accepted(self):
        self.assertTrue(planner.plan_check([unit("B", prereqs=["A"])], {"A"}, 0, 24)["ok"])
        self.assertTrue(planner.plan_check([unit("B", prereqs=["A"], waived=["A"])], set(), 0, 24)["ok"])

    def test_clash_detected_case_insensitively(self):
        r = planner.plan_check([unit("A", timeslot="Mon 08:00-10:00"), unit("B", timeslot="mon 08:00-10:00")], set(), 0, 24)
        self.assertFalse(r["ok"])
        self.assertEqual(r["plan_issues"][0]["code"], "TIMETABLE_CLASH")

    def test_empty_timeslots_never_clash(self):
        self.assertTrue(planner.plan_check([unit("A"), unit("B")], set(), 0, 24)["ok"])

    def test_credit_limit(self):
        r = planner.plan_check([unit("A", 15), unit("B", 12)], set(), 0, 24)
        self.assertIn("CREDIT_LIMIT", [i["code"] for i in r["plan_issues"]])
        self.assertFalse(r["ok"])

    def test_fees_block_plan(self):
        r = planner.plan_check([unit("A")], set(), 5000, 24)
        self.assertIn("FEES_OUTSTANDING", [i["code"] for i in r["plan_issues"]])

    def test_already_passed_blocks(self):
        self.assertFalse(planner.plan_check([unit("A")], {"A"}, 0, 24)["ok"])

    def test_empty_plan_is_not_ok(self):
        self.assertFalse(planner.plan_check([], set(), 0, 24)["ok"])


class ProjectionTests(unittest.TestCase):
    def test_credit_driven_estimate(self):
        # 36 required, 18 passed, 6 in progress -> 12 still needed; 6 per semester -> 2 more semesters
        p = planner.projection(36, 18, 6, [], year=2, semester=1, load=6)
        self.assertEqual(p["credits_still_needed"], 12)
        self.assertEqual(p["semesters_after_this_one"], 2)
        # Year 2 sem 1 -> two semesters later = Year 3 sem 1
        self.assertEqual((p["finish_year"], p["finish_semester"]), (3, 1))

    def test_prerequisite_chain_sets_a_minimum(self):
        core = [
            {"code": "A", "credits": 3, "prereqs": []},
            {"code": "B", "credits": 3, "prereqs": ["A"]},
            {"code": "C", "credits": 3, "prereqs": ["B"]},
        ]
        # 9 credits at load 18 would be one semester, but the chain A -> B -> C needs three
        p = planner.projection(9, 0, 0, core, year=1, semester=1, load=18)
        self.assertEqual(p["chain_length"], 3)
        self.assertEqual(p["semesters_after_this_one"], 3)

    def test_finishing_this_semester(self):
        p = planner.projection(36, 30, 6, [], year=3, semester=2, load=18)
        self.assertEqual(p["semesters_after_this_one"], 0)
        self.assertEqual((p["finish_year"], p["finish_semester"]), (3, 2))
        self.assertFalse(p["already_complete"])

    def test_already_complete(self):
        p = planner.projection(36, 36, 0, [], year=4, semester=2, load=18)
        self.assertTrue(p["already_complete"])
        self.assertIsNone(p["finish_year"])

    def test_assumed_credits_shorten_the_estimate(self):
        base = planner.projection(36, 18, 0, [], year=2, semester=1, load=6)
        better = planner.projection(36, 18, 0, [], year=2, semester=1, load=6, assumed_credits=6)
        self.assertLess(better["semesters_after_this_one"], base["semesters_after_this_one"])

    def test_prerequisite_loop_does_not_hang(self):
        core = [{"code": "A", "credits": 3, "prereqs": ["B"]}, {"code": "B", "credits": 3, "prereqs": ["A"]}]
        p = planner.projection(6, 0, 0, core, year=1, semester=1, load=18)
        self.assertGreaterEqual(p["semesters_after_this_one"], 1)

    def test_semester_rolls_into_next_year(self):
        p = planner.projection(36, 0, 0, [], year=1, semester=2, load=18)  # 2 semesters after Y1S2
        self.assertEqual((p["finish_year"], p["finish_semester"]), (2, 2))


if __name__ == "__main__":
    unittest.main()
