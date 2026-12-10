import unittest

from physical_plan import decode_plan
from physical_plan.tests.test_decoder import QUERY, paper_plan, walk
from query_representation import compile_query


def one_walk(query, output):
    x = compile_query(query, numeric=True)
    heads = walk(output)
    m = [[1,0,0,0,0,0] for _ in x["node_features"]] + [[0,1,0,0,0,0]]
    return decode_plan(x, m, {"slots":{"0":{k:[1] for k in heads}}, "edges":[]},
                       {"slots":{"0":{k:[v] for k,v in heads.items()}}, "edges":[]})


class SemanticsTests(unittest.TestCase):
    def test_join_projection(self):
        # H(0,1), d(0,2), e(1,3): dropping d.y admits a false (0,3).
        h, d, e = {(0,1)}, {(0,2)}, {(1,3)}
        self.assertFalse(h & d)
        self.assertEqual({(x,z) for x,y in h for u,_ in d for v,z in e if x==u and y==v}, {(0,3)})
        m,p,c = paper_plan("fused")
        c["slots"]["6"]["output"] = [[0]]
        next(e for e in c["edges"] if e["target_port"]=="d")["mapping"] = [[0,0]]
        with self.assertRaises(ValueError):
            decode_plan(QUERY,m,p,c)

    def test_iteration(self):
        for target, changes in (("right", {"mapping":[[5,3],[3,5]]}),
                                ("body", {"request":[3],"response":[],"carry":[]})):
            m,p,c = paper_plan("split")
            next(e for e in c["edges"] if e["target_port"]==target).update(changes)
            with self.assertRaises(ValueError):
                decode_plan(QUERY,m,p,c)

    def test_walk(self):
        with self.assertRaises(ValueError):
            one_walk("Q(x,z)=a(x,y) AND b(w,z)", [0,3])
        one_walk("Q(x)=Person(x)", [0])
        one_walk("Q(x)=a(x,y) AND x!=42", [0,1])

    def test_protocols(self):
        for field in ("kind","source_port","completion","seed","implementation"):
            m,p,c = paper_plan("fused")
            if field == "seed":
                c["slots"]["0"]["seed"] = ["unknown"]
            elif field == "implementation":
                c["slots"]["8"][field] = ["candidate_verify"]
            else:
                c["edges"][0][field] = "unknown"
            with self.assertRaises(ValueError):
                decode_plan(QUERY,m,p,c)

    def test_external_query(self):
        q = compile_query(QUERY,numeric=True)
        q["output_order"] = [999]
        with self.assertRaises(ValueError):
            decode_plan(q,*paper_plan("fused"))

    def test_reverse_iteration(self):
        m,p,c = paper_plan("split")
        c["slots"]["4"]["direction"] = ["reverse"]
        p["slots"]["4"]["direction"] = [1]
        edge = next(e for e in c["edges"] if e["target_port"] == "body")
        edge.update(request=[1,5], response=[1,3], carry=[1], body_key=5)
        self.assertEqual(decode_plan(QUERY,m,p,c)["root"], 8)

    def test_branch_and_frontier_on_tiny_graph(self):
        # Interpret the chosen branch mapping and one round of the FIX call
        # on a graph with a single c edge p->q and no a/b edges.
        m,p,c = paper_plan("split")
        plan = decode_plan(QUERY,m,p,c)
        branch = next(e for e in plan["channels"] if e["target_port"] == "right")
        body = next(e for e in plan["channels"] if e["target_port"] == "body")
        ports = (plan["query_input"]["port_columns"])
        u, v = [next(i for i,col in enumerate(ports) if str(col["value"]).startswith(prefix))
                for prefix in ("iteration_start", "iteration_end")]
        row = {u:"p", v:"q"}
        mapped = {target: row[source] for source,target in branch["mapping"]}
        request = dict(zip(body["request"], ["p","p"]))
        self.assertEqual(request[body["body_key"]], mapped[u])
        response = {k:request[k] if k in body["carry"] else mapped[k] for k in body["response"]}
        self.assertEqual(tuple(response.values()), ("p","q"))
        self.assertNotEqual((mapped[v],mapped[u]), ("p","q"))

    def test_input_schema(self):
        for field, value in (("node_features", []), ("comparison_order", []),
                             ("port_matrix", [[0]]), ("child_positions", [])):
            q = compile_query(QUERY,numeric=True)
            q[field] = value
            with self.subTest(field=field), self.assertRaises(ValueError):
                decode_plan(q,*paper_plan("fused"))
