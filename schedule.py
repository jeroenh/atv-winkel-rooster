#!/usr/bin/env python3
"""Generate a reproducible volunteer shop schedule from a JSON configuration."""

import argparse
from collections import Counter
from datetime import date, timedelta
from itertools import combinations
import json
from pathlib import Path
import random
import sys

from exports import write_ics, write_pdf


MONTHS_NL = {
    "januari": 1,
    "februari": 2,
    "maart": 3,
    "april": 4,
    "mei": 5,
    "juni": 6,
    "juli": 7,
    "augustus": 8,
    "september": 9,
    "oktober": 10,
    "november": 11,
    "december": 12,
}


def parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid date {value!r}; use YYYY-MM-DD") from None


def parse_unavailable_date(value, year):
    try:
        return parse_date(value)
    except ValueError:
        parts = value.split() if isinstance(value, str) else []
        if len(parts) == 2 and parts[1].casefold() in MONTHS_NL:
            try:
                return date(year, MONTHS_NL[parts[1].casefold()], int(parts[0]))
            except ValueError:
                pass
        raise ValueError(
            f"Invalid unavailability date {value!r}; use YYYY-MM-DD or 'day Dutch-month'"
        ) from None


def names(value, description, allow_empty=False):
    if (not isinstance(value, list) or (not value and not allow_empty)
            or any(not isinstance(name, str) or not name.strip() for name in value)
            or len(set(value)) != len(value)):
        raise ValueError(f"{description} must be a list of distinct, non-empty names")
    return value


def staffing(value):
    if type(value) is not int or value not in (0, 1, 2):
        raise ValueError("Saturday staffing must be 0, 1, or 2")
    return value


