from copy import deepcopy
from datetime import date
from pathlib import Path
import re
import tempfile
import unittest

from exports import write_ics, write_pdf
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

    def test_wednesday_closure_rules(self):
        config = deepcopy(self.config)
        config["wednesday_rules"] = [
            {"weeks": [1], "closed": True},
            {"start": "2027-01-13", "closed": False},
        ]
        entries = {entry["date"]: entry["volunteers"] for entry in generate(config)["schedule"]}
        self.assertEqual(entries["2027-01-06"], [])
        self.assertEqual(entries["2027-01-13"], ["W"])
        self.assertEqual(entries["2027-01-20"], ["W"])

    def test_invalid_wednesday_closure_rule(self):
        config = deepcopy(self.config)
        config["wednesday_rules"] = [{"closed": "yes"}]
        with self.assertRaisesRegex(ValueError, "closed must be true or false"):
            generate(config)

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

    def test_pdf_and_per_volunteer_calendars(self):
        result = {
            "schedule": [
                {"date": "2027-01-06", "volunteers": ["W"]},
                {"date": "2027-01-09", "volunteers": ["A", "B"]},
                {"date": "2027-01-13", "volunteers": ["W"]},
            ],
            "saturday_counts": {"A": 1, "B": 1, "Unused": 0},
        }
        with tempfile.TemporaryDirectory() as directory:
            pdf_path = Path(directory) / "schedule.pdf"
            ics_dir = Path(directory) / "calendars"
            write_pdf(result, pdf_path)
            calendar_paths = write_ics(result, ics_dir)

            pdf = pdf_path.read_bytes()
            self.assertTrue(pdf.startswith(b"%PDF-1.4"))
            self.assertIn(b"/Count 1", pdf)
            cell_colors = re.findall(rb"(\d\.\d{3} \d\.\d{3} \d\.\d{3}) rg", pdf)
            self.assertEqual(len(cell_colors), 4)
            self.assertEqual(len(set(cell_colors)), 3)
            self.assertEqual(len(calendar_paths), 4)
            calendars = {
                path.stem: path.read_text(encoding="utf-8")
                for path in calendar_paths
            }
            self.assertEqual(calendars["A"].count("BEGIN:VEVENT"), 1)
            self.assertIn("DTSTART:20270109T090000Z", calendars["A"])
            self.assertEqual(calendars["W"].count("BEGIN:VEVENT"), 2)
            self.assertEqual(calendars["Unused"].count("BEGIN:VEVENT"), 0)
            self.assertIn("DTEND:20270109T113000Z", calendars["A"])
            self.assertIn(r"DESCRIPTION:Ingeroosterd als vrijwilliger: A\nSamen met: B", calendars["A"])
            self.assertIn(r"DESCRIPTION:Ingeroosterd als vrijwilliger: B\nSamen met: A", calendars["B"])
            self.assertNotIn("Samen met:", calendars["W"])

    def test_calendar_summer_time_and_multiple_partners(self):
        result = {
            "schedule": [
                {"date": "2027-07-03", "volunteers": ["A", "B; Jr", "C"]},
            ],
            "saturday_counts": {},
        }
        with tempfile.TemporaryDirectory() as directory:
            paths = write_ics(result, directory)
            calendar = next(path for path in paths if path.stem == "A").read_text(
                encoding="utf-8"
            ).replace("\n ", "")

        self.assertIn("DTSTART:20270703T080000Z", calendar)
        self.assertIn("DTEND:20270703T103000Z", calendar)
        self.assertIn(
            r"DESCRIPTION:Ingeroosterd als vrijwilliger: A\nSamen met: B\; Jr\, C",
            calendar,
        )

    def test_pdf_has_three_columns_and_colored_names(self):
        result = {
            "schedule": [
                {"date": "2027-01-02", "volunteers": []},
                {"date": "2027-01-06", "volunteers": ["Alice"]},
                {"date": "2027-01-09", "volunteers": ["Bob", "Alice"]},
                {"date": "2027-01-13", "volunteers": ["Alice", "Bob", "Charlie"]},
            ],
            "saturday_counts": {"Alice": 2, "Bob": 2, "Charlie": 0},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.pdf"
            write_pdf(result, path)
            pdf = path.read_bytes()

        for label in ("Datum", "Persoon 1", "Persoon 2"):
            self.assertIn(f"<{label.encode().hex().upper()}>".encode(), pdf)
        self.assertEqual(pdf.count(b" re S\n"), 3 * (1 + 5))
        self.assertIn(b"28.00 527.00 100.00 20 re S", pdf)

        cells = re.findall(
            rb"(\d\.\d{3} \d\.\d{3} \d\.\d{3}) rg "
            rb"[\d.]+ [\d.]+ [\d.]+ \d+ re f\n"
            rb"0\.85 G [\d.]+ [\d.]+ [\d.]+ \d+ re S\n"
            rb"0 g\nBT .*?<([0-9A-F]+)> Tj ET",
            pdf,
        )
        self.assertEqual(
            [bytes.fromhex(name.decode()).decode() for _, name in cells],
            ["Alice", "Bob", "Alice", "Alice", "Bob", "Charlie"],
        )
        colors = {}
        for color, name in cells:
            if name in colors:
                self.assertEqual(colors[name], color)
            colors[name] = color
        self.assertEqual(len(set(colors.values())), 3)
        self.assertEqual(pdf.count(b"<323032372D30312D3133>"), 2)

    def test_pdf_uses_distinct_colorblind_friendly_volunteer_colors(self):
        volunteers = [f"Volunteer {index}" for index in range(8)]
        result = {
            "schedule": [{"date": "2027-01-02", "volunteers": volunteers}],
            "saturday_counts": {},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.pdf"
            write_pdf(result, path)
            pdf = path.read_bytes()

        colors = [
            tuple(float(channel) for channel in color.split())
            for color in re.findall(rb"(\d\.\d{3} \d\.\d{3} \d\.\d{3}) rg", pdf)
        ]
        self.assertEqual(len(set(colors)), len(volunteers))
        self.assertGreater(
            min(
                sum((left - right) ** 2 for left, right in zip(a, b)) ** 0.5
                for index, a in enumerate(colors)
                for b in colors[index + 1:]
            ),
            0.1,
        )
        def linear(channel):
            return (
                channel / 12.92
                if channel <= 0.04045
                else ((channel + 0.055) / 1.055) ** 2.4
            )

        for red, green, blue in colors:
            luminance = (
                0.2126 * linear(red)
                + 0.7152 * linear(green)
                + 0.0722 * linear(blue)
            )
            self.assertGreater((luminance + 0.05) / 0.05, 4.5)

    def test_pdf_supports_more_than_eight_volunteer_colors(self):
        volunteers = [f"Volunteer {index}" for index in range(16)]
        result = {
            "schedule": [{"date": "2027-01-02", "volunteers": volunteers}],
            "saturday_counts": {},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.pdf"
            write_pdf(result, path)
            pdf = path.read_bytes()

        colors = [
            tuple(float(channel) for channel in color.split())
            for color in re.findall(rb"(\d\.\d{3} \d\.\d{3} \d\.\d{3}) rg", pdf)
        ]
        self.assertEqual(len(set(colors)), len(volunteers))

    def test_pdf_places_three_table_panels_per_page(self):
        result = {
            "schedule": [
                {"date": date.fromordinal(date(2027, 1, 1).toordinal() + day - 1).isoformat(),
                 "volunteers": []}
                for day in range(1, 74)
            ],
            "saturday_counts": {},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "schedule.pdf"
            write_pdf(result, path)
            pdf = path.read_bytes()

        self.assertIn(b"/Count 2", pdf)
        self.assertIn(b"28.00 527.00 100.00 20 re S", pdf)
        self.assertIn(b"303.33 527.00 100.00 20 re S", pdf)
        self.assertIn(b"578.67 527.00 100.00 20 re S", pdf)


if __name__ == "__main__":
    unittest.main()
