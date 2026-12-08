"""Command-line interface for workout-log (argparse, stdlib only).

Usage sketch (see README.md for the full reference)::

    workout-log --file my-log.json add Squat --date 2026-12-08 --sets 5x5@100
    workout-log add "Bench Press" --reps 8 --weight 60 --num-sets 3
    workout-log list --limit 10
    workout-log history Squat
    workout-log summary
    workout-log prs
    workout-log export --format csv --output log.csv
    workout-log delete 3

Set specification syntax for ``add --sets``:

* ``5x5@100``      — 5 sets of 5 reps at 100 kg
* ``5@100``        — 1 set of 5 reps at 100 kg
* ``5@100,3@110``  — comma-separated explicit sets
* repeat the flag  — ``--sets 5@100 --sets 3@110``

Shorthand alternative: ``--reps 5 --weight 100 --num-sets 5`` builds
uniform sets.  ``--sets`` and the shorthand cannot be combined.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from datetime import date

from .models import Workout, WorkoutSet, parse_date
from .stats import (
    best_brzycki_1rm,
    best_epley_1rm,
    brzycki_1rm_or_none,
    compute_prs,
    daily_streak,
    detect_new_prs,
    epley_1rm,
    exercise_display_names,
    week_monday,
    weekly_streak,
    weekly_volumes,
)
from .store import DEFAULT_FILENAME, WorkoutStore

# --------------------------------------------------------------------------
# Set-spec parsing
# --------------------------------------------------------------------------


def parse_set_spec(spec: str) -> list[WorkoutSet]:
    """Parse one ``--sets`` value into a list of sets.

    Tokens are comma-separated; each token is ``R@W`` (one set of R reps at
    W kg) or ``NxR@W`` (N sets of R reps at W kg).  Raises ValueError with a
    clear message on malformed input, non-positive reps/weight included.
    """
    sets: list[WorkoutSet] = []
    tokens = [t.strip() for t in (spec or "").split(",")]
    if not tokens or any(not t for t in tokens):
        raise ValueError(f"invalid --sets value {spec!r}: empty set token")
    for token in tokens:
        if "@" not in token:
            raise ValueError(
                f"invalid set {token!r}: expected REPS@WEIGHT (e.g. 5@100) "
                "or SETSxREPS@WEIGHT (e.g. 5x5@100)"
            )
        left, _, weight_text = token.partition("@")
        try:
            weight = float(weight_text)
        except ValueError:
            raise ValueError(f"invalid weight in set {token!r}: {weight_text!r}") from None
        if "x" in left:
            count_text, _, reps_text = left.partition("x")
            try:
                count = int(count_text)
            except ValueError:
                raise ValueError(f"invalid set count in {token!r}: {count_text!r}") from None
            if count <= 0:
                raise ValueError(f"set count must be positive in {token!r}")
        else:
            count, reps_text = 1, left
        try:
            reps = int(reps_text)
        except ValueError:
            raise ValueError(f"invalid reps in set {token!r}: {reps_text!r}") from None
        # WorkoutSet validates positivity of reps and weight.
        sets.extend(WorkoutSet(reps=reps, weight_kg=weight) for _ in range(count))
    return sets


def build_sets(args: argparse.Namespace) -> list[WorkoutSet]:
    """Resolve ``--sets`` / shorthand flags of ``add`` into a set list."""
    shorthand_given = args.reps is not None or args.weight is not None
    if args.sets and shorthand_given:
        raise ValueError("use either --sets or --reps/--weight, not both")
    if args.sets:
        sets: list[WorkoutSet] = []
        for spec in args.sets:
            sets.extend(parse_set_spec(spec))
        return sets
    if shorthand_given:
        if args.reps is None or args.weight is None:
            raise ValueError("--reps and --weight must be given together")
        if args.num_sets <= 0:
            raise ValueError("--num-sets must be positive")
        one = WorkoutSet(reps=args.reps, weight_kg=args.weight)
        return [one] * args.num_sets
    raise ValueError(
        "no sets given: pass --sets (e.g. --sets 5x5@100) "
        "or --reps/--weight shorthand"
    )


# --------------------------------------------------------------------------
# Formatting helpers
# --------------------------------------------------------------------------


def fmt_weight(w: float) -> str:
    return f"{w:g}"


def fmt_sets(sets: list[WorkoutSet]) -> str:
    return ", ".join(f"{s.reps}x{fmt_weight(float(s.weight_kg))}kg" for s in sets)


def fmt_brzycki(value: float | None) -> str:
    return f"{value:.1f}kg" if value is not None else "n/a (reps>=37)"


PR_LABELS = {
    "e1rm": "best e1RM (Epley)",
    "volume": "best session volume",
    "heaviest": "heaviest set",
}


def fmt_pr_value(kind: str, value: float) -> str:
    if kind == "volume":
        return f"{value:g} kg*reps"
    return f"{value:.1f} kg"


# --------------------------------------------------------------------------
# Subcommands
# --------------------------------------------------------------------------


def cmd_add(store: WorkoutStore, args: argparse.Namespace) -> int:
    workout_date = parse_date(args.date) if args.date else date.today()
    sets = build_sets(args)
    workout = Workout(date=workout_date, exercise=args.exercise, sets=sets)
    existing = store.load()
    new_prs = detect_new_prs(existing, workout)
    saved = store.add(workout)
    print(
        f"Added #{saved.id}: {saved.date.isoformat()} {saved.exercise} "
        f"[{fmt_sets(saved.sets)}] volume={saved.volume:g} kg*reps "
        f"best e1RM (Epley)={best_epley_1rm(saved):.1f}kg "
        f"(Brzycki {fmt_brzycki(best_brzycki_1rm(saved))})"
    )
    for pr in new_prs:
        if pr.previous is None:
            print(f"  NEW PR: {PR_LABELS[pr.kind]} = {fmt_pr_value(pr.kind, pr.value)} "
                  f"(first {pr.exercise} entry)")
        else:
            print(f"  NEW PR: {PR_LABELS[pr.kind]} = {fmt_pr_value(pr.kind, pr.value)} "
                  f"(previous {fmt_pr_value(pr.kind, pr.previous)})")
    return 0


def _filtered(workouts: list[Workout], exercise: str | None) -> list[Workout]:
    if not exercise:
        return workouts
    key = exercise.strip().casefold()
    return [w for w in workouts if w.exercise.casefold() == key]


def cmd_list(store: WorkoutStore, args: argparse.Namespace) -> int:
    if args.limit <= 0:
        raise ValueError("--limit must be positive")
    workouts = _filtered(store.load(), args.exercise)
    workouts.sort(key=lambda w: (w.date, w.id or 0), reverse=True)
    workouts = workouts[: args.limit]
    if not workouts:
        print("No workouts logged.")
        return 0
    for w in workouts:
        print(
            f"#{w.id} {w.date.isoformat()} {w.exercise}: {fmt_sets(w.sets)} "
            f"| volume {w.volume:g} kg*reps | best e1RM (Epley) "
            f"{best_epley_1rm(w):.1f}kg (Brzycki {fmt_brzycki(best_brzycki_1rm(w))})"
        )
    return 0


def cmd_history(store: WorkoutStore, args: argparse.Namespace) -> int:
    workouts = _filtered(store.load(), args.exercise)
    if not workouts:
        print(f"No history for {args.exercise!r}.")
        return 0
    workouts.sort(key=lambda w: (w.date, w.id or 0))
    print(f"History: {workouts[0].exercise} ({len(workouts)} session(s))")
    for w in workouts:
        print(
            f"  #{w.id} {w.date.isoformat()}: {fmt_sets(w.sets)} "
            f"| volume {w.volume:g} kg*reps | best e1RM (Epley) "
            f"{best_epley_1rm(w):.1f}kg (Brzycki {fmt_brzycki(best_brzycki_1rm(w))})"
        )
    return 0


def cmd_summary(store: WorkoutStore, args: argparse.Namespace) -> int:
    workouts = store.load()
    reference = parse_date(args.as_of) if args.as_of else date.today()
    if not workouts:
        print("No workouts logged.")
        print(f"Weekly streak: 0 week(s); daily streak: 0 day(s) (as of {reference})")
        return 0
    names = exercise_display_names(workouts)
    weeks = weekly_volumes(workouts)
    print("Weekly volume (ISO weeks, Monday start; unit kg*reps):")
    for (iso_year, iso_week) in sorted(weeks):
        bucket = weeks[(iso_year, iso_week)]
        monday = date.fromisocalendar(iso_year, iso_week, 1)
        per_exercise = ", ".join(
            f"{names.get(k, k)} {v:g}"
            for k, v in sorted(bucket.items()) if k != "__total__"
        )
        print(
            f"  {iso_year}-W{iso_week:02d} (Mon {monday.isoformat()}): "
            f"total {bucket['__total__']:g} | {per_exercise}"
        )
    print(f"Weekly streak: {weekly_streak(workouts, reference)} consecutive "
          f"ISO week(s) with >=1 workout (as of {reference.isoformat()})")
    print(f"Daily streak: {daily_streak(workouts, reference)} consecutive "
          f"day(s) with >=1 workout (as of {reference.isoformat()})")
    print(f"Total sessions: {len(workouts)}; "
          f"total volume: {sum(w.volume for w in workouts):g} kg*reps")
    return 0


def cmd_prs(store: WorkoutStore, args: argparse.Namespace) -> int:
    workouts = _filtered(store.load(), args.exercise)
    if not workouts:
        print("No workouts logged.")
        return 0
    prs = compute_prs(workouts)
    print("Personal records (e1RM metric: Epley):")
    for key in sorted(prs):
        p = prs[key]
        print(
            f"  {p.exercise}: best e1RM {p.best_e1rm:.1f}kg "
            f"({p.best_e1rm_date.isoformat()}) | best session volume "
            f"{p.best_volume:g} kg*reps ({p.best_volume_date.isoformat()}) | "
            f"heaviest set {fmt_weight(p.heaviest_weight)}kg "
            f"({p.heaviest_weight_date.isoformat()})"
        )
    return 0


CSV_HEADER = [
    "id", "date", "exercise", "set_index", "reps", "weight_kg",
    "volume_kg_reps", "e1rm_epley_kg", "e1rm_brzycki_kg",
]


def workouts_to_csv(workouts: list[Workout]) -> str:
    """CSV text: header plus one row per set."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(CSV_HEADER)
    for w in sorted(workouts, key=lambda x: (x.date, x.id or 0)):
        for i, s in enumerate(w.sets, start=1):
            brzycki = brzycki_1rm_or_none(s.weight_kg, s.reps)
            writer.writerow([
                w.id, w.date.isoformat(), w.exercise, i, s.reps,
                fmt_weight(float(s.weight_kg)), f"{s.volume:g}",
                f"{epley_1rm(s.weight_kg, s.reps):.2f}",
                f"{brzycki:.2f}" if brzycki is not None else "",
            ])
    return buf.getvalue()


