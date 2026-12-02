import json
import unittest

from comparison import AVERAGE, REFERENCE, hour_axis, prepare_dashboard


def trial(identifier, kind, value, score, seconds=None):
    output = None if value is None else {
        "total_failed_passwords": value,
        "failed_by_hour": {"12-31 23:00": value, "01-01 00:00": 0},
        "failed_by_ip": {"192.0.2.1": value} if value else {},
        "leaders": [{"ip": "192.0.2.1", "count": value, "line_ids": list(range(1, value + 1))}] if value else [],
    }
    return {"id": identifier, "label": identifier, "kind": kind, "work_seconds": seconds,
            "output": output, "grade": {"score": score, "parts": {}}}


class ComparisonTests(unittest.TestCase):
    def test_agent_mean_and_missing_measurements(self):
        rows = [trial("Human", "human", 50, 100, 999), trial("AI 1", "ai", 10, 70, 0),
                trial("AI 2", "ai", 14, 90), trial("AI 3", "ai", None, 0)]
        board = prepare_dashboard({"participants": rows})["dashboard"]
        mean = next(entity for entity in board["entities"] if entity["id"] == AVERAGE)
        self.assertAlmostEqual(mean["stats"]["score"][0], 160/3)
        self.assertEqual(mean["stats"]["score"][1], 3)
        self.assertEqual(mean["hours"]["12-31 23:00"], [12, 2])
        self.assertEqual(mean["hours"]["01-01 00:00"], [0, 2])
        self.assertEqual(mean["stats"]["work"], [0, 1])
        self.assertEqual(mean["runs"], 3)
        self.assertNotIn(REFERENCE, [item["id"] for item in board["entities"]])

    def test_empty_and_single_usable_observations(self):
        board = prepare_dashboard({"participants": [trial("AI 1", "ai", 0, 100, 2.5)]})["dashboard"]
        ai, mean = board["entities"]
        self.assertEqual(ai["stats"]["top1"], [None, 0])
        self.assertEqual(mean["stats"]["top5"], [None, 0])
        self.assertEqual(mean["stats"]["sources"], [0, 1])
        self.assertEqual(mean["stats"]["evidence"], [0, 1])
        self.assertEqual(mean["stats"]["work"], [2.5, 1])
        self.assertEqual(prepare_dashboard({"participants":[]})["dashboard"]["entities"], [])

    def test_private_reference_and_real_plotly_figures(self):
        example = trial("AI 1", "ai", 3, 70, 2)
        public = prepare_dashboard({"participants": [example]})
        audit = prepare_dashboard({"participants": [example], "reference":example["output"]})
        self.assertNotIn(REFERENCE, json.dumps(public))
        self.assertIn(REFERENCE, json.dumps(audit))
        self.assertEqual(public["dashboard"]["overview"]["data"][0]["y"], [70, 70.0])
        self.assertIsNone(audit["dashboard"]["entities"][-1]["stats"]["score"][0])

    def test_rollover_and_missing_hours(self):
        result = hour_axis(["01-01 02:00", "bad", "12-31 23:00", "02-30 24:00", "01-01 00:00"])
        self.assertEqual(result, [["12-31 23:00", 0], ["01-01 00:00", 1], ["01-01 02:00", 3]])

    def test_historical_simulation_keeps_its_label_and_stays_out_of_ai_mean(self):
        simulation = {"id":"H", "label":"Simulated human workflow (AI-operated)",
                      "kind":"simulated", "grade":None, "work_seconds":None, "output":None}
        board = prepare_dashboard({"participants":[simulation, trial("A", "ai", None, 0)]})["dashboard"]
        sim, ai, mean = board["entities"]
        self.assertEqual(sim["label"], simulation["label"])
        self.assertEqual(sim["kind"], "simulated")
        self.assertEqual(mean["runs"], 1)
        self.assertEqual(sim["stats"]["score"], [None, 0])
        self.assertEqual(ai["stats"]["score"], [0, 1])
        self.assertEqual(mean["stats"]["work"], [None, 0])
        self.assertEqual(board["overview"]["data"][0]["y"], [None, 0, 0.0])

    def test_shares_average_per_submission(self):
        one, two = trial("a", "ai", 10, 70), trial("b","ai",20,80)
        two["output"]["failed_by_ip"] = {"A": 10, "B": 5, "C": 2, "D":1, "E":1, "F":1}
        rows = prepare_dashboard({"participants":[one,two]})["dashboard"]["entities"]
        self.assertEqual(rows[1]["stats"]["top5"], [95, 1])
        self.assertEqual(rows[-1]["stats"]["top1"], [75, 2])
        self.assertEqual(rows[-1]["stats"]["top5"], [97.5, 2])
        self.assertEqual(rows[-1]["ips"]["A"], [10,1])

    def test_findings_retain_all_ties_and_share_denominator(self):
        row = trial("A", "ai", 12, 80)
        hours = ["12-31 20:00", "12-31 21:00", "12-31 22:00", "12-31 23:00"]
        row["output"]["failed_by_hour"] = {**dict.fromkeys(hours, 3), "not an hour": 500}
        row["output"]["failed_by_ip"] = {"B": 5, "A": 5, "C": 1}
        board = prepare_dashboard({"participants": [row], "reference": row["output"]})["dashboard"]
        findings = board["entities"][0]["findings"]
        self.assertEqual(board["entities"][-1]["findings"], findings)
        peak, source, share = findings
        self.assertEqual(peak["value"], "3 failures")
        self.assertEqual(peak["ties"], hours)
        self.assertIn("and 1 more", peak["detail"])
        self.assertEqual(source["ties"], ["A", "B"])
        self.assertEqual(share["value"], "41.67%")
        self.assertIn("5 failures from one leading source divided by 12 reported failures", share["detail"])
        self.assertIn("Each tied source", share["detail"])
        self.assertIn("add up to 11 failures", share["detail"])

    def test_mean_summarizes_each_runs_peak_without_making_a_combined_winner(self):
        first, second = trial("A", "ai", 10, 60), trial("B", "ai", 30, 90)
        first["output"]["failed_by_hour"] = {"01-01 01:00": 2, "01-01 02:00": 8}
        second["output"]["failed_by_hour"] = {"01-01 01:00": 20, "01-01 02:00": 10}
        first["output"]["failed_by_ip"] = {"A": 8, "B": 2}
        second["output"]["failed_by_ip"] = {"A": 12, "B": 18}
        missing = trial("C", "ai", None, 0)
        human = trial("H", "human", 150, 90)
        mean = prepare_dashboard({"participants": [human, first, second, missing]})["dashboard"]["entities"][-1]
        self.assertEqual([f["value"] for f in mean["findings"]], ["14 failures", "13 failures", "70%"])
        for finding in mean["findings"]:
            self.assertEqual(finding["ties"], [])
            self.assertIn("2 of 3 AI runs contributed", finding["detail"])

    def test_findings_keep_absence_distinct_from_an_observed_zero(self):
        empty = trial("A", "ai", 0, 80)
        incomplete = trial("B", "ai", 30, 50)
        incomplete["output"]["failed_by_hour"] = {}
        incomplete["output"]["failed_by_ip"] = {"A": False, "B": 0}
        first, second, mean = prepare_dashboard({"participants": [empty, incomplete]})["dashboard"]["entities"]
        self.assertEqual([f["value"] for f in first["findings"]], ["0 failures", "No leading source", "Unavailable"])
        self.assertIn("had zero failures", first["findings"][0]["detail"])
        self.assertEqual([f["value"] for f in second["findings"]], ["Unavailable"] * 3)
        self.assertEqual(second["stats"]["top1"], [None, 0])
        self.assertEqual([f["value"] for f in mean["findings"]], ["0 failures", "Unavailable", "Unavailable"])
        self.assertIn("1 of 2 AI runs contributed", mean["findings"][0]["detail"])

    def test_near_total_source_share_keeps_visible_precision(self):
        row = trial("AI", "ai", 1, 100)
        row["output"].update(total_failed_passwords=100000, failed_by_ip={"A":99999, "B":1})
        people = prepare_dashboard({"participants":[row]})["dashboard"]["entities"]
        self.assertEqual([p["findings"][2]["value"] for p in people], ["99.999%", "99.999%"])


if __name__ == "__main__":
    unittest.main()
