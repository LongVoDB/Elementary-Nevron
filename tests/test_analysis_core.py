"""Hand-counted regressions for the reference parser and the published rubric."""

import copy
import tempfile
import unittest
from pathlib import Path

from analysis_core import analyze, grade


def log_line(hour, message):
    return f"Dec 10 {hour:02}:15:00 server sshd[12]: {message}"


class AnalysisTests(unittest.TestCase):
    def analyze_lines(self, lines):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "SSH.log"
            path.write_bytes("\r\n".join(lines).encode("ascii"))
            return analyze(path)

    def test_physical_line_numbers_ties_duplicated_records_and_observed_zero(self):
        first = log_line(0, "Failed password for invalid user sam from 192.0.2.4 port 24 ssh2")
        last = log_line(2, "Failed password for jo from 2001:db8::1 port 88 ssh2")
        parsed = self.analyze_lines([
            first, "", first, log_line(1, "Accepted password for sam"),
            log_line(1, "message includes Failed password for joe from 192.0.2.4 port 80"),
            last, last,
        ])
        self.assertEqual(parsed, {
            "total_failed_passwords": 4,
            "failed_by_hour": {"12-10 00:00": 2, "12-10 01:00": 0, "12-10 02:00": 2},
            "failed_by_ip": {"192.0.2.4": 2, "2001:db8::1": 2},
            "leaders": [
                {"ip": "192.0.2.4", "count": 2, "line_ids": [1, 3]},
                {"ip": "2001:db8::1", "count": 2, "line_ids": [6, 7]},
            ],
        })
        reordered = copy.deepcopy(parsed)
        reordered["leaders"].reverse()
        for row in reordered["leaders"]:
            row["line_ids"].reverse()
        self.assertEqual(grade(parsed, reordered)["score"], 100)

    def test_missing_section_is_different_from_explicit_empty(self):
        key = self.analyze_lines([])
        self.assertEqual(grade(key, key)["score"], 100)
        self.assertEqual(grade(key, None)["score"], 0)
        self.assertEqual(grade(key, {"total_failed_passwords": 0})["score"], 25)
        self.assertEqual(grade(key, dict(key, leaders=[{}]))["parts"]["evidence"]["points"], 0)

    def test_omitted_zero_and_extra_hour_use_union(self):
        key = self.analyze_lines([
            log_line(0, "Opened session"), log_line(1, "Accepted password"),
            log_line(2, "Closed session"), log_line(3, "Closed session"),
        ])
        result = copy.deepcopy(key)
        del result["failed_by_hour"]["12-10 03:00"]
        self.assertEqual(grade(key, result)["score"], 93.75)
        result["failed_by_hour"]["12-10 04:00"] = 0
        self.assertEqual(grade(key, result)["parts"]["hours"]["points"], 15)

    def test_published_worked_example(self):
        key = {
            "total_failed_passwords": 32,
            "failed_by_hour": dict(zip("abcd", (6, 12, 9, 5))),
            "failed_by_ip": {"a": 16, "b": 10, "c": 6},
            "leaders": [{"ip": "a", "count": 16, "line_ids": list(range(1, 17))}],
        }
        submitted = {
            "total_failed_passwords": 28,
            "failed_by_hour": dict(zip("abcd", (6, 9, 8, 5))),
            "failed_by_ip": {"a": 12, "b": 10, "c": 6},
            "leaders": [{"ip": "a", "count": 12, "line_ids": list(range(1, 13))}],
        }
        result = grade(key, submitted)
        self.assertAlmostEqual(result["score"], 575/12)
        self.assertEqual(result["parts"]["evidence"]["points"], 18.75)
        self.assertEqual(result["warnings"], [])

    def test_invalid_or_mislabeled_evidence_and_numeric_types(self):
        key = self.analyze_lines([
            log_line(1, "Failed password for jo from 192.0.2.4 port 24"),
            log_line(1, "Failed password for jo from 192.0.2.4 port 24"),
        ])
        row = key["leaders"][0]
        for bad in (dict(row, line_ids=[1, 1]), dict(row, count=True), dict(row, count=1), dict(row, ip="other")):
            with self.subTest(bad=bad):
                result = grade(key, dict(key, leaders=[bad]))
                self.assertEqual(result["score"], 75)
        self.assertEqual(grade(key, dict(key, total_failed_passwords=2.0))["parts"]["total"]["points"], 0)
        self.assertEqual(grade(key, dict(key, leaders=[dict(row, line_ids=[1, 3])]))["parts"]["evidence"]["matched"], 1)
        self.assertEqual(grade(key, dict(key, leaders=[dict(row, line_ids=[1, 3])]))["parts"]["evidence"]["denominator"], 3)

    def test_invalid_row_preserves_credit_for_other_leaders(self):
        key = self.analyze_lines([log_line(1, f"Failed password for test from {ip} port 22")
                                  for ip in ("A", "B", "A", "B")])
        a, b = key["leaders"]
        for leaders, expected_score, matches, denominator in [
                ([a, b, {}], 100, 4, 4), ([a, None], 87.5, 2, 4),
                ([a, dict(b, line_ids=[2, 5])], 90, 3, 5)]:
            with self.subTest(leaders=leaders):
                result = grade(key, dict(key, leaders=leaders))
                evidence = result["parts"]["evidence"]
                self.assertEqual((result["score"], evidence["matched"], evidence["denominator"]),
                                 (expected_score, matches, denominator))
                if {} in leaders or None in leaders:
                    self.assertTrue(result["warnings"])


if __name__ == "__main__":
    unittest.main()
