from collections import Counter
import copy
import math
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import torch

from physical_plan.research.backend import make_task, reload_task
from physical_plan.research.corpus import check_partitions
from physical_plan.research.model import CostEstimator, environment_values
from physical_plan.research.representation import (
    build_layout,
    canonical_plan,
    HardPlan,
    validate_plan,
)
from physical_plan.research.search import optimize
from physical_plan.research.search_constraints import SoftSpace
from physical_plan.research.train import (
    TrainingExample,
    fit,
    load_checkpoint,
    targets,
    LossWeights,
    batch_loss,
    evaluate,
)


def observations(q, family):
    l = build_layout(q)
    records = []
    for idx, direction in enumerate(("forward", "reverse")):
        p = canonical_plan(l, direction)
        records.append(
            TrainingExample(
                l,
                p.M,
                p.U,
                {"free_gib": 30},
                20.0,
                "ok",
                1.0 + idx,
                2**20,
                2048,
                group=family,
                plan_id=str(idx),
                split_key=family,
                run_id=family + str(idx),
            )
        )
    return records


class Learning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(1)

    def test_shared_hard_soft_input_and_gradients(self):
        l = build_layout("Q(x,z)=a*(x,y) AND b(y,z)")
        a, b = canonical_plan(l), canonical_plan(l, order=[2, 1, 0])
        torch.manual_seed(11)
        f = CostEstimator().eval()
        g = f.prepare(l)
        x = f(l, a.M, a.U)["log_time"]
        self.assertEqual(x.item(), f(g, a.M, a.U)["log_time"].item())
        self.assertNotEqual(x.item(), f(g, b.M, b.U)["log_time"].item())
        space = SoftSpace(l)
        m, u = space.relaxation(0.7)
        y = f(g, m, u)["log_time"]
        grads = torch.autograd.grad(y, space.parameters(), allow_unused=False)
        self.assertTrue(all(torch.isfinite(grad).all() for grad in grads))
        self.assertTrue(all(grad.abs().sum() > 0 for grad in grads if grad.numel()))
        self.assertEqual(environment_values({}), [0.0] * 6)
        self.assertEqual(environment_values({"free_gib": 0.0})[3], 1.0)
        with self.assertRaises(ValueError):
            environment_values({"actual_peak": 1000})

    def test_time_scale_and_censored_ranking(self):
        ok, timeout = observations("a/b", "pair")
        ok.time_s = 0.030
        timeout.status = "timeout"
        timeout.time_s = None
        model = CostEstimator(time_scale_s=0.010)
        self.assertAlmostEqual(model.time_to_seconds(math.log(17)), 0.160)
        self.assertAlmostEqual(targets(ok, model.time_scale_s)["log_time"], math.log(4))
        self.assertAlmostEqual(
            targets(timeout, model.time_scale_s)["lower_time"], math.log(2001)
        )
        guesses = [
            torch.tensor(3.0, requires_grad=True),
            torch.tensor(2.0, requires_grad=True),
        ]
        pair_counts = Counter()
        loss, terms = batch_loss(
            [ok, timeout],
            [{"log_time": x} for x in guesses],
            LossWeights(timeout_ranking=1),
            time_scale_s=model.time_scale_s,
            pair_counts=pair_counts,
        )
        self.assertEqual(dict(pair_counts), {"timeout_rank": 1})
        (slow_grad,) = torch.autograd.grad(terms["timeout_rank"], guesses[1])
        self.assertLess(slow_grad.item(), 0)
        self.assertTrue(torch.isfinite(loss))
        timeout.deadline_s *= 2
        _, terms = batch_loss(
            [ok, timeout],
            [{"log_time": x} for x in guesses],
            LossWeights(timeout_ranking=1),
        )
        self.assertNotIn("timeout_rank", terms)

    def test_validation_distinguishes_unavoidable_failures(self):
        ok, bad = observations("a/b", "mixed")
        bad.status, bad.time_s = "timeout", None
        doomed = observations("c/d", "failed")
        for row in doomed:
            row.status, row.time_s = "timeout", None
        model = CostEstimator(execution_dataflow=False).eval()
        model.supervised_heads = {"log_time"}
        with patch.object(
            model, "forward", return_value={"log_time": torch.tensor(1.0)}
        ):
            report = evaluate(model, [ok, bad, *doomed])
        self.assertEqual(report["all_failed_queries"], 1)
        self.assertEqual(report["mixed_queries"], 1)
        self.assertEqual(report["avoidable_selected_failure_rate"], 0)
        self.assertEqual(report["all_candidates_selected_failure_rate"], 0.5)
        self.assertEqual(report["time_errors_by_bucket"]["all"]["count"], 1)

    def test_masks_and_failure_exclusion(self):
        ex = observations("a/b", "ab")[0]
        ex.status = "incorrect"
        self.assertEqual(targets(ex), {})
        ex.status = "timeout"
        self.assertEqual(set(targets(ex)), {"finish_logit", "lower_time"})
        ex.status = "oom"
        self.assertEqual(targets(ex), {"finish_logit": 0.0})
        ex.status = "ok"
        ex.peak_bytes = None
        self.assertNotIn("log_memory", targets(ex))
        ex.peak_bytes = 0
        self.assertEqual(targets(ex)["log_memory"], 0.0)

    def test_train_reload_search_export(self):
        train = observations("a/b*", "star-concat")
        valid = observations("a|b?", "alternative-optional")
        with tempfile.TemporaryDirectory() as d:
            ckpt = Path(d) / "cost.pt"
            hist = fit(
                train,
                valid,
                ckpt,
                epochs=2,
                batch_size=2,
                time_scale_s=0.01,
                weights=LossWeights(ranking=0.2, materialization=0.3),
            )
            self.assertEqual(hist["target_counts"]["log_time"], 2)
            model = load_checkpoint(ckpt)
            self.assertEqual(model.time_scale_s, 0.01)
            prev = {k: v.clone() for k, v in model.state_dict().items()}
            l = train[0].layout
            with patch(
                "physical_plan.research.search.propose",
                side_effect=AssertionError("pool used online"),
            ):
                res = optimize(
                    model,
                    l,
                    {"free_gib": 30.0},
                    steps=4,
                    restarts=2,
                    seed=19,
                    time_limit_s=20,
                    accept=lambda l, p: bool(make_task(l, p)["native"]),
                )
            self.assertEqual(res["iterations"], 8)
            self.assertTrue(
                all(torch.equal(v, prev[k]) for k, v in model.state_dict().items())
            )
            self.assertTrue(all(p.grad is None for p in model.parameters()))
            p = HardPlan.from_dict(res["plan"])
            l2, p2 = reload_task(make_task(l, p))
            self.assertEqual(validate_plan(l2, p2), validate_plan(l, p))
            with self.assertRaisesRegex(ValueError, "overlap"):
                fit(train, train, Path(d) / "overlap.pt", epochs=1)
            with self.assertRaisesRegex(ValueError, "overlap"):
                check_partitions(train, observations("m/n*", "disguised"))
