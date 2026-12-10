"""Build portable, independently checked inputs for cuRPQ interface acceptance."""
import argparse
from pathlib import Path

from physical_plan.optimizer.reference import Graph
from .backend import make_task, reload_task
from .data import layout_for, oracle, rows_digest, snapshot, write_json, write_planir
from .representation import assemble, canonical_plan
from .representation_reference import logical_result, physical_result

EDGES = (
    (1, "a", 2),
    (1, "a", 3),
    (7, "a", 8),
    (2, "b", 4),
    (3, "b", 6),
    (8, "b", 5),
    (4, "c", 1),
    (5, "c", 1),
    (6, "c", 7),
    (4, "d", 9),
    (5, "d", 10),
    (6, "d", 11),
    (4, "a", 12),
    (12, "b", 13),
)


def cases(meta, graph):
    query = "Q(x,w)=a(x,y) AND b(y,z) AND c(z,x) AND d(z,w)"
    l = layout_for(query, meta)
    yield "native-wcoj", l, canonical_plan(l), {(1, 9)}
    ports = {v["value"]: i for i, v in enumerate(l.ports)}
    join = l.slots.index("JOIN")
    plan = assemble(
        l,
        [
            dict(
                slot=join,
                components=l.roots[:2],
                order=[ports[k] for k in ("x", "y", "z")],
            ),
            dict(slot=0, components=[l.roots[2]], inputs=[join], entry=ports["z"]),
            dict(slot=1, components=[l.roots[3]], inputs=[0], entry=ports["z"]),
        ],
    )
    yield "join-verify-extend", l, plan, {(1, 9)}

    l = layout_for("Q(x,y,z)=a(x,y) AND b(y,z)", meta)
    plan = assemble(l, [dict(slot=0, components=l.roots, entry=l.endpoints[0][0])])
    yield "fused-witness", l, plan, {(1, 2, 4), (1, 3, 6), (7, 8, 5), (4, 12, 13)}

    l = layout_for("(a/b)*", meta)
    star = l.roots[0]
    (body,) = l.children[star]
    result = {(v, v) for v in graph.vertices} | {
        (1, 4),
        (1, 6),
        (7, 5),
        (4, 13),
        (1, 13),
    }
    for name, store in (("closure-frontier", False), ("closure-materialized", True)):
        plan = assemble(
            l,
            [
                dict(
                    slot=0, components=[body], entry=l.endpoints[body][0], store=store
                ),
                dict(slot=l.slots.index("FIX"), inputs=[0], components=[star]),
            ],
        )
        yield name, l, plan, result


def produce(directory):
    """Create task.json and independent answers, including a native positive control."""
    dest = Path(directory)
    dest.mkdir(parents=True, exist_ok=False)
    graphfile = dest / "graph.tsv"
    graphfile.write_text("".join(f"{a}\t{label}\t{b}\n" for a, label, b in EDGES))
    g = Graph(EDGES)
    meta = snapshot(graphfile)
    write_json(dest / "snapshot.json", meta)
    manifest = []
    for name, layout, plan, expected in cases(meta, g):
        task = make_task(layout, plan)
        reload_task(task)
        if expected != logical_result(layout, g) or expected != physical_result(
            layout, plan, g
        ):
            raise ValueError(f"hand-computed answer disagrees with oracle in {name}")
        truth = oracle(layout, meta)
        digest = rows_digest(sorted(expected))
        if (truth["count"], truth["sha256"]) != (digest["count"], digest["sha256"]):
            raise ValueError(f"on-disk oracle disagrees in {name}")
        case = dest / name
        write_json(case / "task.json", task)
        write_json(case / "oracle.json", truth)
        (case / "expected.tsv").write_text(
            "".join("\t".join(map(str, row)) + "\n" for row in sorted(expected))
        )
        if task["native"]:
            write_planir(case / "plan.tsv", task["native"])
        manifest.append(
            dict(
                case=name,
                plan_id=task["plan_id"],
                count=len(expected),
                native=bool(task["native"]),
                requires=task.get("unsupported"),
            )
        )
    write_json(dest / "cases.json", manifest)
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="new output directory")
    for entry in produce(parser.parse_args().directory):
        print(
            entry["case"],
            entry["count"],
            "native" if entry["native"] else entry["requires"],
            sep="\t",
        )
