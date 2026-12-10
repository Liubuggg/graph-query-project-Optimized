import json
import os
from pathlib import Path
import random
import subprocess
import tempfile
import unittest

from physical_plan.optimizer.reference import Graph
from physical_plan.research.backend import fingerprint, make_task, reload_task
from physical_plan.research.data import layout_for, oracle, read_json, snapshot
from physical_plan.research.representation import (
    build_layout,
    blank_plan,
    canonical_plan,
    encode_program,
    validate_plan,
)
from physical_plan.research.representation_reference import (
    logical_result,
    physical_result,
)
from physical_plan.research.runner import _answer, _fnv, trace_matches
from physical_plan.research.search import project, propose

QUERIES = (
    "((a*/b|c*)|(d?/e))",
    "(a/b)⁻¹",
    "((a/b?)|b+)*",
    "(a/b*)|(c/b*)|b*",
    "Q(x,z)=a(x,y) AND b(y,z)",
    "Q(x)=((a/b)*/c)(x,y) AND (d/e)(x,y)",
    "Q(x,z)=a(x,y) AND b(y,u) AND ((p/q?)|r*)(x,u) AND f(u,z) AND g(x,z) AND d(z,z)",
    "Q(x)=a(x,u) AND b(u,y) AND c(y,v) AND d(x,v)",
    "Q(x)=a(x,x) AND b(y,z) AND x!=z",
    "Q()=a(x,y) AND x=y",
    "Q(x)=a(2,x) AND x:Person",
    "Q(x)=H(x,y) AND H(z,x);",
)


class Semantics(unittest.TestCase):
    def test_scope_port_features_and_renaming(self):
        l = build_layout("Q(x)=((a/b)*/d?)(x,x)")
        self.assertEqual(
            l.kinds, ["LABEL", "LABEL", "CONCAT", "STAR", "LABEL", "OPT", "CONCAT"]
        )
        self.assertEqual(l.X[0][23], 1)
        self.assertEqual(l.X[0][32 + 4], 1)
        self.assertEqual(l.endpoints[-1], (0, 0))
        self.assertEqual(l.Vs[-1][0], l.Vt[-1][0])
        renamed = build_layout(l.source.replace("x", "person"))
        self.assertEqual(l.X, renamed.X)
        self.assertEqual(l.u_rows, renamed.u_rows)
        self.assertTrue(all(len(r) == 44 for r in l.X))

    def test_randomized_independent_results(self):
        rng = random.Random(18)
        labels = list("abcdepqrfgh")
        graph = Graph(
            [(rng.randrange(6), s, rng.randrange(6)) for s in labels for _ in range(8)],
            range(7),
            {"Person": [0, 1, 3]},
        )
        coverage = set()
        for q in QUERIES:
            l = build_layout(q)
            expected = logical_result(l, graph)
            samples = [canonical_plan(l)]
            for seed in range(65):
                try:
                    samples.append(propose(l, seed))
                except ValueError:
                    continue
            for p in samples:
                program = validate_plan(l, p)
                coverage.update(op["access"] for op in program["operators"])
                self.assertEqual(project(l, p.M, p.U), p)
                self.assertEqual(encode_program(l, json.loads(json.dumps(program))), p)
                self.assertEqual(physical_result(l, p, graph), expected, (q, program))
        self.assertTrue(
            {
                "enumerate",
                "join",
                "verify_pair",
                "extend",
                "closed_loop",
                "frontier_body",
                "precomputed_body",
                "union_identity",
                "union",
            }
            <= coverage,
            coverage,
        )

    def test_shared_closed_result(self):
        l = build_layout("Q(x,z)=a*(x,y) AND a*(z,y)")
        p = blank_plan(l)
        n = len(l.kinds)
        w = l.slots.index("WALK")
        m = l.slots.index("MAT")
        j = l.slots.index("JOIN")
        first, second = l.roots
        p.M[n + w][first] = p.M[n + w][-1] = 1
        p.U[l.u_rows.index((w, 0))][l.endpoints[first][0]] = 1
        p.M[n + m][second] = p.M[n + m][n + w] = p.M[n + m][-1] = 1
        p.M[n + j][n + w] = p.M[n + j][n + m] = 1
        cols = sorted(set(l.endpoints[first] + l.endpoints[second]))
        for t, v in enumerate(cols, 1):
            p.U[l.u_rows.index((j, t))][v] = 1
        task = make_task(l, p)
        self.assertEqual(task["native"]["planir"].count("materialize\t"), 1)
        g = Graph([(1, "a", 2)], range(4))
        self.assertEqual(physical_result(l, p, g), logical_result(l, g))
        p.M[n + w][-1] = 0
        with self.assertRaises(ValueError):
            validate_plan(l, p)

    def test_hidden_witness_and_unmatched_binding(self):
        l = build_layout("Q(y)=a(x,y) AND b(y,z)")
        p = blank_plan(l)
        n = len(l.kinds)
        p.M[n][0] = p.M[n][1] = 1
        p.U[0][0] = 1
        task = make_task(l, p)
        self.assertEqual(task["program"]["operators"][0]["retained_ports"], l.output)
        self.assertIsNone(task["native"])
        graph = Graph([(1, "a", 2), (1, "a", 3), (2, "b", 4), (9, "b", 4)])
        self.assertEqual(physical_result(l, p, graph), {(2,)})
        self.assertEqual(encode_program(l, task["program"]), p)
        p = canonical_plan(l)
        j = l.slots.index("JOIN")
        p.U[l.u_rows.index((j, 2))] = p.U[l.u_rows.index((j, 1))][:]
        with self.assertRaisesRegex(ValueError, "bind"):
            validate_plan(l, p)

    def test_roundtrip_rejects_changed_instruction(self):
        l = build_layout("a/b?")
        t = make_task(l, canonical_plan(l))
        reload_task(json.loads(json.dumps(t)))
        t["native"]["planir"] = t["native"]["planir"].replace("forward", "reverse")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            reload_task(t)


