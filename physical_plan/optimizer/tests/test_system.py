"""Integration checks of planning, independent semantics and frozen-model search."""
import random
import tempfile
import unittest
from pathlib import Path

import torch

from physical_plan.tests.test_decoder import QUERY, paper_plan
from query_representation import compile_query
from physical_plan.optimizer.curpq import lower, project
from physical_plan.optimizer.planning import candidates
from physical_plan.optimizer.reference import Graph, execute
from physical_plan.optimizer.search import optimize
from physical_plan.optimizer.tensor_runtime import TensorGraph
from physical_plan.optimizer.training import train, load


class SystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def test_three_external_plans(self):
        graph = Graph(
            [(0, "a", 1), (1, "b", 2), (2, "c", 3), (0, "d", 3), (3, "e", 4), (3, "e", 0)]
        )
        for variant in ("split", "fused", "candidate"):
            m, pi, cat = paper_plan(variant)
            bundle = dict(query=compile_query(QUERY, numeric=True), M=m, Pi=pi, catalog=cat)
            self.assertEqual(TensorGraph(graph, "cpu").execute(bundle), {(0, 4)})

    def test_generated_plans(self):
        rng = random.Random(17)
        graph = Graph(
            [(rng.randrange(6), c, rng.randrange(6)) for c in "abcde" for _ in range(8)],
            range(8),
            {"Person": [1, 3, 7]},
        )
        runtime = TensorGraph(graph, "cpu")
        for source in [
            QUERY,
            "H=a/b Q(x,z)=H(x,y) AND H(y,z)",
            "Q(z,x,z)=Person(x) AND a?(x,y) AND b+(y,z) AND x!=4",
            "Q(x)=((a|b)+)?(x,x)",
            "Q()=1!=2",
            "Q(z)=a(3,z) AND b(x,y)",
            "Q(x,y)=a(x,y) AND b(x,y)",
        ]:
            plans = list(candidates(source, 20))
            expected = execute(plans[0], graph)
            for b in plans:
                self.assertEqual(runtime.execute(b), expected)
                self.assertEqual(execute(b, graph), expected)

    def test_native(self):
        b = list(candidates("Q(z,x)=ab(x,y) AND c(y,z) AND x!=z", 6, native=True))[-1]
        tsv, order = lower(b)
        self.assertIn("[ab]", tsv)
        self.assertIn("materialize\t", tsv)
        values = (3, 8, 9)
        self.assertEqual(project(b["query"], order, [values[i] for i in order]), (9, 3))
        rpq = list(candidates("a/b/c*", 20, native=True))
        self.assertTrue(any("start-segment" in lower(b)[0] for b in rpq))

    def test_training_and_search(self):
        context = dict(stats={"vertices": 8}, environment={"free_mib": 100}, deadline_s=5)
        records = []
        for group, source in enumerate(("a", "b/c", "c|a")):
            b = next(candidates(source, 1))
            for status in ("ok", "timeout", "oom"):
                records.append(
                    dict(
                        status=status,
                        seconds=1,
                        peak_mib=2 if status == "ok" else None,
                        context=context,
                        query_group=str(group),
                        bundle=b,
                    )
                )
        ck = train(records, epochs=2)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "model.pt"
            torch.save(ck, path)
            model = load(path)
        before = {k: v.clone() for k, v in model.state_dict().items()}
        best = optimize(model, QUERY, context, steps=3, slot_budget=12, memory_mib=100)
        self.assertTrue(all(torch.equal(v, before[k]) for k, v in model.state_dict().items()))
        self.assertTrue(all(p.grad is None for p in model.parameters()))
        self.assertEqual(best["plan"]["projection"], [0, 2])
        self.assertEqual(best["slot_budget"], 12)

    @unittest.skipUnless(torch.cuda.is_available(), "requires a CUDA device")
    def test_cuda_frontier(self):
        graph = Graph([(0, "a", 1), (1, "b", 2), (2, "c", 3), (0, "d", 3), (3, "e", 4)])
        rt = TensorGraph(graph, "cuda:0")
        for bundle in candidates(QUERY, 16):
            self.assertEqual(rt.execute(bundle), {(0, 4)})
