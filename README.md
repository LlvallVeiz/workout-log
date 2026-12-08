# workout-log

A strength-training log CLI written in pure Python 3.12 (standard library
only, no third-party dependencies). Log workouts as JSON, and get training
volume, estimated one-rep max (e1RM), personal records, weekly summaries,
and streaks computed for you.

> **Scope:** workout-log does tracking and descriptive statistics only.
> It offers no training advice, programming, or coaching recommendations.

## Quick start

No installation or dependencies needed. From the project root:

```bash
python -m workout_log --help
python -m workout_log --file my-log.json add Squat --date 2026-12-08 --sets 5x5@100
python -m workout_log --file my-log.json add "Bench Press" --reps 8 --weight 60 --num-sets 3
python -m workout_log --file my-log.json prs
python -m workout_log --file my-log.json summary
```

The `--file` flag selects the JSON data file (default: `workout-log.json`
in the current directory). It must come **before** the subcommand.

## What it does

- **Log workouts** — each entry is one exercise on one date with one or
  more sets (reps × weight in kg).
- **Training volume** — Σ reps × weight_kg, per set, session, week, and
  exercise (unit: kg·reps).
- **Estimated 1RM** — Epley and Brzycki estimates shown side by side;
  Epley is the PR metric (see Formulas).
- **Personal records** — per exercise: best e1RM (Epley), best session
  volume, and heaviest single set, each with the date achieved. New PRs
  are detected and announced when you add a workout.
- **Weekly summary** — volume per ISO week (Monday start) per exercise
  plus totals, and workout streaks.
- **Export** — CSV (one row per set) or JSON.
- **Validation** — non-positive reps/weight, malformed dates, and empty
  exercise names are rejected with a clear error and a non-zero exit code.

## Formulas

### Training volume

```
volume = Σ (reps × weight_kg)        [kg·reps]
```

Worked example — sets `5@100, 5@100, 3@110`:

```
5×100 + 5×100 + 3×110 = 500 + 500 + 330 = 1330 kg·reps
```

### Estimated one-rep max (e1RM)

From a set of `r` reps at weight `w` (kg):

| Formula | Equation | 100 kg × 5 reps |
|---|---|---|
| Epley (1985) | `e1RM = w × (1 + r/30)` | 100 × (1 + 5/30) = **116.67 kg** |
| Brzycki (1993) | `e1RM = w × 36 / (37 − r)` | 100 × 36/32 = **112.5 kg** |

Notes on validity:

- Both are *estimates*, most reliable for low rep counts (roughly
  `r ≤ 10`) and increasingly speculative above that.
- Brzycki is undefined at `r = 37` (division by zero) and meaningless
  for `r > 37`; workout-log reports it as `n/a (reps>=37)` there.
- **PR metric:** this project uses the **Epley** estimate for personal
  records, because it stays defined for every positive rep count.
  Brzycki is displayed alongside it for comparison.

More worked examples:

```
Epley:   120 kg × 3 reps → 120 × (1 + 3/30) = 132.0 kg
Brzycki: 120 kg × 3 reps → 120 × 36/34     ≈ 127.1 kg
Epley:    60 kg × 8 reps →  60 × (1 + 8/30) =  76.0 kg
Brzycki:  60 kg × 8 reps →  60 × 36/29     ≈  74.5 kg
```

### Streaks (precise definitions)

- **Weekly streak** — the number of consecutive ISO weeks (Monday start)
  containing ≥1 workout, counting backwards from the current week. If the
  current week has no workout yet, counting starts at the previous week,
  so the streak only breaks once a whole week passes with no workout.
- **Daily streak** — the number of consecutive days containing ≥1
  workout, counting backwards from today; if today has none yet, counting
  starts yesterday.

Weekly grouping uses ISO weeks (`datetime.date.isocalendar()`), so month
and year boundaries are handled correctly — e.g. Monday 2026-11-30 and
Tuesday 2026-12-01 are both in ISO week 2026-W49, and 2025-12-29 belongs
to ISO year 2026, week 1.

## CLI usage

Global option: `--file PATH` (before the subcommand; default
`workout-log.json`).

### `add` — add a workout entry

