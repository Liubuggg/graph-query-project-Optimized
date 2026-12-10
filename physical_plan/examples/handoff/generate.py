"""Rebuild the two interface fixtures from deterministic discrete selections."""
import json
from pathlib import Path

from physical_plan.handoff import export_plan
from physical_plan.optimizer.planning import Construction, QueryTree, assemble_bundle
from physical_plan.semantics import endpoints
from query_representation import compile_query

HERE = Path(__file__).resolve().parent


def selected(source, name):
    tree = QueryTree(compile_query(source, numeric=True))
    build = Construction(tree, None, True, False, False)
    out = len(tree.kind) - 1
    body = tree.children[out][0]
    if name == "q9":
        walk = build.path(body)
        left, right = tree.children[body]
        build.slots[walk][2].update(segments=[left, right], start_segment=0, reuse=[False, True])
        build.slots[walk][1].append(out)
    else:
        closure, d, e, predicate = tree.children[body]
        union, = tree.children[closure]
        concat, c = tree.children[union]
        uv = endpoints(tree.q, union)
        # Cache the complete a/b relation once, across closure requests.
        cached = build.materialize(build.path(concat))
        branch = build.path(c)
        branches = build.slot("UNION", [union], uv)
        build.link(cached, branches, "prefix")
        build.link(branch, branches, "alternative")
        xy = endpoints(tree.q, closure)
        fix = build.slot("FIX", [closure], xy, direction="forward", seed="all")
        build.link(branches, fix, "body", kind="correlated_body_call",
                   request=[xy[0], uv[0]], response=[xy[0], uv[1]], carry=[xy[0]], body_key=uv[0])
        inputs = [fix, build.path(d), build.path(e)]
        x, y = xy
        z = endpoints(tree.q, e)[1]
        join = build.slot("JOIN", [predicate, body, out], [y, x, z],
                          implementation="wcoj", variable_order=[y, x, z])
        for p, port in zip(inputs, ("H", "d", "e")):
            build.link(p, join, port)
    bundle = assemble_bundle(tree, build.slots, build.edges)
    return dict(bundle, source=source, query_id=name)


def save(file, value):
    file.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8")


def generate():
    for name, source in (
        ("q9", "c/a*/b*"),
        ("crpq", "H=((a/b)|c)* Q(x,z)=H(x,y) AND d(x,y) AND e(y,z) AND x≠z OUTPUT DISTINCT x,z"),
    ):
        bundle = selected(source, name)
        save(HERE / f"{name}.matrix.json", bundle)
        save(HERE / f"{name}.plan.json", export_plan(bundle, source=source, query_id=name))


if __name__ == "__main__":
    generate()
