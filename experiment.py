"""Persistent, single-operator benchmark. Each experiment has one blind collection phase."""

import csv
import io
import json
import math
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from analysis_core import RUBRIC_VERSION, analyze, grade
from runner import execute


class TrialError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def seconds(value):
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        raise TrialError("Enter a non-negative number of seconds or leave it blank.")
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        raise TrialError("Enter a non-negative number of seconds or leave it blank.") from None
    if not math.isfinite(value) or value < 0:
        raise TrialError("Time must be a finite, non-negative number of seconds.")
    return value


class Experiment:
    def __init__(self, folder, dataset):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.db = self.folder / "trials.sqlite3"
        self.dataset = Path(dataset)
        with self.connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS trials (
                    id INTEGER PRIMARY KEY, active INTEGER UNIQUE, phase TEXT,
                    reference TEXT, message TEXT DEFAULT ''
                );
                CREATE TABLE IF NOT EXISTS entries (
                    trial INTEGER, id TEXT, position INTEGER, label TEXT, kind TEXT,
                    method TEXT, code TEXT, work_seconds REAL,
                    result TEXT, PRIMARY KEY(trial,id)
                );
            """)
            # Earlier releases kept an audit verifier on each trial.
            columns = {row["name"] for row in db.execute("PRAGMA table_info(trials)")}
            if {"salt", "verifier"} <= columns:
                db.execute("UPDATE trials SET salt=NULL, verifier=NULL WHERE salt IS NOT NULL OR verifier IS NOT NULL")

    @contextmanager
    def connect(self, *, write=False):
        db = sqlite3.connect(self.db, timeout=12)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
            yield db
            db.commit()
        finally:
            db.close()

    def recover(self):
        with self.connect(write=True) as db:
            db.execute("UPDATE trials SET phase='locked', message=? WHERE active=1 AND phase='grading'",
                       ("Grading was interrupted. The submissions are locked. Retry to continue.",))

    def _trial(self, db, phases=None):
        row = db.execute("SELECT * FROM trials WHERE active=1").fetchone()
        if row is None:
            raise TrialError("Create a trial first.", 409)
        if phases and row["phase"] not in phases:
            raise TrialError("This action is unavailable in the current phase.", 409)
        return row

    def new(self, ai_count, human, *, recorded=None):
        if type(ai_count) is not int or not 0 <= ai_count <= 10000:
            raise TrialError("Choose a whole number of AI runs from 0 to 10,000.")
        if human not in ("none", "human"):
            raise TrialError("Choose Human-operated or No human participant.")
        if not ai_count and human == "none":
            raise TrialError("Choose at least one participant.")
        with self.connect(write=True) as db:
            if db.execute("SELECT 1 FROM trials WHERE active=1").fetchone():
                raise TrialError("Archive the current trial before opening another.", 409)
            tid = db.execute("INSERT INTO trials(active,phase) VALUES(1,'open')").lastrowid
            people = []
            if human == "human":
                people.append((tid, "human", 0, "Human", "human"))
            people.extend((tid, f"ai-{i}", i, f"AI #{i}", "ai") for i in range(1, ai_count + 1))
            db.executemany("INSERT INTO entries(trial,id,position,label,kind) VALUES(?,?,?,?,?)", people)
            if recorded is not None:
                if len(recorded) != ai_count or human != "none":
                    raise TrialError("The recorded trial does not match its roster.")
                for index,entry in enumerate(recorded,1):
                    self._save(db,tid,f"ai-{index}",entry["label"],entry["methodology"],entry["code"],
                               entry.get("work_seconds"))
                db.execute("UPDATE trials SET phase='grading',message='Preparing the reference analysis.' WHERE id=?", (tid,))
            return tid

    def state(self):
        with self.connect() as db:
            trial = db.execute("SELECT id,phase,message FROM trials WHERE active=1").fetchone()
            if not trial:
                return {"phase": "empty", "participants": [], "message": ""}
            records = db.execute("""SELECT id,label,kind,(code IS NOT NULL) AS submitted,work_seconds
                                    FROM entries WHERE trial=? ORDER BY position""", (trial["id"],))
            return {**dict(trial), "participants": [{**dict(r), "submitted": bool(r["submitted"])} for r in records]}

    def submit(self, pid, label, methodology, code, work_seconds=None):
        with self.connect(write=True) as db:
            tid = self._trial(db, {"open"})["id"]
            self._save(db,tid,pid,label,methodology,code,work_seconds)

    @staticmethod
    def _save(db, tid, pid, label, methodology, code, work_seconds=None):
        if any(not isinstance(t, str) or not t.strip() or len(t) > 2000000 for t in (methodology, code)):
            raise TrialError("Both files must contain text and be at most two million characters each.")
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > 100:
            raise TrialError("Provide a participant label of 1 to 100 characters.")
        duration = seconds(work_seconds)
        saved = db.execute("UPDATE entries SET label=?,method=?,code=?,work_seconds=? WHERE trial=? AND id=?",
                           (label.strip(), methodology, code, duration, tid, pid))
        if saved.rowcount == 0:
            raise TrialError("Unknown participant.")

    def clear(self):
        with self.connect(write=True) as db:
            trial = self._trial(db, {"open"})
            db.execute("""UPDATE entries SET method=NULL,code=NULL,work_seconds=NULL,
                       label=CASE kind WHEN 'human' THEN 'Human' WHEN 'simulated' THEN
                       'Simulated human workflow (AI-operated)' ELSE 'AI #' || position END WHERE trial=?""",
                       (trial["id"],))

    def archive(self):
        with self.connect(write=True) as db:
            trial = self._trial(db, {"open","locked","graded"})
            db.execute("UPDATE trials SET active=NULL WHERE id=?", (trial["id"],))

    def lock(self):
        with self.connect(write=True) as db:
            tid = self._trial(db, {"open","locked"})["id"]
            if db.execute("SELECT 1 FROM entries WHERE trial=? AND code IS NULL", (tid,)).fetchone():
                raise TrialError("Save both files for every slot before locking the trial.", 409)
            db.execute("UPDATE trials SET phase='grading', message='Preparing the reference analysis.' WHERE id=?", (tid,))
            return tid

    def run(self, tid, executor=execute):
        try:
            reference = analyze(self.dataset)
            with self.connect() as db:
                entries = db.execute("SELECT id,code,result FROM entries WHERE trial=? ORDER BY position", (tid,)).fetchall()
            for index, person in enumerate(entries, 1):
                if person["result"] is not None:
                    continue
                with self.connect(write=True) as db:
                    db.execute("UPDATE trials SET message=? WHERE id=?", (f"Grading submission {index} of {len(entries)}.", tid))
                result = executor(person["code"], self.dataset)
                if result["status"] == "unavailable":
                    raise TrialError(result["error"])
                result["grade"] = grade(reference, result["output"])
                result["rubric_version"] = RUBRIC_VERSION
                with self.connect(write=True) as db:
                    db.execute("UPDATE entries SET result=? WHERE trial=? AND id=?",
                               (json.dumps(result, allow_nan=False), tid, person["id"]))
            with self.connect(write=True) as db:
                db.execute("UPDATE trials SET phase='graded',reference=?,message='' WHERE id=?",
                           (json.dumps(reference), tid))
        except Exception as error:
            with self.connect(write=True) as db:
                db.execute("UPDATE trials SET phase='locked',message=? WHERE id=?",
                           (f"Grading paused. {error}", tid))

    def results(self, audit=False):
        with self.connect() as db:
            trial = self._trial(db, {"graded"})
            people = []
            reference = json.loads(trial["reference"]) if audit else None
            for row in db.execute("SELECT * FROM entries WHERE trial=? ORDER BY position", (trial["id"],)):
                result = json.loads(row["result"])
                if result.pop("rubric_version", None) != RUBRIC_VERSION:
                    if reference is None:
                        reference = json.loads(trial["reference"])
                    result["grade"] = grade(reference, result["output"])
                people.append({k:row[k] for k in ("id","label","kind","work_seconds","code")})
                people[-1].update(methodology=row["method"], **result)
            bundle = {"participants": people}
            if audit:
                bundle["reference"] = reference
            return bundle

    def csv(self):
        with self.connect() as db:
            tid = self._trial(db, {"graded"})["id"]
            buf = io.StringIO(newline="")
            writer = csv.writer(buf)
            writer.writerow(("trial_id","participant_id","kind","solving_time_seconds","time_source"))
            for p in db.execute("SELECT id,kind,work_seconds FROM entries WHERE trial=? ORDER BY position", (tid,)):
                source = "manual" if p["kind"] == "human" else "AI self-report"
                writer.writerow((tid,p["id"],p["kind"],p["work_seconds"],source if p["work_seconds"] is not None else "unreported"))
            return buf.getvalue()
