"""Tests for workout-log (unittest, stdlib only).

Run from the project root:  python -m unittest discover -s tests -v
All file tests use temporary files — real data is never touched.
"""

import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from workout_log.cli import main, parse_set_spec, workouts_to_csv
from workout_log.models import Workout, WorkoutSet, parse_date
from workout_log.stats import (
    brzycki_1rm,
    brzycki_1rm_or_none,
    compute_prs,
    daily_streak,
    detect_new_prs,
    epley_1rm,
    iso_week_key,
    session_volume,
    week_monday,
    weekly_streak,
    weekly_volumes,
)
from workout_log.store import WorkoutStore


def make_workout(day, exercise="Squat", sets=((5, 100.0),), wid=None):
    return Workout(
        id=wid,
        date=date.fromisoformat(day),
        exercise=exercise,
        sets=[WorkoutSet(reps=r, weight_kg=w) for r, w in sets],
    )


class TestE1RM(unittest.TestCase):
    def test_epley_known_case(self):
        # 100 kg x 5 reps -> 100 * (1 + 5/30) = 116.666...
        self.assertAlmostEqual(epley_1rm(100.0, 5), 116.66666666666667, places=10)

    def test_epley_single_rep(self):
        self.assertAlmostEqual(epley_1rm(100.0, 1), 100.0 * 31 / 30, places=10)

    def test_brzycki_known_case(self):
        # 100 kg x 5 reps -> 100 * 36 / 32 = 112.5
        self.assertAlmostEqual(brzycki_1rm(100.0, 5), 112.5, places=10)

    def test_brzycki_r37_rejected(self):
        with self.assertRaises(ValueError):
            brzycki_1rm(100.0, 37)
        with self.assertRaises(ValueError):
            brzycki_1rm(100.0, 40)
        self.assertIsNone(brzycki_1rm_or_none(100.0, 37))

    def test_e1rm_rejects_non_positive(self):
        with self.assertRaises(ValueError):
            epley_1rm(0.0, 5)
        with self.assertRaises(ValueError):
            epley_1rm(100.0, 0)
        with self.assertRaises(ValueError):
            brzycki_1rm(-10.0, 5)


class TestVolume(unittest.TestCase):
    def test_session_volume_aggregation(self):
        sets = [WorkoutSet(5, 100.0), WorkoutSet(5, 100.0), WorkoutSet(3, 110.0)]
        # 500 + 500 + 330 = 1330 kg*reps
        self.assertEqual(session_volume(sets), 1330.0)

    def test_workout_volume_property(self):
        w = make_workout("2026-12-08", sets=((5, 100.0), (2, 120.0)))
        self.assertEqual(w.volume, 740.0)

    def test_weekly_volume_aggregation(self):
        workouts = [
            make_workout("2026-12-07", "Squat", ((5, 100.0),)),
            make_workout("2026-12-08", "Squat", ((5, 100.0),)),
            make_workout("2026-12-08", "Bench Press", ((8, 60.0),)),
            make_workout("2026-12-14", "Squat", ((5, 100.0),)),
        ]
        weeks = weekly_volumes(workouts)
        self.assertEqual(weeks[(2026, 50)]["squat"], 1000.0)
        self.assertEqual(weeks[(2026, 50)]["bench press"], 480.0)
        self.assertEqual(weeks[(2026, 50)]["__total__"], 1480.0)
        self.assertEqual(weeks[(2026, 51)]["__total__"], 500.0)