class Measurement(unittest.TestCase):
    def test_shared_reverse_fused_path_keeps_physical_columns(self):
        from physical_plan.research.representation import assemble

        layout = build_layout("Q(x,z)=(a/b)(x,y) AND (a/b)(z,y)")
        first, alias = layout.roots
        walk, store, join = (layout.slots.index(k) for k in ("WALK", "MAT", "JOIN"))
        x, y = layout.endpoints[first]
        z, _ = layout.endpoints[alias]
        arcs = [(1, "a", 2), (2, "b", 4), (3, "a", 2)]
        expected = logical_result(layout, Graph(arcs))
        self.assertEqual(expected, {(1, 1), (1, 3), (3, 1), (3, 3)})
        for entry, alias_cols in ((x, (z, y)), (y, (y, z))):
            with self.subTest(entry=entry):
                plan = assemble(layout, [
                    dict(slot=walk, components=layout.children[first], entry=entry, store=True),
                    dict(slot=store, inputs=[walk], components=[alias], store=True),
                    dict(slot=join, inputs=[walk, store], order=[x, y, z]),
                ])
                wire = make_task(layout, plan)["native"]
                atoms = [r.split("\t") for r in wire["planir"].splitlines() if r.startswith("atom\t")]
                self.assertEqual(atoms[0][2], atoms[1][2])
                self.assertEqual(atoms[1][3:5], [f"v{v}" for v in alias_cols])
                self.assertEqual(physical_result(layout, plan, Graph(arcs)), expected)
                if os.environ.get("CURPQ_HOST_CONFORMANCE"):
                    with tempfile.TemporaryDirectory() as directory:
                        graph = Path(directory) / "edges.tsv"
                        graph.write_text("".join(f"{a}\t{k}\t{b}\n" for a, k, b in arcs))
                        tsv = Path(directory) / "plan.tsv"
                        tsv.write_text(wire["planir"])
                        result = subprocess.run(
                            [os.environ["CURPQ_HOST_CONFORMANCE"], graph, tsv],
                            capture_output=True, text=True, check=True,
                        )
                        self.assertEqual(result.stderr.strip(), _fnv(wire["planir"]))
                        positions = [wire["columns"].index(v) for v in layout.output]
                        actual = {tuple(int(line.split()[i]) for i in positions)
                                  for line in result.stdout.splitlines()}
                        self.assertEqual(actual, expected)

    def test_five_forum_partitions(self):
        from physical_plan.research.representation import assemble
        from physical_plan.research.data import data_rows

        research = Path(__file__).resolve().parents[1]
        cases = read_json(research / "fixtures/forum_partitions.json")
        expr = cases["query"]
        graphfile = research.parent / "examples/handoff/sf1/forum_replies/fixture.tsv"
        g = Graph(((int(a), l, int(b)) for a, l, b in data_rows(graphfile, 3)))
        l = build_layout(expr)
        expected = {tuple(r) for r in cases["expected_projected_rows"]}
        self.assertEqual(expected, logical_result(l, g))
        for name, ops in cases["plans"].items():
            p = assemble(l, ops)
            self.assertEqual(physical_result(l, p, g), expected, name)
            wire = make_task(l, p)["native"]
            self.assertEqual(wire["kind"], "crpq", name)
            golden = research / "fixtures/forum_planir" / (name + ".tsv")
            self.assertEqual(wire["planir"], golden.read_text())
            if os.environ.get("CURPQ_HOST_CONFORMANCE"):
                run = subprocess.run(
                    [os.environ["CURPQ_HOST_CONFORMANCE"], graphfile, golden],
                    text=True,
                    capture_output=True,
                    check=True,
                )
                pos = wire["columns"].index(l.output[0])
                actual = {(int(line.split()[pos]),) for line in run.stdout.splitlines()}
                self.assertEqual(actual, expected, name)

    def test_loop_cache_substitution_and_fixed_points(self):
        from physical_plan.research.representation import assemble

        l = build_layout("a/b*")
        g = Graph([(0, "a", 1), (1, "b", 2)], range(4))
        p = assemble(
            l,
            [
                {
                    "slot": 0,
                    "components": [2],
                    "entry": l.endpoints[2][0],
                    "store": True,
                },
                {"slot": 1, "components": [3], "inputs": [0], "entry": 0},
            ],
        )
        self.assertIn("plan\tloop-cache", make_task(l, p)["native"]["planir"])
        self.assertEqual(physical_result(l, p, g), logical_result(l, g))
        l = build_layout("(a/b)*")
        for stored, mode in ((True, "precomputed_body"), (False, "frontier_body")):
            p = assemble(
                l,
                [
                    {
                        "slot": 0,
                        "components": [2],
                        "entry": l.endpoints[2][0],
                        "store": stored,
                    },
                    {"slot": l.slots.index("FIX"), "inputs": [0], "components": [3]},
                ],
            )
            task = make_task(l, p)
            self.assertEqual(task["program"]["interfaces"]["closures"][0]["mode"], mode)
            self.assertEqual(physical_result(l, p, g), logical_result(l, g))
            self.assertIsNone(task["native"])

    def test_snapshot_duplicates_isolates_oracle(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "edges"
            path.write_text("1 a 2\n1 a 2\n1 a 1\n")
            v = Path(d) / "vertices"
            v.write_text("3\n")
            meta = snapshot(path, vertices=v)
            l = layout_for("a*|b", meta)
            self.assertEqual(meta["vertices"], 3)
            self.assertEqual(l.label_stats["a"]["edge_count"], 2)
            self.assertIsNone(l.label_stats["b"]["out_degree_p95"])
            self.assertEqual(oracle(l, meta)["count"], 4)
            path.write_text("1 a 2\n")
            with self.assertRaisesRegex(ValueError, "changed"):
                oracle(l, meta)

    def test_archived_real_wcoj_trace(self):
        root = Path(__file__).resolve().parents[3]
        case = "fixture-cut-at-member"
        raw = read_json(
            root
            / "physical_plan/examples/handoff/sf1/forum_replies/cut-at-member.request.json"
        )["planir"]
        lines = raw.splitlines()
        normalized = (
            "\n".join(
                [x for x in lines if not x.startswith("materialize")]
                + sorted(x for x in lines if x.startswith("materialize"))
            )
            + "\n"
        )
        log = (
            root / "evidence/curpq-handoff-20261201/forum-replies" / case / "stderr.log"
        ).read_text()
        native = dict(kind="crpq", format="curpq-native-request-v1", planir=normalized)
        self.assertTrue(trace_matches(native, log))
        self.assertFalse(
            trace_matches(
                native, log.replace("variable_order=x,u", "variable_order=u,x")
            )
        )
        self.assertFalse(
            trace_matches(native, log.replace("wave_kind=0", "wave_kind=1"))
        )
        self.assertFalse(
            trace_matches(
                native, log.replace("relations=M:out,K:in", "relations=M:out,K:out")
            )
        )

    def test_correlated_projection_take_actual_output_order(self):
        with tempfile.TemporaryDirectory() as d:
            l = build_layout("Q(z,x)=a(x,y) AND b(y,z)")
            n = make_task(l, canonical_plan(l, order=[1, 2, 0]))["native"]
            f = Path(d) / "stdout"
            f.write_text("2 3 1\n4 3 1\nmetric,value\nresult_rows,2\n")
            ans, _, _ = _answer(n, l, f, "", Path(d) / "d", float("inf"))
            from physical_plan.research.data import rows_digest

            self.assertEqual(ans, rows_digest([(3, 1)]))

    @unittest.skipUnless(
        os.environ.get("CURPQ_HOST_CONFORMANCE"),
        "set CURPQ_HOST_CONFORMANCE to a compiled host oracle",
    )
    def test_real_native_core(self):
        exe = os.environ["CURPQ_HOST_CONFORMANCE"]
        rng = random.Random(92)
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            edges = [
                (rng.randrange(5), label, rng.randrange(5))
                for label in "abcdepqrfg"
                for _ in range(7)
            ]
            g = Graph(edges)
            graph = d / "graph"
            graph.write_text("".join(f"{s}\t{l}\t{t}\n" for s, l, t in edges))
            seen = set()
            for q in QUERIES[:9]:
                l = build_layout(q)
                expected = logical_result(l, g)
                seeds = [None, *range(16)]
                for seed in seeds:
                    try:
                        p = propose(l, seed) if seed is not None else canonical_plan(l)
                    except ValueError:
                        continue
                    wire = make_task(l, p)["native"]
                    if not wire or "planir" not in wire or wire["planir"] in seen:
                        continue
                    seen.add(wire["planir"])
                    planfile = d / "plan.tsv"
                    planfile.write_text(wire["planir"])
                    run = subprocess.run(
                        [exe, graph, planfile], text=True, capture_output=True
                    )
                    self.assertEqual(run.returncode, 0, (wire, run.stderr))
                    self.assertEqual(run.stderr.strip(), _fnv(wire["planir"]))
                    positions = [wire["columns"].index(v) for v in l.output]
                    rows = [line.split() for line in run.stdout.splitlines()]
                    actual = {tuple(int(row[i]) for i in positions) for row in rows}
                    self.assertEqual(actual, expected, (q, wire))
            self.assertGreater(len(seen), 25)
