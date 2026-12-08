"""Data models for workout-log.

A *workout entry* is one exercise performed on one date, consisting of one
or more sets.  Each set has a repetition count and a load in kilograms.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date


@dataclass(frozen=True)
class WorkoutSet:
    """One set: ``reps`` repetitions at ``weight_kg`` kilograms."""

    reps: int
    weight_kg: float

    def __post_init__(self) -> None:
        if not isinstance(self.reps, int) or isinstance(self.reps, bool):
            raise ValueError(f"reps must be an integer, got {self.reps!r}")
        if self.reps <= 0:
            raise ValueError(f"reps must be positive, got {self.reps}")
        if self.weight_kg is None or float(self.weight_kg) <= 0:
            raise ValueError(f"weight_kg must be positive, got {self.weight_kg!r}")

    @property
    def volume(self) -> float:
        """Training volume of this set in kg·reps: reps × weight_kg."""
        return self.reps * float(self.weight_kg)

    def to_dict(self) -> dict:
        return {"reps": self.reps, "weight_kg": float(self.weight_kg)}

    @classmethod
    def from_dict(cls, data: dict) -> "WorkoutSet":
        return cls(reps=int(data["reps"]), weight_kg=float(data["weight_kg"]))


@dataclass
class Workout:
    """One logged exercise session on a given date."""

    date: date
    exercise: str
    sets: list[WorkoutSet]
    id: int | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.date, date):
            raise ValueError(f"date must be a datetime.date, got {self.date!r}")
        name = (self.exercise or "").strip()
        if not name:
            raise ValueError("exercise name must not be empty")
        self.exercise = name
        if not self.sets:
            raise ValueError("a workout must contain at least one set")

    @property
    def volume(self) -> float:
        """Session volume: Σ reps × weight_kg over all sets (kg·reps)."""
        return sum(s.volume for s in self.sets)

    @property
    def heaviest_set_weight(self) -> float:
        """Heaviest single-set load in this session, in kg."""
        return max(float(s.weight_kg) for s in self.sets)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "date": self.date.isoformat(),
            "exercise": self.exercise,
            "sets": [s.to_dict() for s in self.sets],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "Workout":
        return cls(
            id=data.get("id"),
            date=date.fromisoformat(data["date"]),
            exercise=data["exercise"],
            sets=[WorkoutSet.from_dict(s) for s in data["sets"]],
        )


def parse_date(value: str) -> date:
    """Parse a strict ``YYYY-MM-DD`` date, raising ValueError otherwise."""
    text = (value or "").strip()
    try:
        parsed = date.fromisoformat(text)
    except ValueError:
        raise ValueError(
            f"invalid date {value!r}: expected YYYY-MM-DD (e.g. 2026-12-08)"
        ) from None
    # date.fromisoformat in 3.11+ also accepts YYYYMMDD; enforce the dashes.
    if parsed.isoformat() != text:
        raise ValueError(
            f"invalid date {value!r}: expected YYYY-MM-DD (e.g. 2026-12-08)"
        )
    return parsed
