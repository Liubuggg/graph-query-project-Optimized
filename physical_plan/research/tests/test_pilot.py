"""Regression checks for the P0 matrix-to-execution interface."""

import copy
import unittest

from physical_plan.research.backend import make_task, reload_task
from physical_plan.research.execution_dataflow import (
    Preparation,
    derive_execution_dataflow,
)
from physical_plan.research.representation import assemble, build_layout, canonical_plan
from physical_plan.research.search import project


class PilotTaskTests(unittest.TestCase):
    def test_shared_fix_body_is_exported_as_one_external_relation(self):
        for quantifier in ("*", "+"):
            with self.subTest(quantifier=quantifier):
                self.check_shared_fix(quantifier)

    def check_shared_fix(self, quantifier):
        layout = build_layout(f"Q(x,z)=(a/b){quantifier}(x,z) AND (c/(a/b))(x,z)")
        star, other = layout.roots
        body = layout.children[star][0]
        reused = layout.children[other][-1]
        first, second, *_ = [i for i, kind in enumerate(layout.slots) if kind == "WALK"]
        fix, alias, join = (layout.slots.index(kind) for kind in ("FIX", "MAT", "JOIN"))
        plan = assemble(
            layout,
            [
                dict(
                    slot=first,
                    components=[body],
                    entry=layout.endpoints[body][0],
                    store=True,
                ),
                dict(slot=fix, components=[star], inputs=[first]),
                dict(slot=alias, components=[reused], inputs=[first], store=True),
                dict(
                    slot=second,
                    components=[other],
                    inputs=[alias],
                    entry=layout.endpoints[other][0],
                ),
                dict(slot=join, inputs=[fix, second], order=layout.output),
            ],
        )
        task = make_task(layout, plan, pilot=True)
        [fix_read] = task["execution_interfaces"]["fix_reads"]
        self.assertEqual((fix_read["consumer"], fix_read["producer"]), (fix, first))
        self.assertEqual(fix_read["body_occurrence"], body)
        [read] = task["execution_interfaces"]["cache_reads"]
        self.assertEqual(read["producer"], first)
        flow = derive_execution_dataflow(layout, task["program"])
        self.assertEqual(
            [event for event in flow.preparations if event.producer == first],
            [Preparation(first, first, "explicit_index")],
        )
        self.assertEqual(
            {
                (edge.consumer, edge.role)
                for edge in flow.reads
                if edge.producer == first
            },
            {(fix, "closure_index"), (alias, "alias"), (second, "cache_index")},
        )
        # One noisy WCOJ row must not destroy already selected FIX and cache edges.
        scores = [[0.97 if bit else 0.03 for bit in row] for row in plan.U]
        row = layout.u_rows.index((join, 1))
        other = next(port for port in layout.output if not plan.U[row][port])
        scores[row][other] = 0.51
        repaired = project(
            layout, plan.M, scores, derive_join_storage=True, explicit_plus=True
        )
        self.assertEqual(repaired.M, plan.M)
        self.assertEqual(
            make_task(layout, repaired, pilot=True)["execution_interfaces"],
            task["execution_interfaces"],
        )
        reload_task(task)
        legacy = copy.deepcopy(task)
        del legacy["execution_interfaces"]["fix_reads"]
        reload_task(legacy)
        fix_read["coverage"] = {"kind": "partial"}
        with self.assertRaisesRegex(ValueError, "matrix-derived program"):
            reload_task(task)

    def test_private_fix_body_keeps_its_selected_execution_mode(self):
        layout = build_layout("Q(x,z)=(a/b)*(x,z)")
        star = layout.roots[0]
        body = layout.children[star][0]
        walk, fix = (layout.slots.index(kind) for kind in ("WALK", "FIX"))
        for stored, mode in [(False, "frontier_body"), (True, "precomputed_body")]:
            plan = assemble(
                layout,
                [
                    dict(
                        slot=walk,
                        components=[body],
                        entry=layout.endpoints[body][0],
                        store=stored,
                    ),
                    dict(slot=fix, components=[star], inputs=[walk]),
                ],
            )
            task = make_task(layout, plan, pilot=True)
            self.assertNotIn("fix_reads", task["execution_interfaces"])
            self.assertEqual(task["program"]["interfaces"]["closures"][0]["mode"], mode)
            flow = derive_execution_dataflow(layout, task["program"])
            self.assertEqual(
                flow.preparations,
                (Preparation(walk, fix, "closure_body_index"),) if stored else (),
            )
            self.assertEqual(
                [edge.role for edge in flow.reads],
                ["closure_index" if stored else "frontier"],
            )

    def test_derived_storage_keeps_matrix_bit_clear(self):
        layout = build_layout("Q(x,z)=a/b(x,y) AND c(y,z)")
        old = make_task(layout, canonical_plan(layout))
        hard = canonical_plan(layout, derive_join_storage=True)
        task = make_task(layout, hard, pilot=True)
        walk, join = task["program"]["operators"]
        self.assertFalse(walk["materialize"])
        self.assertEqual(
            task["program"]["interfaces"]["edges"][0]["delivery"], "indexed"
        )
        self.assertEqual(
            task["execution_interfaces"]["materializations"][0]["producer"], walk["id"]
        )
        self.assertEqual(join["inputs"], [walk["id"]])
        flow = derive_execution_dataflow(layout, task["program"])
        self.assertEqual(flow, derive_execution_dataflow(layout, old["program"]))
        self.assertEqual(
            flow.preparations, (Preparation(walk["id"], walk["id"], "required_index"),)
        )
        self.assertEqual(len(flow.direct_labels), 1)

        self.assertEqual(
            {k: v for k, v in old["native"].items() if k != "plan_id"},
            {k: v for k, v in task["native"].items() if k != "plan_id"},
        )
        reload_task(old)
        reload_task(task)

    def test_current_pilot_masks_explicit_plus_but_keeps_whole_walk(self):
        import torch
        from physical_plan.research.search_constraints import SoftSpace

        layout = build_layout("Q(x,z)=(a/b)+(x,z)")
        plus = layout.roots[0]
        body = layout.children[plus][0]
        walk, fix = (layout.slots.index(kind) for kind in ("WALK", "FIX"))
        explicit = assemble(
            layout,
            [
                dict(slot=walk, components=[body], entry=layout.endpoints[body][0]),
                dict(slot=fix, components=[plus], inputs=[walk]),
            ],
        )
        n = len(layout.kinds)
        relaxed, _ = SoftSpace(layout, pilot=True).relaxation(1)
        self.assertEqual(relaxed[n + fix, plus].item(), 0)
        self.assertGreater(relaxed[n + walk, plus].item(), 0)
        task = make_task(
            layout,
            project(layout, explicit.M, explicit.U, derive_join_storage=True),
            pilot=True,
        )
        self.assertEqual(
            [op["operator"] for op in task["program"]["operators"]], ["WALK"]
        )
        self.assertTrue(torch.isfinite(relaxed).all())
        enabled, _ = SoftSpace(layout, pilot=True, explicit_plus=True).relaxation(1)
        different = (relaxed == 0) ^ (enabled == 0)
        self.assertEqual(different.nonzero().tolist(), [[n + fix, plus]])
        task = make_task(
            layout,
            project(
                layout,
                explicit.M,
                explicit.U,
                derive_join_storage=True,
                explicit_plus=True,
            ),
            pilot=True,
        )
        self.assertEqual(task["program"]["operators"][-1]["operator"], "FIX")
        self.assertFalse(
            task["program"]["interfaces"]["closures"][0]["include_identity"]
        )

    def test_pilot_required_storage_has_no_soft_penalty(self):
        import torch
        from physical_plan.research.search_constraints import SoftSpace

        layout = build_layout("Q(x,z)=a/b(x,y) AND c(y,z)")
        plan = canonical_plan(layout, derive_join_storage=True)
        residuals = SoftSpace(layout, pilot=True).residuals(
            torch.tensor(plan.M).float(), torch.tensor(plan.U).float()
        )
        self.assertAlmostEqual(residuals["interface"].item(), 0.0)

    def test_base_labels_need_no_extra_walk(self):
        layout = build_layout("Q(x,z)=a(x,y) AND b(y,z)")
        task = make_task(
            layout, canonical_plan(layout, derive_join_storage=True), pilot=True
        )
        self.assertEqual(
            [op["operator"] for op in task["program"]["operators"]], ["JOIN"]
        )
        self.assertEqual(task["execution_interfaces"]["materializations"], [])

    def test_task_reloads_with_equivalent_cross_host_feature_rounding(self):
        layout = build_layout("Q(x,y)=a(x,y)", label_stats={"a": {"edge_count": 2}})
        task = make_task(layout, canonical_plan(layout), pilot=True)
        task["layout"]["X"][0][29] += 2e-16
        reload_task(task)
        task["layout"]["X"][0][29] += 1e-5
        with self.assertRaisesRegex(ValueError, "versioned query encoding"):
            reload_task(task)

    def test_hard_projection_shares_one_cache_in_both_directions(self):
        layout = build_layout("Q(x,z)=a/b*(x,z) AND c/b*(x,z)")
        first, second = [i for i, kind in enumerate(layout.kinds) if kind == "STAR"]
        producer, left, right, *_ = [
            i for i, kind in enumerate(layout.slots) if kind == "WALK"
        ]
        alias = layout.slots.index("MAT")
        join = layout.slots.index("JOIN")
        for reverse in (False, True):
            instructions = [
                dict(
                    slot=producer,
                    components=[first],
                    entry=layout.endpoints[first][0],
                    store=True,
                ),
                dict(slot=alias, components=[second], inputs=[producer], store=True),
                dict(slot=join, inputs=[left, right], order=layout.output),
            ]
            for slot, root, dep in zip((left, right), layout.roots, (producer, alias)):
                instructions.append(
                    dict(
                        slot=slot,
                        components=[root],
                        inputs=[dep],
                        entry=layout.endpoints[root][reverse],
                    )
                )
            hard = assemble(layout, instructions)
            task = make_task(
                layout,
                project(layout, hard.M, hard.U, derive_join_storage=True),
                pilot=True,
            )
            reads = task["execution_interfaces"]["cache_reads"]
            flow = derive_execution_dataflow(layout, task["program"])
            self.assertEqual(
                sum(event.producer == producer for event in flow.preparations), 1
            )
            self.assertEqual(
                {
                    (edge.producer, edge.consumer, edge.direction)
                    for edge in flow.reads
                    if edge.role == "cache_index"
                },
                {
                    (producer, consumer, "in" if reverse else "out")
                    for consumer in (left, right)
                },
            )
            self.assertEqual([r["producer"] for r in reads], [producer, producer])
            self.assertEqual([r["occurrence"] for r in reads], [first, second])
            self.assertEqual(
                {r["direction"] for r in reads}, {"in" if reverse else "out"}
            )
            self.assertEqual(
                {
                    m["producer"]
                    for m in task["execution_interfaces"]["materializations"]
                },
                {left, right},
            )
            reload_task(task)
            tampered = copy.deepcopy(task)
            tampered["execution_interfaces"]["cache_reads"][0]["coverage"] = {
                "kind": "partial"
            }
            with self.assertRaisesRegex(ValueError, "matrix-derived program"):
                reload_task(tampered)
