import itertools
import random
import unittest

import torch

from physical_plan.research.representation import (
    HardPlan,
    blank_plan,
    build_layout,
    validate_plan,
)
from physical_plan.research.search import _binding_order, project, propose, optimize
from physical_plan.research.search_constraints import SoftSpace


class SearchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def test_binding_projection_equals_exhaustive_maximum(self):
        rng = random.Random(19)
        for n in range(2, 7):
            # Nonconsecutive column IDs simulate scoped/private ports that are
            # absent from this particular join.
            vs = list(range(1, 2 * n + 1, 2))
            scores = [[rng.random() for _ in range(2 * n)] for _ in vs]
            objective = lambda perm: sum(scores[i][v] for i, v in enumerate(perm))
            best = max(map(objective, itertools.permutations(vs)))
            self.assertAlmostEqual(objective(_binding_order(scores, vs)), best)
        self.assertEqual(_binding_order([[0.90, 0.89], [0.88, 0.01]], [0, 1]), [1, 0])

    def test_query_second_atom_can_drive_first(self):
        layout = build_layout("Q(x,y,z)=a(x,y) AND b(y,z)")
        plan = blank_plan(layout)
        n = len(layout.kinds)
        first, second = layout.roots
        a, b = [i for i, op in enumerate(layout.slots) if op == "WALK"]
        plan.M[n + a][first] = 0.9
        plan.M[n + b][second] = 0.85
        plan.M[n + a][n + b] = 0.95
        # Keep the continuous matrices genuinely soft so thresholding alone
        # cannot produce a valid program.
        for row in plan.U:
            for v in range(len(row)):
                row[v] = 0.3
        hard = project(layout, plan.M, plan.U)
        ops = validate_plan(layout, hard)["operators"]
        self.assertEqual([o["components"] for o in ops], [[second], [first]])
        self.assertEqual(ops[1]["access"], "extend")
        self.assertEqual(ops[1]["inputs"], [ops[0]["id"]])

    def test_valid_hard_programs_have_zero_constraint_residual(self):
        # Includes correlated expansion, predicate, multiple cached transitions,
        # and a repeated compound subexpression with fresh private ports.
        queries = [
            "Q(x,y,z)=a(x,y) AND b(y,z)",
            "Q(x)=a(x,u) AND (c/b)?(u,x) AND x:Person",
            "H=a/b; Q(x,z)=H(x,y) AND H(z,y)",
        ]
        for q in queries:
            layout = build_layout(q)
            space = SoftSpace(layout)
            verified = 0
            for seed in range(40):
                try:
                    plan = propose(layout, seed)
                except ValueError:
                    continue
                m = torch.tensor(plan.M, dtype=torch.float32)
                u = torch.tensor(plan.U, dtype=torch.float32)
                for group, value in space.residuals(m, u).items():
                    self.assertAlmostEqual(
                        float(value), 0.0, places=6, msg=(q, seed, group)
                    )
                verified += 1
            self.assertGreater(verified, 5, q)

    def test_updated_logits_are_decoded_after_single_step(self):
        layout = build_layout("a")
        space = SoftSpace(layout, seed=0)
        w = next(i for i, s in enumerate(layout.slots) if s == "WALK")
        row = layout.u_rows.index((w, 0))
        s, t = layout.endpoints[layout.roots[0]]
        _, before = space.relaxation(1.0)
        target = min((s, t), key=lambda p: before[row, p].item())

        class Scorer(torch.nn.Module):
            def __init__(self):
                super().__init__()
                self.scale = torch.nn.Parameter(torch.tensor(1.0))

            def prepare(self, q):
                return q

            def forward(self, fixed, M, U, environment, time_limit_s):
                cost = -20 * self.scale * torch.as_tensor(U)[row, target]
                return dict(log_time=cost, finish_logit=cost * 0)

        result = optimize(
            Scorer(), layout, steps=1, restarts=1, seed=0, learning_rate=0.7
        )
        chosen = HardPlan.from_dict(result["plan"])
        self.assertEqual(chosen.U[row][target], 1)
        self.assertEqual(result["iterations"], 1)


if __name__ == "__main__":
    unittest.main()
