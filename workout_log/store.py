"""JSON persistence for workout-log.

Data file format (version 1)::

    {
      "version": 1,
      "workouts": [
        {"id": 1, "date": "2026-12-08", "exercise": "Squat",
         "sets": [{"reps": 5, "weight_kg": 100.0}, ...]},
        ...
      ]
    }

IDs are positive integers assigned sequentially (max existing id + 1) and
are never reused within a file's lifetime except after deletions of the
highest id — they exist so ``delete`` can address one entry unambiguously.
"""

from __future__ import annotations

import json
from pathlib import Path

from .models import Workout

FORMAT_VERSION = 1
DEFAULT_FILENAME = "workout-log.json"


class WorkoutStore:
    """Load/save the workout log from a JSON file."""

    def __init__(self, path: str | Path):
        self.path = Path(path)

    def load(self) -> list[Workout]:
        """All workouts in file order; empty list if the file does not exist."""
        if not self.path.exists():
            return []
        try:
            raw = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"data file {self.path} is not valid JSON: {exc}") from None
        entries = raw.get("workouts", []) if isinstance(raw, dict) else raw
        if not isinstance(entries, list):
            raise ValueError(f"data file {self.path}: 'workouts' must be a list")
        return [Workout.from_dict(e) for e in entries]

    def save(self, workouts: list[Workout]) -> None:
        payload = {
            "version": FORMAT_VERSION,
            "workouts": [w.to_dict() for w in workouts],
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(self.path.suffix + ".tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)

    def add(self, workout: Workout) -> Workout:
        """Append ``workout``, assigning it the next id. Returns it with id set."""
        workouts = self.load()
        next_id = max((w.id or 0 for w in workouts), default=0) + 1
        workout.id = next_id
        workouts.append(workout)
        self.save(workouts)
        return workout

    def delete(self, workout_id: int) -> Workout:
        """Remove the workout with ``workout_id``; ValueError if absent."""
        workouts = self.load()
        for i, w in enumerate(workouts):
            if w.id == workout_id:
                removed = workouts.pop(i)
                self.save(workouts)
                return removed
        raise ValueError(f"no workout with id {workout_id}")
