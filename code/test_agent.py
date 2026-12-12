"""Regression tests use only the worked inputs and mutations of produced plans."""

import json
import unittest
from copy import deepcopy
from archive import BASE, DATA, Archive, read_csv
from evaluation.main import verify, sample_check, shape
from decisions import passes


class Regression(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db = Archive()
        cls.qs = read_csv(DATA / "marketing_requests.csv")
        cls.plans = shape(BASE.parent / "output.csv", cls.qs)
        cls.traces = {
            t["case_id"]: t
            for t in map(
                json.loads, (BASE / "evaluation/traces.jsonl").read_text().splitlines()
            )
        }

    def test_samples(self):
        result = sample_check(self.db)
        n = len(read_csv(DATA / "sample_marketing_requests.csv"))
        self.assertTrue(result.startswith(f"{n}/{n} "), result)

    def test_inclusive_and_unknown(self):
        for op in ["<=", ">="]:
            q = dict(secondary_operator=op, secondary_limit_pct="8")
            self.assertTrue(passes(q, 2, 25))
            self.assertIsNone(passes(q, None, 25))
            self.assertIsNone(passes(q, 0, 0))
            self.assertEqual(passes(q, 0, 25), op == "<=")

    def corrupt(self, predicate, mutate):
        q = next(q for q in self.qs if predicate(self.plans[q["case_id"]]))
        k = q["case_id"]
        p = deepcopy(self.plans[k])
        verify(q, p, self.traces[k], self.db)
        mutate(p)
        with self.assertRaises(ValueError):
            verify(q, p, self.traces[k], self.db)

    def test_bad_citation(self):
        self.corrupt(lambda p: True, lambda p: p["evidence_refs_json"].pop())

    def test_bad_amount(self):
        self.corrupt(
            lambda p: p["allocations_json"],
            lambda p: p["allocations_json"][0].update(allocation_usd=9999),
        )

    def test_fabricated_rate(self):
        self.corrupt(
            lambda p: True,
            lambda p: p["decision_metrics_json"][0]["secondary"].update(value=999),
        )

    def test_omitted_arm(self):
        self.corrupt(
            lambda p: any(t["status"] == "analyzed" for t in p["comparisons_json"]),
            lambda p: p["comparisons_json"][0]["arms"].pop(),
        )

    def test_wrong_schedule(self):
        self.corrupt(
            lambda p: any("result_date" in t for t in p["comparisons_json"]),
            lambda p: p["comparisons_json"][-1].update(result_date="2099-01-01"),
        )


if __name__ == "__main__":
    unittest.main()