def cmd_export(store: WorkoutStore, args: argparse.Namespace) -> int:
    workouts = store.load()
    if args.format == "csv":
        text = workouts_to_csv(workouts)
    else:
        text = json.dumps(
            {"version": 1, "workouts": [w.to_dict() for w in workouts]}, indent=2
        ) + "\n"
    if args.output:
        with open(args.output, "w", encoding="utf-8", newline="") as fh:
            fh.write(text)
        print(f"Exported {len(workouts)} workout(s) to {args.output} ({args.format})")
    else:
        sys.stdout.write(text)
    return 0


def cmd_delete(store: WorkoutStore, args: argparse.Namespace) -> int:
    removed = store.delete(args.id)
    print(f"Deleted #{removed.id}: {removed.date.isoformat()} {removed.exercise} "
          f"[{fmt_sets(removed.sets)}]")
    return 0


# --------------------------------------------------------------------------
# Parser / entry point
# --------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="workout-log",
        description="Strength-training log: track sets, volume, e1RM and PRs. "
                    "Tracking and descriptive statistics only — no training advice.",
    )
    parser.add_argument(
        "--file", default=DEFAULT_FILENAME,
        help=f"JSON data file (default: {DEFAULT_FILENAME})",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_add = sub.add_parser("add", help="add a workout entry")
    p_add.add_argument("exercise", help="exercise name, e.g. Squat or 'Bench Press'")
    p_add.add_argument("--date", help="workout date YYYY-MM-DD (default: today)")
    p_add.add_argument(
        "--sets", action="append", metavar="SPEC",
        help="set spec: 5x5@100 (5 sets x 5 reps @100kg), 5@100, or "
             "comma list 5@100,3@110; repeatable",
    )
    p_add.add_argument("--reps", type=int, help="shorthand: reps per set")
    p_add.add_argument("--weight", type=float, help="shorthand: weight in kg")
    p_add.add_argument("--num-sets", type=int, default=1,
                       help="shorthand: number of uniform sets (default 1)")
    p_add.set_defaults(func=cmd_add)

    p_list = sub.add_parser("list", help="list recent workouts")
    p_list.add_argument("--exercise", help="only this exercise (case-insensitive)")
    p_list.add_argument("--limit", type=int, default=20, help="max entries (default 20)")
    p_list.set_defaults(func=cmd_list)

    p_hist = sub.add_parser("history", help="per-exercise session history")
    p_hist.add_argument("exercise", help="exercise name")
    p_hist.set_defaults(func=cmd_history)

    p_sum = sub.add_parser("summary", help="weekly volume and streaks")
    p_sum.add_argument("--as-of", help="reference date YYYY-MM-DD for streaks "
                                       "(default: today)")
    p_sum.set_defaults(func=cmd_summary)

    p_prs = sub.add_parser("prs", help="personal records per exercise")
    p_prs.add_argument("--exercise", help="only this exercise (case-insensitive)")
    p_prs.set_defaults(func=cmd_prs)

    p_exp = sub.add_parser("export", help="export the log as CSV or JSON")
    p_exp.add_argument("--format", choices=["csv", "json"], required=True)
    p_exp.add_argument("--output", help="output file (default: stdout)")
    p_exp.set_defaults(func=cmd_export)

    p_del = sub.add_parser("delete", help="delete an entry by id")
    p_del.add_argument("id", type=int, help="workout id (see list)")
    p_del.set_defaults(func=cmd_delete)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    store = WorkoutStore(args.file)
    try:
        return args.func(store, args)
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
