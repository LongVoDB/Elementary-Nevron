"""Exercise the public trial API in a new private state directory."""

import csv
import io
import json
import os
import queue
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, closing
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from experiment import Experiment, TrialError


ROOT = Path(__file__).resolve().parents[1]
SHARED_CODE = (
    'import json\n'
    'print(json.dumps({"total_failed_passwords": 0, "failed_by_hour": {}, '
    '"failed_by_ip": {}, "leaders": []}))'
)


class ScratchApp:
    def __init__(self, folder, runner="wasi"):
        self.process = subprocess.Popen(
            [sys.executable, "-B", str(ROOT / "app.py"), "--state-dir", str(folder), "--no-browser"],
            cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            text=True, encoding="utf-8", errors="replace", env=dict(os.environ, NEVRON_RUNNER=runner),
        )
        messages = queue.Queue()
        threading.Thread(target=lambda: messages.put(self.process.stdout.readline()), daemon=True).start()
        try:
            line = messages.get(timeout=60)
            if "http://127.0.0.1:" not in line:
                raise RuntimeError("The local app did not announce its address.")
            self.url = line[line.index("http://"):].strip().rstrip("/")
            self.opener = build_opener(ProxyHandler({}))
        except BaseException:
            self.stop()
            raise

    def call(self, route, data=None):
        payload = None if data is None else json.dumps(data).encode("utf-8")
        req = Request(self.url + route, data=payload, headers={"Content-Type": "application/json"})
        try:
            response = self.opener.open(req, timeout=30)
        except HTTPError as error:
            response = error
        with response:
            body = response.read()
            if response.headers.get_content_type() == "application/json":
                body = json.loads(body)
            return response.status, body

    def until(self, phases):
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            status, state = self.call("/api/state")
            if status != 200 or state["phase"] in phases:
                return state
            time.sleep(0.1)
        raise AssertionError("The trial did not reach the expected phase.")

    def stop(self):
        if self.process.poll() is None:
            self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait(timeout=10)
        self.process.stdout.close()
        self.process.stderr.close()


class TimeProtocolTests(unittest.TestCase):
    def test_only_the_entered_seconds_are_saved(self):
        with tempfile.TemporaryDirectory() as folder:
            trial = Experiment(folder, Path(folder) / "unused.log")
            trial.new(1, "human")
            for pid in ("human", "ai-1"):
                method = "Counted log entries.\nSOLVING_TIME_SECONDS=999"
                for supplied, expected in ((0, 0), (64.5, 64.5), ("", None), (None, None)):
                    with self.subTest(participant=pid, time=supplied):
                        trial.submit(pid, pid, method, SHARED_CODE, supplied)
                        saved = next(p for p in trial.state()["participants"] if p["id"] == pid)
                        self.assertEqual(saved["work_seconds"], expected)
                for invalid in (-1, True, "unknown", "inf", "NaN"):
                    with self.subTest(participant=pid, invalid=invalid), self.assertRaises(TrialError):
                        trial.submit(pid, pid, method, SHARED_CODE, invalid)


