import tempfile
import unittest
from pathlib import Path

import pandas as pd

from analysis import describe, dictionary, load, overview, relationship
from decisions import ahp_weights, arithmetic_scenario, custom_kpi, linear_optimization, monte_carlo, topsis, weighted_decision
from questions import answer


class BusinessIntelligenceTests(unittest.TestCase):
    def setUp(self):
        self.frame = pd.DataFrame({"measure": [10, 20, 0, -5, 15, 30, 12, 8, 25, 5],
                                   "cost": [2, 4, 0, 1, 3, 6, 2, 2, 5, 1],
                                   "region": ["A", "B"] * 5,
                                   "other": [20, 40, 0, -10, 30, 60, 24, 16, 50, 10]})

    def test_non_temporal_profile_and_exact_statistics(self):
        with tempfile.TemporaryDirectory() as directory:
            file = Path(directory) / "data.csv"
            self.frame.to_csv(file, index=False)
            frame = load(file)
            report = overview(frame, file, "uploads", {"dataset_id": 1})
        self.assertEqual(report["row_count"], 10)
        self.assertIn("10 rows", report["executive_summary"]["observed"])
        self.assertEqual(report["kpis"][0]["value"], 10)
        self.assertEqual(len(report["dataset_sha256"]), 64)
        self.assertEqual(describe(frame, "measure")["statistics"]["sum"], 120)
        self.assertEqual(next(x for x in dictionary(frame) if x["name"] == "region")["semantic_type"], "categorical")

    def test_relationship_and_grounded_questions(self):
        relation = relationship(self.frame, "measure", "other")
        self.assertAlmostEqual(relation["pearson"], 1)
        self.assertEqual(answer(self.frame, "How many rows?")["evidence"]["value"], 10)
        first = answer(self.frame, "What is the total measure?")
        self.assertEqual(first["evidence"]["value"], 120)
        follow = answer(self.frame, "Now group by region", first["context"])
        self.assertEqual(follow["plan"]["operation"], "sum")
        self.assertEqual(len(follow["evidence"]["rows"]), 2)
        self.assertEqual(answer(self.frame, "Delete all records")["status"], "unsupported")

    def test_safe_kpi_and_scenario(self):
        self.assertEqual(custom_kpi(self.frame, "SUM(measure)-SUM(cost)")["value"], 94)
        with self.assertRaises(ValueError):
            custom_kpi(self.frame, "__import__('os').system('echo bad')")
        self.assertEqual(arithmetic_scenario(self.frame, "measure", 10)["scenario_total"], 132)

    def test_weighted_decision_and_infeasible_optimization(self):
        decision = weighted_decision([{"name":"quality","weight":.6,"direction":"benefit"},
                                      {"name":"cost","weight":.4,"direction":"cost"}],
                                     [{"name":"A","values":{"quality":8,"cost":100}},
                                      {"name":"B","values":{"quality":7,"cost":80}}])
        self.assertEqual(decision["ranking"][0]["name"], "A")
        solved = linear_optimization({"variables":[{"name":"x","lower":0,"upper":10}],
            "objective":[2],"constraints":[{"coefficients":[1],"operator":"<=","limit":5}],"maximize":True})
        self.assertEqual(solved["objective_value"], 10)
        infeasible = linear_optimization({"variables":[{"name":"x","lower":0,"upper":1}],
            "objective":[1],"constraints":[{"coefficients":[1],"operator":">=","limit":2}]})
        self.assertEqual(infeasible["status"], "infeasible_or_unresolved")

    def test_ahp_topsis_and_explicit_monte_carlo(self):
        ahp = ahp_weights(["quality", "cost"], [[1, 2], [.5, 1]])
        self.assertEqual(ahp["status"], "consistent")
        self.assertAlmostEqual(ahp["weights"]["quality"], 2 / 3)
        criteria = [{"name":"quality","weight":.8,"direction":"benefit"},
                    {"name":"cost","weight":.2,"direction":"cost"}]
        alternatives = [{"name":"A","values":{"quality":8,"cost":100}},
                        {"name":"B","values":{"quality":7,"cost":80}}]
        ranked = topsis(criteria, alternatives)
        self.assertEqual(ranked["ranking"][0]["name"], "A")
        simulated = monte_carlo({"inputs":[{"name":"x","distribution":"uniform","low":2,"high":2}],
                                 "coefficients":[3],"simulations":100,"seed":1})
        self.assertEqual(simulated["mean"], 6)

    def test_observed_temporal_relationship_without_causal_claim(self):
        frame = pd.DataFrame({"period": ["2024-01-01", "2024-01-15", "2024-02-01", "2024-02-15"],
                              "measure": [1, 3, 5, 7]})
        result = relationship(frame, "period", "measure")
        self.assertEqual(result["method"], "observed_monthly_mean")
        self.assertEqual([row["mean"] for row in result["periods"]], [2, 6])
        self.assertIn("partial months", result["limitation"])
        self.assertEqual(answer(frame, "Show trend of measure by period")["status"], "answered")


if __name__ == "__main__":
    unittest.main()
