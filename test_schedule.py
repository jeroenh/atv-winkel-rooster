from copy import deepcopy
from datetime import date
import unittest

from schedule import generate


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.config = {
            "start": "2027-01-01",
            "end": "2027-02-28",
            "seed": 42,
            "volunteers": ["A", "B", "C", "D"],
            "wednesday": ["W"],
            "saturday_default": 2,
            "saturday_rules": [
                {"weeks": [1], "needed": 1},
                {"start": "2027-01-16", "end": "2027-01-16", "needed": 0},
            ],
            "unavailable": {"A": ["2027-01-09", {"start": "2027-02-01", "end": "2027-02-28"}]},
            "incompatible": [["B", "C"]],
        }

    def test_rules_constraints_and_repeatability(self):
        result = generate(self.config)
        self.assertEqual(result, generate(self.config))
        entries = {entry["date"]: entry["volunteers"] for entry in result["schedule"]}
        self.assertEqual(entries["2027-01-06"], ["W"])
        self.assertEqual(len(entries["2027-01-02"]), 1)
        self.assertEqual(len(entries["2027-02-06"]), 1)
        self.assertEqual(entries["2027-01-16"], [])
        self.assertNotIn("A", entries["2027-01-09"])
        for day, assigned in entries.items():
            if day.startswith("2027-02"):
                self.assertNotIn("A", assigned)
            self.assertFalse({"B", "C"} <= set(assigned))
        saturday_assignments = [name for day, assigned in entries.items()
                                if date.fromisoformat(day).weekday() == 5
                                for name in assigned]
        for name, count in result["saturday_counts"].items():
            self.assertEqual(count, saturday_assignments.count(name))

    def test_rule_precedence_and_outside_range(self):
        config = deepcopy(self.config)
        config["saturday_rules"] += [
            {"weeks": [1], "needed": 2},
            {"start": "2028-01-01", "needed": 0},
            {"end": "2026-01-01", "needed": 0},
        ]
        entries = {entry["date"]: entry["volunteers"] for entry in generate(config)["schedule"]}
        self.assertEqual(len(entries["2027-01-02"]), 2)
        self.assertEqual(entries["2027-01-16"], [])

    def test_dutch_unavailability_dates(self):
        config = deepcopy(self.config)
        config.update(
            end="2027-04-30",
            volunteers=["A", "B"],
            saturday_default=1,
            saturday_rules=[],
            unavailable={
                "A": ["13 februari", "6 maart", "20 maart", "24 april"],
            },
            incompatible=[],
        )
        entries = {entry["date"]: entry["volunteers"] for entry in generate(config)["schedule"]}
        for day in ("2027-02-13", "2027-03-06", "2027-03-20", "2027-04-24"):
            self.assertNotIn("A", entries[day])
        self.assertIn("A", entries["2027-02-20"])

    def test_invalid_dutch_unavailability_date(self):
        config = deepcopy(self.config)
        config["unavailable"] = {"A": ["13 not-a-month"]}
        with self.assertRaisesRegex(ValueError, "Invalid unavailability date"):
            generate(config)

    def test_fairness_for_unconstrained_pool(self):
        config = deepcopy(self.config)
        config.update(end="2027-12-31", saturday_rules=[], unavailable={}, incompatible=[])
        counts = generate(config)["saturday_counts"].values()
        self.assertLessEqual(max(counts) - min(counts), 1)

    def test_frozen_dates_and_historical_counts(self):
        previous = generate(self.config)
        config = deepcopy(self.config)
        config["wednesday"] = ["New"]
        config["volunteers"].remove("A")
        config["unavailable"] = {}
        config["saturday_default"] = 1
        updated = generate(config, previous, "2027-01-31")
        old = {entry["date"]: entry["volunteers"] for entry in previous["schedule"]}
        new = {entry["date"]: entry["volunteers"] for entry in updated["schedule"]}
        for day in old:
            if day <= "2027-01-31":
                self.assertEqual(old[day], new[day])
        self.assertEqual(new["2027-02-03"], ["New"])
        self.assertIn("A", updated["saturday_counts"])

    def test_missing_frozen_date_and_impossible_staffing(self):
        previous = generate(self.config)
        previous["schedule"].pop(0)
        with self.assertRaisesRegex(ValueError, "missing frozen date"):
            generate(self.config, previous, "2027-01-31")
        config = deepcopy(self.config)
        config["volunteers"] = ["A"]
        config["unavailable"] = {}
        config["incompatible"] = []
        with self.assertRaisesRegex(ValueError, "No valid staffing"):
            generate(config)


if __name__ == "__main__":
    unittest.main()
