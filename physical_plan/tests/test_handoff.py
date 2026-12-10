import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from physical_plan.examples.handoff.generate import HERE
from physical_plan.handoff import export_plan
from physical_plan.optimizer.reference import Graph, execute
from physical_plan.tests.test_decoder import QUERY, paper_plan
from physical_plan.submission import submit


def read(name):
    return json.loads((HERE / name).read_text())


class HandoffTests(unittest.TestCase):
    def test_regenerate_and_check_complete_answers(self):
        fixture = read("fixture.json")
        graph = Graph(fixture["edges"], fixture["vertices"])
        for name, result in fixture["expected"].items():
            bundle = read(f"{name}.matrix.json")
            plan = export_plan(bundle, source=bundle["source"], query_id=name)
            self.assertEqual(json.loads(json.dumps(plan)), read(f"{name}.plan.json"))
            self.assertEqual(sorted(execute(bundle, graph)), list(map(tuple, result["rows"])))
            self.assertEqual([plan["query_input"]["port_columns"][c]["value"]
                              for c in plan["result"]["columns"]], result["columns"])
        plan = read("crpq.plan.json")
        self.assertEqual({o["operator"] for o in plan["operators"]},
                         {"WALK", "FIX", "MAT", "JOIN", "UNION"})
        join = next(o for o in plan["operators"] if o["operator"] == "JOIN")
        self.assertEqual(join["contract"]["shared_columns"], [0, 1])
        self.assertEqual(join["attributes"]["variable_order"], [1, 0, 2])

    def test_source_decisions_and_invalid_split(self):
        bundle = read("q9.matrix.json")
        with self.assertRaisesRegex(ValueError, "source disagrees"):
            export_plan(bundle, source="b/a*/c*")
        before = export_plan(bundle)
        cfg = bundle["catalog"]["slots"]["0"]
        cfg["reuse"][0][1] = False
        self.assertNotEqual(before["plan_id"], export_plan(bundle)["plan_id"])
        cfg["segments"][0].reverse()
        with self.assertRaisesRegex(ValueError, "segment order"):
            export_plan(bundle)

    def test_same_query_distinguishes_enumeration_and_correlated_access(self):
        plans = []
        for variant in ("candidate", "fused", "split"):
            m, pi, catalog = paper_plan(variant)
            plans.append(export_plan(dict(query=QUERY, M=m, Pi=pi, catalog=catalog)))
        self.assertEqual(len({p["plan_id"] for p in plans}), 3)
        verify = next(op for op in plans[0]["operators"]
                      if op["attributes"].get("access") == "verify_pair")
        channel = next(e for e in plans[0]["channels"] if e["to"] == verify["id"])
        self.assertEqual(channel["mapping"], [[0, 0], [1, 1]])
        self.assertEqual(verify["attributes"]["required"], [0, 1])

    def test_count_semantics(self):
        bundle = read("crpq.matrix.json")
        projected = export_plan(bundle, result_mode="count_projected_distinct")
        bindings = export_plan(bundle, result_mode="count_full_bindings")
        self.assertEqual(projected["result"]["columns"], [0, 2])
        self.assertEqual(bindings["result"]["columns"], [0, 1, 2])
        self.assertNotEqual(projected["plan_id"], bindings["plan_id"])

    def test_submission_gates(self):
        bundle = read("q9.matrix.json")
        answer = read("fixture.json")["expected"]["q9"]["rows"]
        plan = export_plan(bundle)
        ack = dict(plan_id=plan["plan_id"], status="ok")
        for outcome in ("ok", "unsupported", "plan_mismatch", "incorrect", "timeout",
                        "memory_guard", "unverified", "wrong_id"):
            backend = Mock()
            actual = json.loads(json.dumps(plan))
            if outcome == "plan_mismatch":
                actual["operators"][0]["attributes"]["reuse"].reverse()
            backend.check.return_value = dict(ack, status="unsupported", slot=0) if (
                outcome == "unsupported") else ack
            backend.run.return_value = dict(ack, actual_plan=actual, execution_seconds=0.01,
                                            answer=answer if outcome != "incorrect" else answer * 2)
            if outcome in ("timeout", "memory_guard"):
                backend.run.return_value["status"] = outcome
            if outcome == "wrong_id":
                backend.run.return_value["plan_id"] = "other"
            with self.subTest(outcome=outcome), tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / "observation.json"
                record = submit(bundle, backend, path, expected=None if outcome == "unverified" else answer)
                self.assertEqual(record["valid_performance"], outcome == "ok")
                self.assertEqual(record["status"], "error" if outcome == "wrong_id" else outcome)
                self.assertEqual(record["status"], json.loads(path.read_text())["status"])
                self.assertEqual(backend.run.called, outcome != "unsupported")