class TestWeeklyGrouping(unittest.TestCase):
    def test_month_boundary_same_iso_week(self):
        # 2026-11-30 is a Monday; 2026-12-01 (Tuesday) is the SAME ISO week
        # even though the calendar month changed.
        mon = date(2026, 11, 30)
        tue = date(2026, 12, 1)
        self.assertEqual(mon.weekday(), 0)
        self.assertEqual(iso_week_key(mon), (2026, 49))
        self.assertEqual(iso_week_key(mon), iso_week_key(tue))
        self.assertEqual(week_monday(tue), mon)
        workouts = [
            make_workout("2026-11-30", sets=((5, 100.0),)),
            make_workout("2026-12-01", sets=((5, 100.0),)),
        ]
        weeks = weekly_volumes(workouts)
        self.assertEqual(list(weeks.keys()), [(2026, 49)])
        self.assertEqual(weeks[(2026, 49)]["__total__"], 1000.0)

    def test_year_boundary_iso_week(self):
        # 2025-12-29 belongs to ISO year 2026, week 1.
        self.assertEqual(iso_week_key(date(2025, 12, 29)), (2026, 1))
        self.assertEqual(iso_week_key(date(2026, 1, 1)), (2026, 1))

    def test_week_monday(self):
        self.assertEqual(week_monday(date(2026, 12, 6)), date(2026, 11, 30))  # Sunday
        self.assertEqual(week_monday(date(2026, 12, 8)), date(2026, 12, 7))   # Tuesday


class TestPRs(unittest.TestCase):
    def test_new_pr_flagged(self):
        existing = [make_workout("2026-12-01", sets=((5, 100.0),))]
        stronger = make_workout("2026-12-08", sets=((5, 110.0),))
        prs = detect_new_prs(existing, stronger)
        kinds = {p.kind for p in prs}
        self.assertEqual(kinds, {"e1rm", "volume", "heaviest"})
        e1rm_pr = next(p for p in prs if p.kind == "e1rm")
        self.assertAlmostEqual(e1rm_pr.previous, epley_1rm(100.0, 5))
        self.assertAlmostEqual(e1rm_pr.value, epley_1rm(110.0, 5))

    def test_non_pr_not_flagged(self):
        existing = [make_workout("2026-12-01", sets=((5, 100.0),))]
        weaker = make_workout("2026-12-08", sets=((5, 90.0),))
        self.assertEqual(detect_new_prs(existing, weaker), [])

    def test_equal_value_is_not_a_new_pr(self):
        existing = [make_workout("2026-12-01", sets=((5, 100.0),))]
        same = make_workout("2026-12-08", sets=((5, 100.0),))
        self.assertEqual(detect_new_prs(existing, same), [])

    def test_first_entry_sets_all_prs(self):
        prs = detect_new_prs([], make_workout("2026-12-08"))
        self.assertEqual({p.kind for p in prs}, {"e1rm", "volume", "heaviest"})
        self.assertTrue(all(p.previous is None for p in prs))

    def test_volume_pr_without_e1rm_pr(self):
        # More total volume but a lower best e1RM.
        existing = [make_workout("2026-12-01", sets=((1, 150.0),))]          # vol 150, e1RM 155
        new = make_workout("2026-12-08", sets=((10, 50.0), (10, 50.0)))      # vol 1000, e1RM 66.7
        kinds = {p.kind for p in detect_new_prs(existing, new)}
        self.assertEqual(kinds, {"volume"})

    def test_compute_prs_dates(self):
        workouts = [
            make_workout("2026-12-08", sets=((5, 110.0),), wid=2),
            make_workout("2026-12-01", sets=((5, 100.0),), wid=1),
            make_workout("2026-12-15", sets=((5, 110.0),), wid=3),  # ties: earliest date kept
        ]
        pr = compute_prs(workouts)["squat"]
        self.assertAlmostEqual(pr.best_e1rm, epley_1rm(110.0, 5))
        self.assertEqual(pr.best_e1rm_date, date(2026, 12, 8))
        self.assertEqual(pr.heaviest_weight, 110.0)
        self.assertEqual(pr.best_volume, 550.0)


class TestStreaks(unittest.TestCase):
    def test_weekly_streak(self):
        workouts = [
            make_workout("2026-11-24"),  # W48
            make_workout("2026-12-01"),  # W49
            make_workout("2026-12-08"),  # W50
        ]
        self.assertEqual(weekly_streak(workouts, date(2026, 12, 8)), 3)
        # Current week (W51) still empty: streak counts through last week.
        self.assertEqual(weekly_streak(workouts, date(2026, 12, 14)), 3)
        # A full empty week (W51) has passed: streak broken.
        self.assertEqual(weekly_streak(workouts, date(2026, 12, 21)), 0)

    def test_weekly_streak_gap(self):
        workouts = [make_workout("2026-11-24"), make_workout("2026-12-08")]
        self.assertEqual(weekly_streak(workouts, date(2026, 12, 8)), 1)

    def test_daily_streak(self):
        workouts = [
            make_workout("2026-12-06"),
            make_workout("2026-12-07"),
            make_workout("2026-12-08"),
        ]
        self.assertEqual(daily_streak(workouts, date(2026, 12, 8)), 3)
        self.assertEqual(daily_streak(workouts, date(2026, 12, 9)), 3)  # today pending
        self.assertEqual(daily_streak(workouts, date(2026, 12, 10)), 0)  # full empty day

    def test_streaks_empty_log(self):
        self.assertEqual(weekly_streak([], date(2026, 12, 8)), 0)
        self.assertEqual(daily_streak([], date(2026, 12, 8)), 0)