```
python -m workout_log add EXERCISE [--date YYYY-MM-DD] (--sets SPEC | --reps R --weight W [--num-sets N])
```

- `--date` defaults to today.
- Set specification (`--sets`, repeatable):
  - `5x5@100` — 5 sets of 5 reps at 100 kg
  - `5@100` — 1 set of 5 reps at 100 kg
  - `5@100,3@110` — comma-separated explicit sets
  - `--sets 5@100 --sets 3@110` — repeated flags accumulate
- Shorthand for uniform sets: `--reps 5 --weight 100 --num-sets 5`
  (cannot be combined with `--sets`).
- Weights may be decimal, e.g. `3@102.5`.
- If the entry beats your previous best e1RM, session volume, or heaviest
  set for that exercise, the new PRs are printed. Equal values do not
  count as new PRs — the record must be strictly exceeded.

```bash
python -m workout_log add Squat --date 2026-12-08 --sets 5x5@100
python -m workout_log add Deadlift --sets 5@140,3@160,1@180
python -m workout_log add "Bench Press" --reps 8 --weight 60 --num-sets 3
```

### `list` — recent workouts

```
python -m workout_log list [--exercise NAME] [--limit N]
```

Newest first; `--exercise` filters case-insensitively; `--limit`
defaults to 20.

### `history` — per-exercise history

```
python -m workout_log history EXERCISE
```

Every session for that exercise in chronological order, with sets,
volume, and best e1RM (Epley and Brzycki).

### `summary` — weekly volume and streaks

```
python -m workout_log summary [--as-of YYYY-MM-DD]
```

Volume per ISO week per exercise plus weekly totals, the weekly and
daily streaks (as of today, or `--as-of`), total sessions, and total
volume.

### `prs` — personal records

```
python -m workout_log prs [--exercise NAME]
```

Per exercise: best e1RM (Epley), best session volume, and heaviest
single set — each with the date it was achieved.

### `export` — CSV or JSON

```
python -m workout_log export --format csv [--output FILE]
python -m workout_log export --format json [--output FILE]
```

Without `--output`, the export goes to stdout. CSV has one row per set
with columns: `id, date, exercise, set_index, reps, weight_kg,
volume_kg_reps, e1rm_epley_kg, e1rm_brzycki_kg` (the Brzycki cell is
empty when undefined, i.e. reps ≥ 37).

### `delete` — remove an entry

```
python -m workout_log delete ID
```

IDs are shown by `list`.

## Data file format

JSON, version 1. Each workout has an integer `id`, a `date`
(`YYYY-MM-DD`), an `exercise` name, and a list of `sets`, each with
`reps` (positive integer) and `weight_kg` (positive number, kilograms):

```json
{
  "version": 1,
  "workouts": [
    {
      "id": 1,
      "date": "2026-12-08",
      "exercise": "Squat",
      "sets": [
        {"reps": 5, "weight_kg": 100.0},
        {"reps": 5, "weight_kg": 100.0},
        {"reps": 3, "weight_kg": 110.0}
      ]
    }
  ]
}
```

IDs are assigned sequentially (highest existing id + 1). Writes are
atomic (written to a temp file, then renamed over the data file).

## Project structure

```
workout-log/
├── workout_log/
│   ├── __init__.py     # public API re-exports
│   ├── __main__.py     # python -m workout_log
│   ├── models.py       # Workout / WorkoutSet dataclasses, date parsing
│   ├── store.py        # JSON persistence (WorkoutStore)
│   ├── stats.py        # volume, e1RM, PRs, ISO weeks, streaks
│   └── cli.py          # argparse CLI and set-spec parsing
├── tests/
│   └── test_workout_log.py
└── README.md
```

## Running the tests

```bash
python -m unittest discover -s tests -v
```

The suite (35 tests) covers the Epley/Brzycki known cases
(100 kg × 5 → 116.67 / 112.5), Brzycki rejection at r = 37, volume
aggregation, PR detection (new PR flagged, non-PR and ties not flagged),
ISO-week grouping across month and year boundaries, add/list round-trips
against temporary files, CSV export shape, streak counting, invalid-input
rejection, and end-to-end CLI smoke tests. Tests never touch real data —
all file tests use temporary files.

## License

MIT
