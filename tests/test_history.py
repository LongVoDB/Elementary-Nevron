"""Completed trials can be revisited without reopening or editing them."""

import csv
import io
import json
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime
from pathlib import Path
from threading import Event
from unittest.mock import patch

from experiment import Experiment, TrialError


EMPTY_ANSWER = {"total_failed_passwords": 0, "failed_by_hour": {}, "failed_by_ip": {}, "leaders": []}


def answer(code, path):
    return {"status": "ok", "error": "", "output": EMPTY_ANSWER}


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name)
        self.log = self.root / "test.log"
        self.log.touch()

    def finish(self, exp, *, human, label, work_seconds):
        tid = exp.new(1, "human" if human else "none")
        for entry in exp.state()["participants"]:
            exp.submit(entry["id"], label, "Counted all failures.", "print(0)", work_seconds)
        exp.run(exp.lock(), executor=answer)
        return tid

    def test_history_reopens_durable_results_without_changing_current_trial(self):
        exp = Experiment(self.root, self.log)
        first = self.finish(exp, human=True, label="Earlier run", work_seconds=120)
        exp.archive()
        current = self.finish(exp, human=False, label="Later run", work_seconds=45)
        reopened = Experiment(self.root, self.log)
        second_row, first_row = reopened.history()["trials"]
        self.assertEqual((second_row["id"], second_row["active"]), (current, True))
        self.assertEqual((first_row["id"], first_row["active"]), (first, False))
        self.assertEqual((first_row["participants"], first_row["human_count"], first_row["ai_count"]), (2, 1, 1))
        for row in (first_row, second_row):
            for key in ("created_at", "completed_at"):
                self.assertTrue(row[key].endswith("Z"))
                self.assertIsNotNone(datetime.fromisoformat(row[key].replace("Z", "+00:00")).tzinfo)
            self.assertLessEqual(row["created_at"], row["completed_at"])
        report = reopened.results(trial_id=first)
        self.assertNotIn("reference", report)
        self.assertEqual([p["label"] for p in report["participants"]], ["Earlier run"] * 2)
        self.assertEqual(reopened.results(audit=True, trial_id=first)["reference"], EMPTY_ANSWER)
        csv_rows = list(csv.DictReader(io.StringIO(reopened.csv(trial_id=first))))
        self.assertEqual([(p["trial_id"], p["solving_time_seconds"]) for p in csv_rows],
                         [(str(first), "120.0")] * 2)
        self.assertEqual(reopened.state()["id"], current)
        self.assertEqual(reopened.results()["participants"][0]["label"], "Later run")

    def test_blind_trials_block_every_historical_read_and_incomplete_trials_do_not_appear(self):
        exp = Experiment(self.root, self.log)
        first = self.finish(exp, human=False, label="Graded", work_seconds=10)
        exp.archive()
        second = exp.new(1, "none")
        exp.submit("ai-1", "In progress", "method", "print(0)")
        for phase in ("open", "grading", "locked"):
            if phase == "grading":
                exp.lock()
            elif phase == "locked":
                exp.recover()
            self.assertEqual(exp.state()["phase"], phase)
            for read in (exp.history, lambda: exp.results(trial_id=first),
                         lambda: exp.results(audit=True, trial_id=first), lambda: exp.csv(trial_id=first)):
                with self.subTest(phase=phase), self.assertRaises(TrialError) as error:
                    read()
                self.assertEqual(error.exception.status, 403)
        exp.archive()
        self.assertEqual([r["id"] for r in exp.history()["trials"]], [first])
        for invalid in (second, 9999, -1, True, "1", 2**65):
            with self.subTest(invalid=invalid), self.assertRaises(TrialError) as error:
                exp.results(trial_id=invalid)
            self.assertEqual(error.exception.status, 404)
        other = Experiment(self.root / "another-user", self.log)
        self.assertEqual(other.history(), {"trials": []})
        with self.assertRaises(TrialError) as error:
            other.results(trial_id=first)
        self.assertEqual(error.exception.status, 404)

    def test_legacy_graded_trial_retains_unknown_dates_during_concurrent_startup(self):
        with closing(sqlite3.connect(self.root / "trials.sqlite3")) as db:
            db.execute("CREATE TABLE trials(id INTEGER PRIMARY KEY, active INTEGER UNIQUE, "
                       "phase TEXT, reference TEXT, message TEXT)")
            db.execute("INSERT INTO trials VALUES (12, NULL, 'graded', ?, '')", (json.dumps(EMPTY_ANSWER),))
            db.commit()
        with ThreadPoolExecutor(max_workers=4) as pool:
            histories = list(pool.map(lambda _: Experiment(self.root, self.log).history(), range(4)))
        expected = {"id": 12, "active": False, "participants": 0, "human_count": 0,
                    "ai_count": 0, "created_at": None, "completed_at": None}
        self.assertEqual(histories, [{"trials": [expected]}] * 4)
        exp = Experiment(self.root, self.log)
        self.assertEqual(exp.results(audit=True, trial_id=12)["reference"], EMPTY_ANSWER)

    def test_grading_steps_resume_across_requests_keep_reference_private_and_retry_only_missing_entries(self):
        exp = Experiment(self.root, self.log)
        tid = exp.new(2, "none")
        for i in (1, 2):
            exp.submit(f"ai-{i}", f"AI {i}", "method", f"code {i}")
        calls = []

        def executor(code, path):
            calls.append(code)
            if len(calls) == 2:
                return {"status": "unavailable", "error": "try again"}
            return answer(code, path)

        with self.assertRaises(TrialError) as error:
            exp.grade_step(tid, executor)
        self.assertEqual(error.exception.status, 409)
        with self.assertRaises(TrialError) as error:
            exp.grade_step(tid + 1, executor)
        self.assertEqual(error.exception.status, 404)
        exp.lock()
        self.assertEqual(exp.grade_step(tid, executor), "grading")
        self.assertEqual(calls, ["code 1"])
        self.assertNotIn("reference", exp.state())
        with self.assertRaises(TrialError):
            exp.results(audit=True)
        with exp.connect() as db:
            self.assertEqual(json.loads(db.execute("SELECT reference FROM trials").fetchone()[0]), EMPTY_ANSWER)
        with patch("experiment.analyze", side_effect=AssertionError("The stored key should be reused.")):
            exp = Experiment(self.root, self.log)
            self.assertEqual(exp.grade_step(tid, executor), "locked")
            self.assertIn("try again", exp.state()["message"])
            self.assertEqual(exp.grade_step(tid, executor), "locked")
            self.assertEqual(calls, ["code 1", "code 2"])
            exp.lock()
            self.assertEqual(exp.grade_step(tid, executor), "graded")
            self.assertEqual(exp.grade_step(tid, executor), "graded")
            self.assertEqual(calls, ["code 1", "code 2", "code 2"])
        self.assertEqual([row["grade"]["score"] for row in exp.results()["participants"]], [100, 100])
        exp.archive()
        with self.assertRaises(TrialError) as error:
            exp.grade_step(tid, executor)
        self.assertEqual(error.exception.status, 404)

    def test_concurrent_duplicate_step_cannot_overwrite_committed_result(self):
        exp = Experiment(self.root, self.log)
        tid = exp.new(2, "none")
        for pid in ("ai-1", "ai-2"):
            exp.submit(pid, pid, "method", "code")
        exp.lock()
        started, release = Event(), Event()

        def late_failure(code, path):
            started.set()
            if not release.wait(timeout=10):
                raise RuntimeError("Timed out waiting for competing request")
            return {"status": "unavailable", "error": "stale failure"}

        with ThreadPoolExecutor(max_workers=1) as pool:
            first_request = pool.submit(exp.grade_step, tid, late_failure)
            try:
                self.assertTrue(started.wait(timeout=10))
                self.assertEqual(exp.grade_step(tid, answer), "grading")
            finally:
                release.set()
            self.assertEqual(first_request.result(timeout=10), "grading")
        exp.run(tid, answer)
        self.assertEqual([item["grade"]["score"] for item in exp.results()["participants"]], [100, 100])
