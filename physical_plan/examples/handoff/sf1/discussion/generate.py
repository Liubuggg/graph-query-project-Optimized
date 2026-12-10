"""Generate SF1 discussion queries and controlled, one-factor native plan variants."""
from pathlib import Path

from physical_plan.examples.handoff.generate import save
from physical_plan.handoff import export_plan
from physical_plan.optimizer.curpq import lower_decoded
from physical_plan.optimizer.planning import Construction, QueryTree, assemble_bundle
from query_representation import compile_query

HERE = Path(__file__).resolve().parent
CORE = [("replyOf","comment","post"), ("hasCreator","comment","author"),
        ("hasCreator","post","owner"), ("likes","reader","post")]
SOCIAL = ("knows","reader","author")
TYPES = {"comment":"Comment","post":"Post","author":"Person","owner":"Person","reader":"Person"}
QUERIES = {
    "reply-like": CORE + [SOCIAL],
    "mutual-interest": CORE + [SOCIAL, ("likes","reader","comment")],
    "two-hop-discussion": CORE + [("(knows|(knows/knows))","reader","author"),
                                  ("likes","reader","comment"), ("knows","author","owner")],
}
ORDERS = {
    "post-first": ["post","comment","reader","author","owner"],
    "reader-first": ["reader","author","comment","post","owner"],
    "author-first": ["author","owner","reader","post","comment"],
}


def generate():
    runs = []
    for name, atoms in QUERIES.items():
        predicates = [f"{expr}({a},{b})" for expr,a,b in atoms]
        predicates += [f"{label}({v})" for v,label in TYPES.items()]
        source = "Q(" + ",".join(TYPES) + ")=" + " AND ".join(predicates)
        tree = QueryTree(compile_query(source, numeric=True))
        group = dict(query_id=name, source=source, result="count_full_bindings", cases=[])
        runs.append(group)
        labels = [f"label\t{v}\t{label}" for v,label in TYPES.items()]
        # Baseline uses the independently declared logical atoms and semantic variable names.
        native = ["variables\t"+",".join(TYPES), "order\t"+",".join(ORDERS["post-first"]), *labels]
        for i,(expr,a,b) in enumerate(atoms):
            regex = "([knows]|([knows][knows]))" if expr.startswith("(") else f"[{expr}]"
            native.append(f"atom\ta{i}\ta{i}\t{a}\t{b}\t{regex}\tforward")
        (HERE/f"{name}.query.tsv").write_text("\n".join(native)+"\n")
        group["direct_query"] = f"{name}.query.tsv"
        for variant in (*ORDERS, "reverse-social", "social-first"):
            b = Construction(tree,None,True,False,False)
            out = len(tree.kind)-1
            body, = tree.children[out]
            rows = tree.children[body]
            paths = [b.path(i) for i in rows[:len(atoms)]]
            social = paths[4]
            if variant == "reverse-social":
                b.slots[social][2]["direction"] = "reverse"
            for pred in rows[len(atoms):]:
                subject = tree.q["port_matrix"][pred].index(5)
                j = next(j for j in paths if subject in b.slots[j][2]["output"])
                b.slots[j][1].append(pred)
            if variant == "social-first":
                paths.remove(social)
                paths.insert(0,social)
            mats = [b.materialize(j) for j in paths]
            var = {p["value"]:i for i,p in enumerate(tree.q["port_columns"]) if p["kind"]=="variable"}
            order = [var[v] for v in ORDERS.get(variant,ORDERS["post-first"])]
            root = b.slot("JOIN",[out,body],tree.q["output_order"],implementation="wcoj",
                          variable_order=order)
            for j in mats:
                b.link(j,root,str(j))
            bundle = assemble_bundle(tree,b.slots,b.edges)
            plan = export_plan(bundle,source=source,query_id=name,result_mode="count_full_bindings")
            text, cols = lower_decoded(plan)
            assert set(cols)==set(plan["result"]["columns"])==set(var.values())
            text = text.replace("output\tcollect\n","output\tcount\n")
            text += "".join(f"label\tv{var[v]}\t{label}\n" for v,label in TYPES.items())
            stem = f"{name}-{variant}"
            save(HERE/f"{stem}.plan.json",plan)
            save(HERE/f"{stem}.request.json",dict(format="curpq-native-request-v1",
                                                   plan_id=plan["plan_id"],planir=text))
            group["cases"].append(dict(variant=variant,plan_id=plan["plan_id"],
                                       request=f"{stem}.request.json",sidecar=f"{stem}.plan.json"))
    save(HERE/"runs.json",runs)


if __name__ == "__main__":
    generate()
