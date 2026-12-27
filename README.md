# atv-winkel-rooster

Generate a garden store schedule with Python 3.9 or later (standard library
only; the system must provide IANA time zone data):

```sh
python3 schedule.py example.json --output schedule.json
```

This writes `schedule.json`, a color-coded `schedule.pdf`, and one
iCalendar file per volunteer in `schedule-ics/`. The PDF has columns `Datum`,
`Persoon 1` and `Persoon 2`, with a distinct background color for each person.
Dates with more than two people continue on additional rows. Each PDF page
places up to 24 schedule rows in each of three side-by-side table panels.
Volunteer backgrounds use distinct colors, starting with a colorblind-friendly
palette and adding further distinct colors for larger volunteer lists.
The JSON contains a chronological `schedule`
(including closed days with an empty volunteer list) and `saturday_counts`.
Counts are also printed to the terminal. Wednesdays use the fixed `wednesday`
list unless a matching `wednesday_rules` entry closes the shop; they do not
count towards Saturday fairness.

Use `--pdf-output` and `--ics-dir` to choose different export paths. Calendar
events run from 10:00 to 12:30 in the Europe/Amsterdam time zone and list any
other volunteers assigned to the same date.

Copy and edit `example.json` to configure the schedule:

- `start` and `end`: inclusive ISO dates (`YYYY-MM-DD`).
- `seed`: an integer or string. The same inputs produce the same schedule.
- `volunteers`: distinct names in the Saturday pool. `wednesday` is a fixed
  list of names, which need not be in the Saturday pool.
- `wednesday_rules`: optional closure overrides applied in order; the last
  matching rule wins. Each rule has optional inclusive `start` and `end`,
  `months` (1–12), and `weeks` (1–5) filters, plus optional `closed` (default
  `true`). For example, `{"start": "2027-12-22", "closed": true}` closes that
  Wednesday; a later matching `{"closed": false}` rule restores the regular
  `wednesday` list.
- `saturday_default`: number of volunteers needed, 0, 1 or 2.
- `saturday_rules`: overrides applied in order; the last matching rule wins.
  Each rule has `needed` (0, 1 or 2) and optional inclusive `start` and `end`,
  `months` (1–12), and `weeks` (1–5). Week 1 is days 1–7, week 2 is days
  8–14, and so on; thus `{"weeks": [1], "needed": 1}` applies to the first
  Saturday of every month. Omitted filters match all dates. A single-date
  override uses the same date for `start` and `end`.
- `unavailable`: maps pool names to lists of individual ISO dates (`YYYY-MM-DD`)
  or Dutch day/month dates such as `"13 februari"` (using the year from `start`),
  or inclusive `{"start": "...", "end": "..."}` ISO date ranges.
- `incompatible`: pairs of pool names that cannot work together on a Saturday.

The generator assigns only available volunteers and never assigns an
incompatible pair. It favors people with fewer Saturday assignments and then
improves the distribution where a valid single-date change reduces imbalance.
This is a heuristic, not a guarantee of a globally optimal distribution. If a
Saturday cannot be staffed, it reports the date and exits without writing a
schedule.

To update a schedule, save the original output and provide it with an inclusive
cutoff:

```sh
python3 schedule.py example.json --previous schedule.json \
  --freeze-through 2027-06-30 --output updated-schedule.json
```

Every Wednesday and Saturday in the configured range through the cutoff must
be present in the previous schedule. Those assignments are kept exactly, even
if new rules or availability conflict with them, and frozen Saturday assignments
count towards balancing. Past volunteers who have left the pool are retained in
the report. Future dates use the updated configuration.