def generate(config, previous=None, freeze_through=None):
    start, end = parse_date(config["start"]), parse_date(config["end"])
    if end < start:
        raise ValueError("end must not be before start")
    volunteers = names(config["volunteers"], "volunteers")
    pool = set(volunteers)
    wednesday = names(config["wednesday"], "wednesday", allow_empty=True)
    seed = config["seed"]
    if type(seed) not in (int, str):
        raise ValueError("seed must be an integer or string")
    default = staffing(config["saturday_default"])
    rng = random.Random(seed)

    wednesday_rules = []
    for rule in config.get("wednesday_rules", []):
        unknown = set(rule) - {"start", "end", "months", "weeks", "closed"}
        if unknown:
            raise ValueError(f"Unknown Wednesday rule fields: {', '.join(sorted(unknown))}")
        first = parse_date(rule["start"]) if "start" in rule else date.min
        last = parse_date(rule["end"]) if "end" in rule else date.max
        if first > last:
            raise ValueError("Invalid Wednesday rule range")
        months, weeks = rule.get("months", list(range(1, 13))), rule.get("weeks", list(range(1, 6)))
        for values, maximum, label in ((months, 12, "months"), (weeks, 5, "weeks")):
            if not isinstance(values, list) or any(
                type(value) is not int or not 1 <= value <= maximum for value in values
            ):
                raise ValueError(
                    f"Wednesday rule {label} must be a list of numbers from 1 to {maximum}"
                )
        closed = rule.get("closed", True)
        if type(closed) is not bool:
            raise ValueError("Wednesday rule closed must be true or false")
        wednesday_rules.append((first, last, months, weeks, closed))

    unavailable = {}
    for name, periods in config.get("unavailable", {}).items():
        if name not in pool:
            raise ValueError(f"Unknown volunteer in unavailable: {name}")
        ranges = []
        for period in periods:
            if isinstance(period, str):
                first = last = parse_unavailable_date(period, start.year)
            else:
                first, last = parse_date(period["start"]), parse_date(period["end"])
            if last < first:
                raise ValueError(f"Invalid unavailability range for {name}")
            ranges.append((first, last))
        unavailable[name] = ranges

    forbidden = set()
    for pair in config.get("incompatible", []):
        names(pair, "incompatible pair")
        if len(pair) != 2 or not set(pair) <= pool:
            raise ValueError("Each incompatible pair must contain two known volunteers")
        forbidden.add(frozenset(pair))

    rules = []
    for rule in config.get("saturday_rules", []):
        unknown = set(rule) - {"start", "end", "months", "weeks", "needed"}
        if unknown:
            raise ValueError(f"Unknown Saturday rule fields: {', '.join(sorted(unknown))}")
        first = parse_date(rule["start"]) if "start" in rule else date.min
        last = parse_date(rule["end"]) if "end" in rule else date.max
        if first > last:
            raise ValueError("Invalid Saturday rule range")
        months, weeks = rule.get("months", list(range(1, 13))), rule.get("weeks", list(range(1, 6)))
        for values, maximum, label in ((months, 12, "months"), (weeks, 5, "weeks")):
            if not isinstance(values, list) or any(type(v) is not int or not 1 <= v <= maximum for v in values):
                raise ValueError(f"Rule {label} must be a list of numbers from 1 to {maximum}")
        rules.append((first, last, months, weeks, staffing(rule["needed"])))

    if (previous is None) != (freeze_through is None):
        raise ValueError("previous schedule and freeze-through must be provided together")
    cutoff = parse_date(freeze_through) if freeze_through is not None else None
    old = {}
    if previous is not None:
        for entry in previous["schedule"]:
            day = parse_date(entry["date"])
            if day in old:
                raise ValueError(f"Duplicate date in previous schedule: {day}")
            names(entry["volunteers"], f"volunteers on {day}", allow_empty=True)
            old[day] = entry

    schedule = []
    counts = Counter({name: 0 for name in volunteers})
    choices = []
    day = start
    while day <= end:
        if day.weekday() in (2, 5):
            if cutoff is not None and day <= cutoff:
                if day not in old:
                    raise ValueError(f"Previous schedule is missing frozen date {day}")
                assigned = list(old[day]["volunteers"])
                if day.weekday() == 5:
                    counts.update(assigned)
                schedule.append({"date": day.isoformat(), "volunteers": assigned})
            elif day.weekday() == 2:
                closed = False
                for first, last, months, weeks, rule_closed in wednesday_rules:
                    week = (day.day - 1) // 7 + 1
                    if first <= day <= last and day.month in months and week in weeks:
                        closed = rule_closed
                schedule.append({
                    "date": day.isoformat(),
                    "volunteers": [] if closed else list(wednesday),
                })
            else:
                needed = default
                for first, last, months, weeks, number in rules:
                    if first <= day <= last and day.month in months and (day.day - 1) // 7 + 1 in weeks:
                        needed = number
                available = [name for name in volunteers if not any(
                    first <= day <= last for first, last in unavailable.get(name, [])
                )]
                options = [pair for pair in combinations(available, needed)
                           if len(pair) != 2 or frozenset(pair) not in forbidden]
                if not options:
                    raise ValueError(f"No valid staffing for Saturday {day}")
                rng.shuffle(options)
                choices.append((len(schedule), options))
                schedule.append({"date": day.isoformat(), "volunteers": []})
        day += timedelta(days=1)

    # Choose the least-used valid combination at each date.
    for index, options in choices:
        selected = min(options, key=lambda group: sum(counts[name] for name in group))
        schedule[index]["volunteers"] = list(selected)
        counts.update(selected)

    # Improve the distribution without changing frozen dates or violating constraints.
    changed = True
    while changed:
        changed = False
        for index, options in choices:
            current = schedule[index]["volunteers"]
            best = current
            best_delta = 0
            for option in options:
                delta_counts = Counter(option)
                delta_counts.subtract(current)
                delta = sum(2 * counts[name] * change + change * change
                            for name, change in delta_counts.items())
                if delta < best_delta:
                    best, best_delta = option, delta
            if best_delta < 0:
                counts.subtract(current)
                counts.update(best)
                schedule[index]["volunteers"] = list(best)
                changed = True

    return {"schedule": schedule, "saturday_counts": dict(sorted(counts.items()))}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("config", help="JSON configuration file")
    parser.add_argument("-o", "--output", required=True, help="output schedule JSON file")
    parser.add_argument("--pdf-output", help="PDF output path (default: JSON path with .pdf extension)")
    parser.add_argument("--ics-dir", help="directory for volunteer calendars (default: <JSON name>-ics)")
    parser.add_argument("--previous", help="previously generated schedule JSON file")
    parser.add_argument("--freeze-through", help="keep previous assignments through this date (inclusive)")
    args = parser.parse_args()
    try:
        with open(args.config, encoding="utf-8") as file:
            config = json.load(file)
        previous = None
        if args.previous:
            with open(args.previous, encoding="utf-8") as file:
                previous = json.load(file)
        result = generate(config, previous, args.freeze_through)
        with open(args.output, "w", encoding="utf-8") as file:
            json.dump(result, file, indent=2, ensure_ascii=False)
            file.write("\n")
        output_path = Path(args.output)
        pdf_path = args.pdf_output or str(output_path.with_suffix(".pdf"))
        ics_dir = args.ics_dir or str(output_path.with_suffix("")) + "-ics"
        write_pdf(result, pdf_path)
        write_ics(result, ics_dir)
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError) as error:
        parser.exit(1, f"error: {error}\n")
    print("Saturday assignments:")
    for name, count in result["saturday_counts"].items():
        print(f"  {name}: {count}")


if __name__ == "__main__":
    main()
