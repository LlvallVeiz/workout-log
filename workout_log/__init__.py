"""workout-log: a strength-training log CLI (Python stdlib only).

Tracking and descriptive statistics only — no training advice.
"""

from .models import Workout, WorkoutSet, parse_date
from .stats import brzycki_1rm, compute_prs, epley_1rm, session_volume
from .store import WorkoutStore

__all__ = [
    "Workout",
    "WorkoutSet",
    "WorkoutStore",
    "brzycki_1rm",
    "compute_prs",
    "epley_1rm",
    "parse_date",
    "session_volume",
]

__version__ = "1.0.0"