class TestValidation(unittest.TestCase):
    def test_non_positive_reps_and_weight(self):
        with self.assertRaises(ValueError):
            WorkoutSet(reps=0, weight_kg=100.0)
        with self.assertRaises(ValueError):
            WorkoutSet(reps=5, weight_kg=0.0)
        with self.assertRaises(ValueError):
            WorkoutSet(reps=-3, weight_kg=100.0)

    def test_empty_exercise_rejected(self):
        with self.assertRaises(ValueError):
            make_workout("2026-12-08", exercise="   ")

    def test_malformed_dates_rejected(self):
        for bad in ["08-12-2026", "2026/12/08", "2026-13-01", "20261208", "", "today"]:
            with self.assertRaises(ValueError, msg=bad):
                parse_date(bad)
        self.assertEqual(parse_date("2026-12-08"), date(2026, 12, 8))

    def test_empty_sets_rejected(self):
        with self.assertRaises(ValueError):
            Workout(date=date(2026, 12, 8), exercise="Squat", sets=[])

    def test_set_spec_parsing(self):
        self.assertEqual(len(parse_set_spec("5x5@100")), 5)
        self.assertEqual(parse_set_spec("5@100"), [WorkoutSet(5, 100.0)])
        mixed = parse_set_spec("5@100,3@110.5")
        self.assertEqual(mixed, [WorkoutSet(5, 100.0), WorkoutSet(3, 110.5)])
        for bad in ["5x5", "abc@100", "5@abc", "0@100", "5@0", "0x5@100", "", "5@100,"]:
            with self.assertRaises(ValueError, msg=bad):
                parse_set_spec(bad)


class StoreTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "log.json"
        self.store = WorkoutStore(self.path)

    def tearDown(self):
        self.tmp.cleanup()


class TestStoreRoundTrip(StoreTestCase):
    def test_add_list_round_trip(self):
        self.assertEqual(self.store.load(), [])  # missing file -> empty
        saved = self.store.add(make_workout("2026-12-08", sets=((5, 100.0), (3, 110.0))))
        self.assertEqual(saved.id, 1)
        loaded = self.store.load()
        self.assertEqual(len(loaded), 1)
        self.assertEqual(loaded[0].exercise, "Squat")
        self.assertEqual(loaded[0].sets, [WorkoutSet(5, 100.0), WorkoutSet(3, 110.0)])
        self.assertEqual(loaded[0].date, date(2026, 12, 8))

    def test_ids_increment_and_delete(self):
        self.store.add(make_workout("2026-12-01"))
        second = self.store.add(make_workout("2026-12-08"))
        self.assertEqual(second.id, 2)
        removed = self.store.delete(1)
        self.assertEqual(removed.id, 1)
        self.assertEqual([w.id for w in self.store.load()], [2])
        with self.assertRaises(ValueError):
            self.store.delete(99)

    def test_json_file_shape(self):
        self.store.add(make_workout("2026-12-08"))
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(raw["version"], 1)
        self.assertEqual(raw["workouts"][0]["sets"][0], {"reps": 5, "weight_kg": 100.0})


