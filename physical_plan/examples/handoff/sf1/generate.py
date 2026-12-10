"""Generate same-query SF1 plans from explicit discrete choices."""
import json
from pathlib import Path

from physical_plan.examples.handoff.generate import save
from physical_plan.handoff import export_plan
from physical_plan.optimizer.planning import Construction, QueryTree, assemble_bundle
from query_representation import compile_query

HERE = Path(__file__).resolve().parent
Q4 = "likes/replyOf/hasCreator/isLocatedIn"
CQ1 = ("Q(post,person2,comment,person1)=replyOf(comment,post) AND "
       "hasCreator(comment,person1) AND hasCreator(post,person2) AND "
       "knows*(person1,person2) AND Post(post) AND Person(person2) AND "
       "Comment(comment) AND Person(person1)")


def make(name, variant):
    source = Q4 if name == "SF1-Q4" else CQ1
    tree = QueryTree(compile_query(source, numeric=True))
    b = Construction(tree, None, True, False, False)
    out = len(tree.kind) - 1
    body, = tree.children[out]
    if name == "SF1-Q4":
        walk = b.path(body)
        attrs = b.slots[walk][2]
        if variant == "segmented":
            prefix, last = tree.children[body]
            first, middle = tree.children[prefix]
            attrs.update(segments=[first, middle, last], start_segment=0, reuse=[False]*3)
        else:
            attrs["direction"] = variant
        b.slots[walk][1].append(out)
    else:
        atoms = tree.children[body]
        paths = [b.path(i) for i in atoms[:4]]
        # Apply unary label constraints while the corresponding variables are live.
        for predicate in atoms[4:]:
            subject = tree.q["port_matrix"][predicate].index(5)
            owner = next(j for j in paths if subject in b.slots[j][2]["output"])
            b.slots[owner][1].append(predicate)
        cols = tree.q["output_order"]
        bound = variant == "verify"
        inputs = paths[:3] if bound else paths
        mats = [b.materialize(j) for j in inputs]
        order = cols if variant != "comment-first" else [cols[i] for i in (2,0,3,1)]
        join = b.slot("JOIN", [], cols, implementation="wcoj", variable_order=order)
        for j in mats:
            b.link(j, join, str(j))
        root = join
        if bound:
            root = paths[-1]
            cfg = b.slots[root][2]
            cfg.update(required=cfg["output"], output=cols, seed="upstream", access="verify_pair")
            b.link(join, root, "bindings")
        b.slots[root][1].extend([body,out])
    bundle = assemble_bundle(tree, b.slots, b.edges)
    return export_plan(bundle, source=source, query_id=name,
                       result_mode="count_projected_distinct" if name=="SF1-Q4" else "count_full_bindings")


def generate():
    manifest = json.loads((HERE.parents[3] / "evidence/curpq-handoff-20261201/frozen-manifest.json").read_text())
    runs = []
    for name, variants in (("SF1-Q4", ("reverse","forward","segmented")),
                           ("SF1-CQ1", ("native-order","comment-first","verify"))):
        base = next(c for c in manifest["cases"] if c["id"] == name)
        runs.append(dict(native_baseline=base, plans=[]))
        for variant in variants:
            plan = make(name, variant)
            filename = f"{name}-{variant}.plan.json"
            save(HERE / filename, plan)
            runs[-1]["plans"].append(dict(file=filename, plan_id=plan["plan_id"]))
    save(HERE / "runs.json", runs)


if __name__ == "__main__":
    generate()
