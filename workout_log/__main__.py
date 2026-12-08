"""Allow ``python -m workout_log ...``."""

from .cli import main

if __name__ == "__main__":
    raise SystemExit(main())