class TestExport(StoreTestCase):
    def test_csv_shape_header_and_rows(self):
        self.store.add(make_workout("2026-12-08", "Squat", ((5, 100.0), (3, 110.0))))
        self.store.add(make_workout("2026-12-08", "Bench Press", ((8, 60.0),)))
        rows = list(csv.reader(io.StringIO(workouts_to_csv(self.store.load()))))
        self.assertEqual(
            rows[0],
            ["id", "date", "exercise", "set_index", "reps", "weight_kg",
             "volume_kg_reps", "e1rm_epley_kg", "e1rm_brzycki_kg"],
        )
        self.assertEqual(len(rows), 1 + 3)  # header + one row per set
        self.assertEqual(rows[1][:6], ["1", "2026-12-08", "Squat", "1", "5", "100"])
        self.assertAlmostEqual(float(rows[1][7]), 116.67, places=2)
        self.assertAlmostEqual(float(rows[1][8]), 112.50, places=2)

    def test_csv_empty_log_header_only(self):
        rows = list(csv.reader(io.StringIO(workouts_to_csv([]))))
        self.assertEqual(len(rows), 1)


class TestCLI(StoreTestCase):
    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(["--file", str(self.path), *argv])
        return code, out.getvalue(), err.getvalue()

    def test_cli_smoke_add_list_prs_summary(self):
        code, out, _ = self.run_cli(
            "add", "Squat", "--date", "2026-12-08", "--sets", "5x5@100")
        self.assertEqual(code, 0)
        self.assertIn("Added #1", out)
        self.assertIn("NEW PR", out)
        self.assertIn("116.7", out)  # Epley for 100x5, 1 decimal

        code, out, _ = self.run_cli(
            "add", "Squat", "--date", "2026-12-15", "--sets", "3@120")
        self.assertEqual(code, 0)
        self.assertIn("NEW PR: best e1RM (Epley) = 132.0 kg", out)

        code, out, _ = self.run_cli("list")
        self.assertEqual(code, 0)
        self.assertIn("Squat", out)

        code, out, _ = self.run_cli("history", "squat")
        self.assertEqual(code, 0)
        self.assertIn("2 session(s)", out)

        code, out, _ = self.run_cli("prs")
        self.assertEqual(code, 0)
        self.assertIn("best e1RM 132.0kg (2026-12-15)", out)
        self.assertIn("best session volume 2500 kg*reps (2026-12-08)", out)

        code, out, _ = self.run_cli("summary", "--as-of", "2026-12-15")
        self.assertEqual(code, 0)
        self.assertIn("2026-W50", out)
        self.assertIn("Weekly streak: 2", out)

        code, out, _ = self.run_cli("export", "--format", "csv")
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("id,date,exercise"))

        code, out, _ = self.run_cli("delete", "2")
        self.assertEqual(code, 0)
        self.assertIn("Deleted #2", out)

    def test_cli_shorthand_add(self):
        code, out, _ = self.run_cli(
            "add", "Bench Press", "--date", "2026-12-08",
            "--reps", "8", "--weight", "60", "--num-sets", "3")
        self.assertEqual(code, 0)
        loaded = self.store.load()
        self.assertEqual(len(loaded[0].sets), 3)
        self.assertEqual(loaded[0].volume, 1440.0)

    def test_cli_invalid_input_nonzero_exit(self):
        for argv in [
            ("add", "Squat", "--sets", "5@0"),
            ("add", "Squat", "--sets", "0@100"),
            ("add", "Squat", "--date", "08/12/2026", "--sets", "5@100"),
            ("add", "  ", "--sets", "5@100"),
            ("add", "Squat"),  # no sets at all
            ("add", "Squat", "--sets", "5@100", "--reps", "5", "--weight", "100"),
            ("delete", "42"),
        ]:
            code, _, err = self.run_cli(*argv)
            self.assertNotEqual(code, 0, msg=str(argv))
            self.assertIn("error:", err, msg=str(argv))

    def test_cli_list_filter_and_limit(self):
        self.run_cli("add", "Squat", "--date", "2026-12-01", "--sets", "5@100")
        self.run_cli("add", "Bench Press", "--date", "2026-12-02", "--sets", "5@60")
        self.run_cli("add", "Squat", "--date", "2026-12-03", "--sets", "5@105")
        code, out, _ = self.run_cli("list", "--exercise", "squat", "--limit", "1")
        self.assertEqual(code, 0)
        self.assertIn("#3", out)
        self.assertNotIn("Bench Press", out)


if __name__ == "__main__":
    unittest.main()
