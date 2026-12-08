"""Statistics for workout-log: volume, estimated 1RM, PRs, weeks, streaks.

Formulas
--------
Training volume (per set / session / week)::

    volume = Σ (reps × weight_kg)          [unit: kg·reps]

Estimated one-rep maximum (e1RM) from a set of ``r`` reps at weight ``w``:

* Epley (1985):   ``e1RM = w × (1 + r / 30)``
* Brzycki (1993): ``e1RM = w × 36 / (37 − r)``

Both are *estimates*.  They are most reliable for low rep counts
(roughly ``r ≤ 10``) and become increasingly speculative above that.
Brzycki is mathematically undefined at ``r = 37`` (division by zero) and
meaningless for ``r > 37``; this module raises ``ValueError`` there.

This project uses the **Epley** estimate as its PR metric (it stays defined
for every positive rep count), and shows Brzycki alongside it where defined.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from .models import Workout, WorkoutSet

# --------------------------------------------------------------------------
# Estimated one-rep max
# --------------------------------------------------------------------------


def epley_1rm(weight_kg: float, reps: int) -> float:
    """Epley estimated 1RM: ``w × (1 + r/30)``.

    Worked example: 100 kg × 5 reps → 100 × (1 + 5/30) = 116.666... kg.
    Valid for any positive rep count; most reliable for ``reps ≤ 10``.
    """
    _validate_set_inputs(weight_kg, reps)
    return float(weight_kg) * (1.0 + reps / 30.0)


def brzycki_1rm(weight_kg: float, reps: int) -> float:
    """Brzycki estimated 1RM: ``w × 36 / (37 − r)``.

    Worked example: 100 kg × 5 reps → 100 × 36 / 32 = 112.5 kg.
    Undefined at ``reps = 37`` and meaningless above it — raises ValueError.
    Most reliable for ``reps ≤ 10``.
    """
    _validate_set_inputs(weight_kg, reps)
    if reps >= 37:
        raise ValueError(
            f"Brzycki e1RM is undefined for reps >= 37 (got {reps}): "
            "the formula w*36/(37-r) divides by zero at r=37"
        )
    return float(weight_kg) * 36.0 / (37.0 - reps)


def brzycki_1rm_or_none(weight_kg: float, reps: int) -> float | None:
    """Brzycki e1RM, or ``None`` when undefined (reps ≥ 37)."""
    try:
        return brzycki_1rm(weight_kg, reps)
    except ValueError:
        return None


def _validate_set_inputs(weight_kg: float, reps: int) -> None:
    if not isinstance(reps, int) or isinstance(reps, bool) or reps <= 0:
        raise ValueError(f"reps must be a positive integer, got {reps!r}")
    if weight_kg is None or float(weight_kg) <= 0:
        raise ValueError(f"weight_kg must be positive, got {weight_kg!r}")


def best_epley_1rm(workout: Workout) -> float:
    """Best (highest) Epley e1RM among a workout's sets."""
    return max(epley_1rm(s.weight_kg, s.reps) for s in workout.sets)


def best_brzycki_1rm(workout: Workout) -> float | None:
    """Best Brzycki e1RM among a workout's sets, or None if none defined."""
    values = [
        v for v in (brzycki_1rm_or_none(s.weight_kg, s.reps) for s in workout.sets)
        if v is not None
    ]
    return max(values) if values else None


def session_volume(sets: list[WorkoutSet]) -> float:
    """Σ reps × weight_kg over ``sets`` (kg·reps)."""
    return sum(s.volume for s in sets)


# --------------------------------------------------------------------------
# Personal records
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class ExercisePRs:
    """Current personal records for one exercise."""

    exercise: str
    best_e1rm: float          # Epley, kg
    best_e1rm_date: date
    best_volume: float        # best single-session volume, kg·reps
    best_volume_date: date
    heaviest_weight: float    # heaviest single set, kg
    heaviest_weight_date: date


def _norm(name: str) -> str:
    return name.strip().casefold()


def compute_prs(workouts: list[Workout]) -> dict[str, ExercisePRs]:
    """Compute PRs per exercise (keyed by case-folded exercise name)."""
    prs: dict[str, ExercisePRs] = {}
    # Chronological order so "date achieved" is the first date the record
    # value was reached (strictly-greater comparisons keep the earliest).
    for w in sorted(workouts, key=lambda x: (x.date, x.id or 0)):
        key = _norm(w.exercise)
        e1rm = best_epley_1rm(w)
        vol = w.volume
        heavy = w.heaviest_set_weight
        cur = prs.get(key)
        if cur is None:
            prs[key] = ExercisePRs(
                exercise=w.exercise,
                best_e1rm=e1rm, best_e1rm_date=w.date,
                best_volume=vol, best_volume_date=w.date,
                heaviest_weight=heavy, heaviest_weight_date=w.date,
            )
        else:
            prs[key] = ExercisePRs(
                exercise=cur.exercise,
                best_e1rm=e1rm if e1rm > cur.best_e1rm else cur.best_e1rm,
                best_e1rm_date=w.date if e1rm > cur.best_e1rm else cur.best_e1rm_date,
                best_volume=vol if vol > cur.best_volume else cur.best_volume,
                best_volume_date=w.date if vol > cur.best_volume else cur.best_volume_date,
                heaviest_weight=heavy if heavy > cur.heaviest_weight else cur.heaviest_weight,
                heaviest_weight_date=(
                    w.date if heavy > cur.heaviest_weight else cur.heaviest_weight_date
                ),
            )
    return prs


