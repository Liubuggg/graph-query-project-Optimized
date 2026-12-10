"""Local invariants for direct matrix optimization; no training or GPU runs."""
import unittest
from unittest.mock import patch

import torch

from query_representation import compile_query
from physical_plan.matrix import OPERATORS
from physical_plan.optimizer.constrained_decode import Projection
from physical_plan.optimizer.estimator import Estimator
from physical_plan.optimizer.matrix_space import MatrixSpace
from physical_plan.optimizer.planning import QueryTree
from physical_plan.optimizer.reference import Graph, execute
from physical_plan.optimizer.search import optimize


class DirectSearchTests(unittest.TestCase):
    def test_forced_scoped_plan(self):
        tree = QueryTree(compile_query("(a/b|c)*", numeric=True))
        space = MatrixSpace(tree, 10, {}, False, 3)
        scores = space.discrete_scores()
        # Prefer external FIX, UNION and composition to fused WALK.
        for types in scores["T"]:
            for op in ("FIX", "JOIN", "UNION"):
                types[OPERATORS.index(op)] = 8.0
            types[OPERATORS.index("MAT")] = -8.0
        bundle, plan = Projection(tree, scores).build()
        self.assertTrue({"FIX", "JOIN", "UNION"} <= {n["operator"] for n in plan["operators"]})
        graph = Graph([(0, "a", 1), (1, "b", 2), (2, "c", 3)], range(5))
        expected = {(i, i) for i in range(5)} | {(0, 2), (0, 3), (2, 3)}
        self.assertEqual(execute(bundle, graph), expected)

    def test_no_pool_or_training(self):
        torch.set_num_threads(1)
        model = Estimator(["vertices"], ["free"])
        before = [p.detach().clone() for p in model.parameters()]
        with patch("physical_plan.optimizer.planning.candidates", side_effect=AssertionError):
            result = optimize(
                model,
                "Q(x,z)=a(x,y) AND b(y,z)",
                {"stats": {"vertices": 3}, "environment": {"free": 4}, "deadline_s": 2},
                steps=2,
                slot_budget=6,
            )
        self.assertEqual(len(result["bundle"]["M"][0]), 11)
        self.assertTrue(
            all(p.grad is None and torch.equal(p, v) for p, v in zip(model.parameters(), before))
        )

    def test_capacity(self):
        tree = QueryTree(compile_query("Q(x,z)=a(x,y) AND b(y,z)", numeric=True))
        space = MatrixSpace(tree, 1, {}, False, 1)
        with self.assertRaisesRegex(ValueError, "budget"):
            Projection(tree, space.discrete_scores()).build()