class FullApplicationTests(unittest.TestCase):
    def test_older_trial_displays_current_grade_from_saved_output(self):
        with tempfile.TemporaryDirectory() as folder:
            dataset = Path(folder) / "sample.log"
            dataset.write_bytes(b"Dec 10 01:00:00 server sshd[1]: Failed password for jo from A port 22")
            trial = Experiment(folder, dataset)
            trial.new(1, "none")
            trial.submit("ai-1", "AI #1", "Counted physical lines", SHARED_CODE)
            output = {"total_failed_passwords": 1, "failed_by_hour": {"12-10 01:00": 1},
                      "failed_by_ip": {"A": 1}, "leaders": [{"ip":"A","count":1,"line_ids":[1]}, {}]}
            trial.run(trial.lock(), executor=lambda code, path: {"output": output, "status":"ok", "error":""})
            with trial.connect(write=True) as db:
                record = json.loads(db.execute("SELECT result FROM entries").fetchone()[0])
                del record["rubric_version"]
                record["grade"]["score"] = 75
                db.execute("UPDATE entries SET result=?", (json.dumps(record),))
            for audit in (False, True):
                report = trial.results(audit=audit)
                self.assertEqual("reference" in report, audit)
                row = report["participants"][0]
                self.assertEqual(row["grade"]["score"], 100)
                self.assertTrue(row["grade"]["warnings"])
                self.assertEqual(row["output"], output)
                self.assertEqual(row["code"], SHARED_CODE)

    def test_preserve_existing_trial_without_its_owner_credential(self):
        with tempfile.TemporaryDirectory(prefix="nevron-old-trial-") as folder:
            database = Path(folder) / "trials.sqlite3"
            with closing(sqlite3.connect(database)) as conn:
                conn.executescript("""
                    CREATE TABLE trials (
                        id INTEGER PRIMARY KEY, active INTEGER UNIQUE, phase TEXT,
                        salt BLOB, verifier BLOB, reference TEXT, message TEXT DEFAULT ''
                    );
                    CREATE TABLE entries (
                        trial INTEGER, id TEXT, position INTEGER, label TEXT, kind TEXT,
                        method TEXT, code TEXT, work_seconds REAL, result TEXT, PRIMARY KEY(trial,id)
                    );
                    INSERT INTO trials(id,active,phase,salt,verifier)
                        VALUES(17,1,'open',randomblob(24),randomblob(32));
                    INSERT INTO entries(trial,id,position,label,kind,method,code,work_seconds)
                        VALUES(17,'human',0,'Original student','human','Counted each record','print(0)',10.5);
                """)
            dataset = Path(folder) / "empty.log"
            dataset.touch()
            exp = Experiment(folder, dataset)
            state = exp.state()
            self.assertEqual((state["id"], state["phase"]), (17, "open"))
            self.assertTrue(state["participants"][0]["submitted"])
            with self.assertRaises(TrialError):
                exp.results(audit=True)
            expected = {"total_failed_passwords": 0, "failed_by_hour": {}, "failed_by_ip": {}, "leaders": []}
            exp.run(exp.lock(), executor=lambda code, path: {"status":"ok", "output":expected, "error":""})
            audit = exp.results(audit=True)
            self.assertEqual(audit["reference"], expected)
            participant = audit["participants"][0]
            self.assertEqual((participant["methodology"], participant["code"], participant["work_seconds"]),
                             ("Counted each record", "print(0)", 10.5))
            self.assertEqual(participant["grade"]["score"], 100)
            exp.archive()
            exp.new(1, "none")
            with closing(sqlite3.connect(database)) as conn:
                self.assertEqual(conn.execute("SELECT id,phase,active FROM trials ORDER BY id").fetchall(),
                                 [(17, "graded", None), (18, "open", 1)])
                self.assertEqual(conn.execute("SELECT salt,verifier FROM trials WHERE id=17").fetchone(), (None, None))

    def test_submission_lock_retry_audit_and_archive(self):
        with ExitStack() as stack:
            folder = stack.enter_context(tempfile.TemporaryDirectory(prefix="nevron-http-test-"))
            app = ScratchApp(folder, runner="intentionally-unavailable")
            stack.callback(app.stop)

            def req(route, values=None, expected=200):
                status, body = app.call(route, values)
                self.assertEqual(status, expected, (route, body if status != expected else ""))
                return body

            def submit(pid, method, work, code=SHARED_CODE, expected=200):
                return req("/api/submit", {"id": pid, "label": pid.upper(), "methodology": method,
                                           "code": code, "work_seconds": work}, expected)

            def times(state):
                return {p["id"]: p["work_seconds"] for p in state["participants"]}

            trial = {"ai_count": 3, "human": "human"}
            self.assertEqual(req("/api/state")["phase"], "empty")
            with closing(sqlite3.connect(Path(folder) / "trials.sqlite3")) as conn:
                fields = {row[1] for row in conn.execute("PRAGMA table_info(trials)")}
            self.assertTrue({"salt", "verifier"}.isdisjoint(fields))
            self.assertIn(b"Elementary Nevron", req("/"))
            instructions = req("/instructions.txt")
            self.assertIn(b"chat", instructions.lower())
            self.assertNotIn(b"SOLVING_TIME_SECONDS=", instructions)
            self.assertEqual(req("/human-instructions.txt"), (ROOT / "Human Participant Instructions.txt").read_bytes())
            req("/api/new", dict(trial, ai_count=-1), 400)
            req("/api/new", dict(trial, ai_count=0, human="none"), 400)
            req("/api/new", dict(trial, human="simulated"), 400)
            self.assertEqual(req("/api/state")["phase"], "empty")
            demo = req("/api/demo")
            self.assertTrue(demo["participants"])
            self.assertTrue(all(person["kind"] == "ai" for person in demo["participants"]))
            self.assertEqual(times(demo), {"ai-1": None, "ai-2": None, "ai-3": 113.2})
            self.assertEqual(len(req("/api/new", trial)["participants"]), 4)
            req("/api/new", trial, 409)
            req("/api/grade", {}, 409)
            req("/api/results", expected=409)
            req("/api/audit", {}, 409)
            req("/trial_times.csv", expected=409)
            req("/api/demo", expected=403)
            submit("human", "private sentences", 12)
            cleared = req("/api/clear", {})
            self.assertTrue(all(not p["submitted"] and p["work_seconds"] is None
                                for p in cleared["participants"]))

            submit("human", "Manual timing, ignore SOLVING_TIME_SECONDS=999", -1, expected=400)
            method = "PRIVATE ORIGINAL METHOD\nSOLVING_TIME_SECONDS=999"
            self.assertEqual(times(submit("human", method, 180.5))["human"], 180.5)
            submit("ai-1", "Counted matching records.", 0)
            submit("ai-2", "SOLVING_TIME_SECONDS=22", 22)
            submit("ai-2", "SOLVING_TIME_SECONDS=22", None, code="raise RuntimeError('test crash')")
            saved = submit("ai-3", "Counted records separately by hour and address.", 8.5)
            self.assertEqual(times(saved), {"human": 180.5, "ai-1": 0, "ai-2": None, "ai-3": 8.5})
            public = json.dumps(req("/api/state"))
            for private in ("PRIVATE ORIGINAL METHOD", SHARED_CODE, "test crash"):
                self.assertNotIn(private, public)
            req("/experiment.py", expected=404)
            req("/trials.sqlite3", expected=404)

            req("/api/grade", {})
            self.assertEqual(app.until({"locked", "graded"})["phase"], "locked")
            submit("human", "Replacement text", 90, expected=409)
            req("/api/clear", {}, 409)
            req("/api/results", expected=409)
            req("/api/audit", {}, 409)
            req("/api/exit", {})
            app.process.wait(timeout=15)
            app.stop()

            app = ScratchApp(folder)
            stack.callback(app.stop)
            self.assertEqual(req("/api/state")["phase"], "locked")
            with ThreadPoolExecutor(max_workers=2) as pool:
                attempts = list(pool.map(lambda _: app.call("/api/grade", {})[0], range(2)))
            self.assertEqual(sorted(attempts), [200, 409])
            req("/api/results", expected=409)
            state = app.until({"graded", "locked"})
            self.assertEqual(state["phase"], "graded", state.get("message"))
            results = req("/api/results")
            self.assertNotIn("reference", results)
            people = {p["id"]: p for p in results["participants"]}
            self.assertEqual(people["human"]["methodology"], method)
            self.assertEqual(people["human"]["code"], SHARED_CODE)
            self.assertEqual(people["ai-2"]["grade"]["score"], 0)
            self.assertEqual(people["ai-2"]["status"], "error")
            self.assertNotIn("runtime", results["dashboard"]["metrics"])
            self.assertFalse(any("runtime" in k for p in people.values() for k in p))
            audit = req("/api/audit", {})
            self.assertEqual(set(audit["reference"]),
                             {"total_failed_passwords", "failed_by_hour", "failed_by_ip", "leaders"})
            self.assertTrue(audit["reference"]["leaders"])
            rows = {r["participant_id"]: r for r in csv.DictReader(io.StringIO(req("/trial_times.csv").decode()))}
            self.assertEqual(float(rows["human"]["solving_time_seconds"]), 180.5)
            self.assertEqual(rows["human"]["time_source"], "manual")
            self.assertEqual(float(rows["ai-1"]["solving_time_seconds"]), 0)
            self.assertEqual(rows["ai-1"]["time_source"], "AI self-report")
            self.assertEqual(rows["ai-2"]["solving_time_seconds"], "")
            self.assertEqual(rows["ai-2"]["time_source"], "unreported")
            self.assertEqual(float(rows["ai-3"]["solving_time_seconds"]), 8.5)
            self.assertFalse(any("runtime" in k for k in rows["human"]))

            self.assertEqual(req("/api/reset", {})["phase"], "empty")
            req("/api/results", expected=409)
            human_only = req("/api/new", dict(trial, human="human", ai_count=0))
            self.assertEqual([p["kind"] for p in human_only["participants"]], ["human"])
            self.assertEqual(times(submit("human", "SOLVING_TIME_SECONDS=17", 45)), {"human": 45})
            req("/api/reset", {})
            ai_only = req("/api/new", dict(trial, human="none", ai_count=2))
            self.assertEqual([p["id"] for p in ai_only["participants"]], ["ai-1", "ai-2"])
            self.assertTrue(all(p["kind"] == "ai" for p in ai_only["participants"]))
            submit("human", "Unexpected human submission", 45, expected=400)
            req("/api/replay", {}, 409)
            req("/api/reset", {})
            req("/api/replay", {})
            replay = app.until({"graded", "locked"})
            self.assertEqual(replay["phase"], "graded", replay.get("message"))
            self.assertEqual(req("/api/results")["participants"], demo["participants"])
            self.assertEqual(req("/api/audit", {})["reference"], audit["reference"])
            req("/api/exit", {})
            app.process.wait(timeout=15)


if __name__ == "__main__":
    unittest.main()