@dataclass(frozen=True)
class NewPR:
    """A personal record set by a newly added workout."""

    kind: str            # "e1rm" | "volume" | "heaviest"
    exercise: str
    value: float
    previous: float | None   # None when this is the first entry for the exercise


def detect_new_prs(existing: list[Workout], new: Workout) -> list[NewPR]:
    """PRs that ``new`` sets relative to ``existing`` (prior workouts only).

    A first-ever entry for an exercise counts as setting all three PRs
    (with ``previous=None``).  Equal values do *not* count as new PRs —
    the record must be strictly exceeded.
    """
    key = _norm(new.exercise)
    prior = [w for w in existing if _norm(w.exercise) == key]
    new_e1rm = best_epley_1rm(new)
    new_vol = new.volume
    new_heavy = new.heaviest_set_weight

    if not prior:
        return [
            NewPR("e1rm", new.exercise, new_e1rm, None),
            NewPR("volume", new.exercise, new_vol, None),
            NewPR("heaviest", new.exercise, new_heavy, None),
        ]

    prev = compute_prs(prior)[key]
    found: list[NewPR] = []
    if new_e1rm > prev.best_e1rm:
        found.append(NewPR("e1rm", new.exercise, new_e1rm, prev.best_e1rm))
    if new_vol > prev.best_volume:
        found.append(NewPR("volume", new.exercise, new_vol, prev.best_volume))
    if new_heavy > prev.heaviest_weight:
        found.append(NewPR("heaviest", new.exercise, new_heavy, prev.heaviest_weight))
    return found


# --------------------------------------------------------------------------
# ISO weeks and streaks
# --------------------------------------------------------------------------


def iso_week_key(d: date) -> tuple[int, int]:
    """(ISO year, ISO week number) for ``d`` — weeks start on Monday."""
    iso = d.isocalendar()
    return (iso.year, iso.week)


def week_monday(d: date) -> date:
    """Monday of the ISO week containing ``d``."""
    return d - timedelta(days=d.weekday())


def weekly_volumes(
    workouts: list[Workout],
) -> dict[tuple[int, int], dict[str, float]]:
    """Volume per ISO week per exercise, plus a ``__total__`` entry.

    Returns ``{(iso_year, iso_week): {exercise: volume, "__total__": total}}``
    with exercise keys case-folded for stable grouping; use
    :func:`exercise_display_names` for pretty labels.
    """
    weeks: dict[tuple[int, int], dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    for w in workouts:
        bucket = weeks[iso_week_key(w.date)]
        bucket[_norm(w.exercise)] += w.volume
        bucket["__total__"] += w.volume
    return {k: dict(v) for k, v in weeks.items()}


def exercise_display_names(workouts: list[Workout]) -> dict[str, str]:
    """Map case-folded exercise name → first-seen display spelling."""
    names: dict[str, str] = {}
    for w in workouts:
        names.setdefault(_norm(w.exercise), w.exercise)
    return names


def weekly_streak(workouts: list[Workout], reference: date) -> int:
    """Current streak of consecutive ISO weeks with ≥1 workout.

    Precise definition: let W be the ISO week containing ``reference``.
    If W contains a workout, the streak counts W and each immediately
    preceding week that also contains a workout, stopping at the first
    empty week.  If W is still empty (you simply have not trained yet
    this week), counting starts at the previous week instead, so the
    streak is not reported as broken until a whole week passes empty.
    """
    mondays = {week_monday(w.date) for w in workouts}
    cursor = week_monday(reference)
    if cursor not in mondays:
        cursor -= timedelta(days=7)
    streak = 0
    while cursor in mondays:
        streak += 1
        cursor -= timedelta(days=7)
    return streak


def daily_streak(workouts: list[Workout], reference: date) -> int:
    """Current streak of consecutive days with ≥1 workout.

    Precise definition: if ``reference`` itself has a workout, count it
    and each immediately preceding day with a workout.  If not, counting
    starts yesterday, so the streak only breaks after a full empty day.
    """
    days = {w.date for w in workouts}
    cursor = reference if reference in days else reference - timedelta(days=1)
    streak = 0
    while cursor in days:
        streak += 1
        cursor -= timedelta(days=1)
    return streak
