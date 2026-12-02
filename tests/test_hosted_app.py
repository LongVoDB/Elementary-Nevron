"""Exercise the hosted HTTP contract, with a test identity issuer and an in-memory cloud bucket."""

import csv
import io
import os
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

from backend.aws_profiles import S3ProfileStore
from backend.profiles import Identity, ProfileError
from tests.test_aws_profiles import MemoryS3


ORIGIN = "https://trials.example.test"
ACCOUNTS = {
    "alice": Identity("subject-1", "alice@example.test"),
    "bob": Identity("subject-2", "bob@example.test"),
    "visitor": Identity("subject-3", "visitor@example.test"),
}
LOG = b"Jan 01 08:00:00 host sshd[42]: Failed password for user from 192.0.2.1 port 22 ssh2\n"
SOLUTION = """import json, sys
with open(sys.argv[1], 'rb') as source:
    count = sum(b'Failed password for ' in line for line in source)
print(json.dumps({'total_failed_passwords': count, 'failed_by_hour': {'01-01 08:00': count},
                  'failed_by_ip': {'192.0.2.1': count}, 'leaders': [
                  {'ip': '192.0.2.1', 'count': count, 'line_ids': [1]}]}))
"""


class VerifiedTestAccounts:
    def install(self, app):
        pass

    def verify(self, headers):
        account = ACCOUNTS.get(headers.get("X-Test-Identity"))
        if account is None:
            raise ProfileError("Authentication required", 401)
        return account


@unittest.skipUnless(find_spec("flask"), "Install the hosting dependencies to test the web service")
class HostedAppTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.dataset = Path(directory.name) / "SSH.log"
        self.dataset.write_bytes(LOG)
        self.bucket = MemoryS3()
        self.client = self.new_client()

    def new_client(self):
        from backend.web import create_workspace

        app = create_workspace(profiles=S3ProfileStore(self.bucket, "test-bucket"),
                               identity=VerifiedTestAccounts(), public_url=ORIGIN,
                               login_endpoints=(), dataset=self.dataset)
        app.testing = True
        return app.test_client()

    def request(self, account, route, data=None, *, expected=200):
        headers = {"X-Test-Identity": account} if account else {}
        if data is None:
            response = self.client.get(route, headers=headers, base_url=ORIGIN)
        else:
            headers["Origin"] = ORIGIN
            response = self.client.post(route, json=data, headers=headers, base_url=ORIGIN)
        self.addCleanup(response.close)
        self.assertEqual(response.status_code, expected, (route, response.json if response.is_json else None))
        self.assertIn("no-store", response.headers["Cache-Control"])
        return response

    def submit(self, account, pid):
        return self.request(account, "/api/submit", {
            "id": pid, "label": account, "methodology": f"private-method-{account}",
            "code": f"# private-code-{account}\n" + SOLUTION, "work_seconds": 42,
        }).json

    def test_any_verified_account_can_start_and_anonymous_visitors_only_see_login(self):
        landing = self.request(None, "/").text
        self.assertIn('href="/auth/login"', landing)
        self.assertIn('href="/auth/signup"', landing)
        self.assertIn('href="/auth/forgot"', landing)
        self.assertNotIn("/app.js", landing)
        self.assertIn('id="history-nav"', self.request("alice", "/").text)
        self.assertIn('id="history-nav"', self.request("visitor", "/").text)
        for path in ("/dataset", "/human-instructions.txt", "/api/state", "/api/history", "/app.js"):
            with self.subTest(path=path):
                self.request(None, path, expected=401)
        self.assertEqual(self.request("visitor", "/api/state").json["phase"], "empty")
        self.assertEqual(self.request("alice", "/dataset").data, LOG)
        for path, name in (("/instructions.txt", "Master AI Instructions.txt"),
                           ("/human-instructions.txt", "Human Participant Instructions.txt")):
            self.assertIn(name, self.request("alice", path).headers["Content-Disposition"])
        response = self.client.post("/api/new", base_url=ORIGIN, json={"human":"human", "ai_count":0},
                                    headers={"X-Test-Identity": "alice", "Origin":"https://other.example.test"})
        self.assertEqual(response.status_code, 403)
        self.assertEqual(self.request("alice", "/api/state").json["phase"], "empty")
        self.request("alice", "/api/exit", {}, expected=404)
        self.assertFalse(self.bucket.objects)

    def test_grading_resumes_and_history_is_private_to_each_account(self):
        alice = self.request("alice", "/api/new", {"human": "none", "ai_count": 2}).json
        bob = self.request("bob", "/api/new", {"human": "human", "ai_count": 0}).json
        self.assertEqual(alice["id"], bob["id"])  # Per-account trial numbers can overlap.
        tid = alice["id"]
        for pid in ("ai-1", "ai-2"):
            alice = self.submit("alice", pid)
        self.submit("bob", "human")
        self.assertEqual(alice["profile"], {"email": "alice@example.test"})
        self.assertNotIn("private-method", str(alice))
        self.assertNotIn("reference", alice)
        self.request("alice", "/api/grade", {})
        with patch.dict(os.environ, {"NEVRON_RUNNER": "wasi"}):
            state = self.request("alice", "/api/grade-step", {"trial_id": tid}).json
        self.assertEqual(state["phase"], "grading")
        self.request("alice", "/api/audit", {}, expected=409)
        with patch.dict(os.environ, {"NEVRON_RUNNER": "temporarily-unavailable"}):
            state = self.request("alice", "/api/grade-step", {"trial_id": tid}).json
        self.assertEqual(state["phase"], "locked")

        # A fresh server/client restores snapshots and resumes the remaining submission.
        self.client = self.new_client()
        self.assertEqual(self.request("alice", "/api/state").json["phase"], "locked")
        self.request("alice", "/api/grade", {})
        with patch.dict(os.environ, {"NEVRON_RUNNER": "wasi"}):
            self.assertEqual(self.request("alice", "/api/grade-step", {"trial_id": tid}).json["phase"], "graded")
        self.request("alice", "/api/reset", {})
        self.assertEqual(self.request("alice", "/api/state").json["phase"], "empty")
        history_path = f"/api/history/{tid}"
        self.assertEqual([r["id"] for r in self.request("alice", "/api/history").json["trials"]], [tid])
        report = self.request("alice", history_path + "/results").json
        self.assertNotIn("reference", report)
        self.assertEqual([row["grade"]["score"] for row in report["participants"]], [100, 100])
        self.assertEqual(report["participants"][0]["methodology"], "private-method-alice")
        self.assertEqual(self.request("alice", history_path + "/audit", {}).json["reference"]["total_failed_passwords"], 1)
        rows = list(csv.DictReader(io.StringIO(self.request("alice", history_path + "/times.csv").text)))
        self.assertEqual([r["participant_id"] for r in rows], ["ai-1", "ai-2"])
        self.assertEqual(self.request("bob", "/api/state").json["phase"], "open")
        self.request("bob", history_path + "/results", expected=403)
        self.request("bob", history_path + "/audit", {}, expected=403)
        self.request("bob", history_path + "/times.csv", expected=403)
        self.request("bob", "/api/grade", {})
        with patch.dict(os.environ, {"NEVRON_RUNNER": "wasi"}):
            self.assertEqual(self.request("bob", "/api/grade-step", {"trial_id": tid}).json["phase"], "graded")
        bob_results = self.request("bob", history_path + "/results").json
        self.assertEqual([r["methodology"] for r in bob_results["participants"]], ["private-method-bob"])
        self.assertNotIn("private-code-alice", str(bob_results))
        self.assertEqual(len(self.bucket.objects), 2)
