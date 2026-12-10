import copy
import unittest

from physical_plan import decode_plan
from physical_plan.matrix import OPERATORS
from query_representation import compile_query

QUERY = "H=((a/b)|c)* Q(x,z)=H(x,y) AND d(x,y) AND e(y,z) AND x≠z"


def walk(output, *, verify=False):
    return dict(output=output, direction="forward", seed="upstream" if verify else "all",
                access="verify_pair" if verify else "enumerate", required=output if verify else [])


def channel(a, b, port, cols, kind="relation", **attrs):
    return dict(**{"from": a, "to": b}, source_port="result", target_port=port,
                kind=kind, completion="complete", mapping=[[v,v] for v in cols], **attrs)


def paper_plan(variant):
    # Public column IDs x,y,z=0,1,2. Iteration ports u,m,v=3,4,5.
    mat = dict(mode="full", keys=[])
    xy, yz, uv = [0,1], [1,2], [3,5]
    specs = {6: ("WALK", [6], walk(xy)), 7: ("WALK", [7], walk(yz)),
             8: ("JOIN", [8,9,10], dict(output=[0,1,2], implementation="wcoj",
                                         variable_order=[0,1,2]))}
    edges = [channel(7,8,"e",yz)]
    if variant == "candidate":
        specs[0] = ("WALK", list(range(6)), walk(xy, verify=True))
        specs[8][2].update(implementation="binary")
        del specs[8][2]["variable_order"]
        edges += [channel(6,0,"candidate",xy), channel(0,8,"verified",xy)]
    else:
        specs[5] = ("MAT", [], dict(**mat, output=xy))
        edges += [channel(5,8,"H",xy), channel(6,8,"d",xy)]
        if variant == "fused":
            specs[0] = ("WALK", list(range(6)), walk(xy))
            edges.append(channel(0,5,"store",xy))
        else:
            specs.update({0: ("WALK", [0,1,3], walk(uv)), 1: ("MAT", [], dict(**mat, output=uv)),
                          2: ("WALK", [2], walk(uv)), 3: ("UNION", [4], dict(output=uv)),
                          4: ("FIX", [5], dict(output=xy, seed="all"))})
            edges += [channel(0,1,"store",uv), channel(1,3,"left",uv), channel(2,3,"right",uv),
                      channel(3,4,"body",uv,"correlated_body_call",request=[0,3], response=[0,5],
                              carry=[0],body_key=3), channel(4,5,"store",xy)]
    matrix = [[0]*14 for _ in range(20)]
    catalog = {"slots":{}, "edges":edges}
    pi = {"slots":{}, "edges":[1]*len(edges)}
    for j,(op, owners, cfg) in specs.items():
        for i in owners:
            matrix[i][j] = 1
        matrix[11+j][9+OPERATORS.index(op)] = 1
        catalog["slots"][str(j)] = {key:[value] for key,value in cfg.items()}
        pi["slots"][str(j)] = {key:[1] for key in cfg}
    for e in edges:
        matrix[11+e["from"]][e["to"]] = 1
    return matrix, pi, catalog


class DecoderTests(unittest.TestCase):
    def test_three_plans(self):
        for variant, count in (("split",9), ("fused",5), ("candidate",4)):
            args = paper_plan(variant)
            plan = decode_plan(QUERY, *args)
            self.assertEqual(plan, decode_plan(compile_query(QUERY, numeric=True), *args))
            self.assertEqual(plan["projection"], [0,2])
            self.assertEqual(plan["root"], 8)
            self.assertEqual(len(plan["operators"]), count)
            self.assertEqual(plan["operators"][-1]["filters"], [8])
            self.assertEqual(plan["channels"], args[2]["edges"])

    def test_attribute_heads(self):
        m, pi, cat = paper_plan("fused")
        cat["slots"]["0"]["direction"] = ["forward","reverse"]
        pi["slots"]["0"]["direction"] = [0,1]
        self.assertEqual(decode_plan(QUERY,m,pi,cat)["operators"][0]["attributes"]["direction"], "reverse")
        for invalid in ([1,1], [0,0], [0.1,0.9]):
            pi["slots"]["0"]["direction"] = invalid
            with self.assertRaises(ValueError):
                decode_plan(QUERY,m,pi,cat)

    def test_two_ports_one_provider_and_inactive_padding(self):
        matrix, pi, catalog = paper_plan("split")
        # Both inputs are distinguishable even when the provider/consumer pair
        # and column schema are identical (set union is idempotent).
        extra = channel(1,3,"also_left",[3,5])
        catalog["edges"].append(extra)
        pi["edges"].append(1)
        plan = decode_plan(QUERY, matrix, pi, catalog)
        self.assertEqual(sum(e["from"] == 1 and e["to"] == 3 for e in plan["channels"]), 2)
        matrix, pi, catalog = paper_plan("fused")
        catalog["slots"]["1"] = {"mode":["full", "keyed"]}
        pi["slots"]["1"] = {"mode":[0,0]}
        self.assertNotIn(1, decode_plan(QUERY, matrix, pi, catalog)["dependency_order"])
        pi["slots"]["1"]["mode"][1] = 1
        with self.assertRaises(ValueError):
            decode_plan(QUERY, matrix, pi, catalog)

    def test_join_requires_both_shared_endpoints(self):
        matrix, pi, catalog = paper_plan("fused")
        edge = next(e for e in catalog["edges"] if e["target_port"] == "d")
        edge["mapping"] = [[0,0]]
        with self.assertRaisesRegex(ValueError, "shared query variable"):
            decode_plan(QUERY, matrix, pi, catalog)

    def test_corruption(self):
        original = paper_plan("split")
        for mutate in (lambda m,p,c: m[0].__setitem__(0,0),
                       lambda m,p,c: m[11].__setitem__(9,0.4),
                       lambda m,p,c: p["edges"].pop(),
                       lambda m,p,c: c["edges"][0].update(mapping=[[99,1]]),
                       lambda m,p,c: c["slots"]["8"].update(variable_order=[[1,0,1]]),
                       lambda m,p,c: c["edges"][-2].update(body_key=5)):
            args = copy.deepcopy(original)
            mutate(*args)
            with self.assertRaises(ValueError):
                decode_plan(QUERY,*args)
        with self.assertRaises(ValueError):
            decode_plan(QUERY,*original,capabilities=["WALK"])
