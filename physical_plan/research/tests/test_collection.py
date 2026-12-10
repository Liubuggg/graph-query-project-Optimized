import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import subprocess

from physical_plan.research.backend import make_task
from physical_plan.research.corpus import collect, prepare
from physical_plan.research.data import (
    layout_for,
    oracle,
    read_json,
    read_training_records,
    snapshot,
    write_json,
)
from physical_plan.research.representation import canonical_plan
from physical_plan.research.runner import run_task, _fnv
from physical_plan.research.whole_task import execute


class Collection(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d = Path(tmp.name)
        graph = self.d / "graph"
        graph.write_text("0 a 1\n")
        self.meta = snapshot(graph)
        self.l = layout_for("a", self.meta)
        self.truth = oracle(self.l, self.meta)
        self.task = make_task(self.l, canonical_plan(self.l), output="count")
        self.exe = self.d / "curpq_gpu"
        self.exe.touch()

    def simulated_process(self, args, **opts):
        if "--validate-plan" in args:
            return subprocess.CompletedProcess(args, 0, stdout="", stderr="")
        planpath = Path(args[args.index("--plan-file") + 1])
        digest = _fnv(planpath.read_text())
        if "--print-results" in args:
            opts["stdout"].write(b"0\t1\n")
        opts["stderr"].write(
            (
                f"[planir] hash={digest} heuristic=disabled\n"
                + f"[planir-actual] hash={digest} traversal=forward segment_order= start_segment=0\nresults=1\n"
            ).encode()
        )
        return subprocess.CompletedProcess(args, 0)

    def test_accounting_success_resume_rejection(self):
        pooldir = self.d / "pool"
        manifest = prepare(self.l, pooldir, limit=1, output="count")
        with patch(
            "physical_plan.research.runner.subprocess.run",
            side_effect=self.simulated_process,
        ) as command:

            def run():
                return collect(
                    pooldir / "pool.json",
                    self.meta,
                    self.truth,
                    self.d / "runs",
                    bin_dir=self.d,
                    repeats=2,
                    family="edge",
                )

            self.assertEqual(run(), {"ok": 2})
            self.assertEqual(run(), {"ok": 2})
            self.assertEqual(command.call_count, 4)
        examples = read_training_records([self.d / "runs"])
        self.assertEqual(len(examples), 2)
        self.assertNotEqual(examples[0].run_id, examples[1].run_id)
        with patch(
            "physical_plan.research.runner.subprocess.run",
            side_effect=self.simulated_process,
        ):
            rec = run_task(
                self.task,
                self.meta,
                {**self.truth, "count": 99},
                self.d / "wrong",
                bin_dir=self.d,
                family="edge",
            )
        self.assertFalse(rec["eligible"])
        self.assertEqual(rec["status"], "incorrect")
        self.assertEqual(read_training_records([self.d / "wrong"]), [])
        taskfile = self.d / "runs" / ("0-" + self.task["plan_id"]) / "task.json"
        obj = read_json(taskfile)
        obj["native"]["planir"] += "\n"
        taskfile.write_text(json.dumps(obj))
        with self.assertRaises(ValueError):
            read_training_records([self.d / "runs"])

    def test_frozen_pool_does_not_execute_swapped_task(self):
        pool = self.d / "pool"
        manifest = prepare(self.l, pool, limit=1, output="count")
        other = make_task(self.l, canonical_plan(self.l, direction="reverse"), "count")
        (pool / manifest["cases"][0]["file"]).write_text(json.dumps(other))
        with patch("physical_plan.research.runner.subprocess.run") as process:
            with self.assertRaisesRegex(ValueError, "differs from frozen"):
                collect(
                    pool / "pool.json",
                    self.meta,
                    self.truth,
                    self.d / "out",
                    bin_dir=self.d,
                    repeats=1,
                    family="edge",
                )
            process.assert_not_called()

    def test_native_graph_cannot_drop_vertex_labels_or_wrap_vertex_ids(self):
        labels = self.d / "labels"
        labels.write_text("0 Person\n0 Tag\n")
        graph = self.d / "graph"
        for name, reason in (("two-labels", "last label"), ("large-id", "uint32")):
            if name == "large-id":
                graph.write_text("4294967296 a 1\n")
            meta = snapshot(graph, vertex_labels=labels)
            layout = layout_for("Q(x)=a(x,y) AND x:Person", meta)
            task = make_task(layout, canonical_plan(layout))
            with patch("physical_plan.research.runner.subprocess.run") as process:
                rec = run_task(
                    task,
                    meta,
                    oracle(layout, meta),
                    self.d / name,
                    bin_dir=self.d,
                    family="labels",
                )
                process.assert_not_called()
            self.assertEqual(rec["status"], "unsupported")
            self.assertIn(reason, rec["reason"])
            self.assertFalse(rec["eligible"])

    def test_whole_task_checks_oracle_before_resource_failures(self):
        with patch("physical_plan.research.whole_task.subprocess.run") as process:
            with self.assertRaisesRegex(ValueError, "nonnegative count"):
                execute(
                    self.task,
                    self.meta,
                    {**self.truth, "count": None},
                    self.d / "out",
                    executable=self.exe,
                    family="edge",
                )
            process.assert_not_called()

    def test_whole_task_contract(self):
        def reply(args, **kwargs):
            phase = args[1]
            rows = Path(args[args.index("--rows") + 1])
            output = Path(args[args.index("--reply") + 1])
            rep = dict(
                format="three-matrix-reply-v1",
                plan_id=self.task["plan_id"],
                graph_id=self.meta["graph_id"],
                engine_build="test-transport",
                backend_class="reference",
                status="ok",
                enforced_budget_gib=None,
            )
            if phase == "run":
                rep.update(actual_program=self.task["program"], result_count=1)
                rows.write_text("0\t1\n")
            write_json(output, rep)
            return subprocess.CompletedProcess(args, 0)

        with patch(
            "physical_plan.research.whole_task.subprocess.run", side_effect=reply
        ):
            rec = execute(
                self.task,
                self.meta,
                self.truth,
                self.d / "out",
                executable=self.exe,
                family="edge",
                backend_class="reference",
            )
        self.assertEqual(rec["status"], "ok")
        self.assertFalse(rec["eligible"])
        self.assertEqual(read_training_records([self.d / "out"]), [])

    def test_timeout_is_censored_and_unsupported_excluded(self):
        def timeout(args, **kwargs):
            if "--validate-plan" in args:
                return self.simulated_process(args, **kwargs)
            raise subprocess.TimeoutExpired(args, 0.01)

        with patch("physical_plan.research.runner.subprocess.run", side_effect=timeout):
            rec = run_task(
                self.task,
                self.meta,
                self.truth,
                self.d / "late",
                bin_dir=self.d,
                deadline=0.01,
                family="edge",
            )
        self.assertEqual(rec["status"], "timeout")
        self.assertNotIn("seconds", rec)
        self.assertTrue(rec["eligible"])
        with patch(
            "physical_plan.research.runner.subprocess.run",
            return_value=subprocess.CompletedProcess(
                [], 2, stderr="UNSUPPORTED_OPERATOR", stdout=""
            ),
        ):
            rec = run_task(
                self.task,
                self.meta,
                self.truth,
                self.d / "reject",
                bin_dir=self.d,
                family="edge",
            )
        self.assertEqual(rec["status"], "unsupported")
        self.assertFalse(rec["eligible"])
