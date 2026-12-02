"""Trial operations shared by the desktop and hosted workspaces."""

import json
import re
from pathlib import Path

from comparison import prepare_dashboard
from experiment import TrialError


DEMO = Path(__file__).resolve().parent / "test_run" / "results.json"
HISTORY_ROUTE = re.compile(r"/api/history/([1-9][0-9]{0,17})/(results|audit|times\.csv)")


def recorded_trial():
    if not DEMO.is_file():
        raise TrialError("No recorded test run is included in this copy.", 404)
    return json.loads(DEMO.read_text(encoding="utf-8"))


def read_trial(exp, path):
    if path == "/api/state":
        return exp.state()
    if path == "/api/results":
        return prepare_dashboard(exp.results())
    if path == "/trial_times.csv":
        return exp.csv()
    if path == "/api/demo":
        if exp.state()["phase"] not in ("empty", "graded"):
            raise TrialError("Test-run results are hidden while a trial is in progress.", 403)
        return prepare_dashboard(recorded_trial())
    if path == "/api/history":
        return exp.history()
    match = HISTORY_ROUTE.fullmatch(path)
    if match:
        tid, action = int(match[1]), match[2]
        if action == "results":
            return prepare_dashboard(exp.results(trial_id=tid))
        if action == "times.csv":
            return exp.csv(trial_id=tid)
    raise TrialError("Page not found.", 404)


def write_trial(exp, path, data, *, start_grading=None):
    if path == "/api/new":
        exp.new(data.get("ai_count"), data.get("human"))
    elif path == "/api/submit":
        exp.submit(data.get("id"), data.get("label"), data.get("methodology"),
                   data.get("code"), data.get("work_seconds"))
    elif path == "/api/clear":
        exp.clear()
    elif path == "/api/reset":
        exp.archive()
    elif path in ("/api/grade", "/api/replay"):
        if path == "/api/replay":
            entries = recorded_trial()["participants"]
            tid = exp.new(len(entries), "none", recorded=entries)
        else:
            tid = exp.lock()
        if start_grading is not None:
            start_grading(tid)
    elif path == "/api/audit":
        return prepare_dashboard(exp.results(audit=True))
    else:
        match = HISTORY_ROUTE.fullmatch(path)
        if match and match[2] == "audit":
            return prepare_dashboard(exp.results(audit=True, trial_id=int(match[1])))
        raise TrialError("Action not found.", 404)
    return exp.state()
