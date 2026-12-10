"""Historical P0-v3 experiment replay using its archived compiler.

For current cuRPQ plans use physical_plan.research search --pilot-executable.
"""
import argparse
import copy
import hashlib
import importlib.util
import json
import re
from functools import lru_cache
from pathlib import Path
import sys
import time

import torch

from .backend import fingerprint, make_task
from .data import write_json
from .representation import build_layout, HardPlan, canonical_plan
from .search import optimize
from .train import load_checkpoint


@lru_cache(maxsize=None)
def regex_structure(text):
    labels = []

    def atom(match):
        labels.append(match.group()[1:-1])
        return "l" + str(len(labels) - 1)

    expression = re.sub(r"\[[^\]]+\]", atom, text)
    tokens = re.findall(r"l[0-9]+|[()|*+?]", expression)
    terms = []
    for index, token in enumerate(tokens):
        if (
            index
            and (
                tokens[index - 1].startswith("l")
                or tokens[index - 1] in (")", "*", "+", "?")
            )
            and (token.startswith("l") or token == "(")
        ):
            terms.append("/")
        terms.append(token)
    layout = build_layout("".join(terms))

    def node(i):
        kind = layout.kinds[i]
        if kind == "LABEL":
            return [kind, labels[int(layout.labels[i][1:])]]
        children = [node(j) for j in layout.children[i]]
        if kind in ("CONCAT", "ALT"):
            children = [
                x
                for child in children
                for x in (child[1:] if child[0] == kind else [child])
            ]
        return [kind, *children]

    return node(layout.roots[0])


def signature(wire):
    """Normalize physical slot numbers; retain directions, dependencies and binding order."""
    lines = [line.split() for line in wire.splitlines()]
    ids = {line[1]: str(i) for i, line in enumerate(lines) if line[0] != "OUTPUT"}
    result = []
    for fields in lines:
        f = fields[:]
        kind = f[0]
        f[1] = ids[f[1]]
        if kind == "WALK" and f[2] != "-1":
            f[2] = ids[f[2]]
        elif kind == "FIX":
            f[2] = ids[f[2]]
        elif kind == "UNION":
            for pos in range(7, len(f), 3):
                f[pos] = ids[f[pos]]
        elif kind == "JOIN":
            nv = int(f[2])
            nd = int(f[3 + nv])
            ni = int(f[4 + nv])
            pos = 6 + nv + nd * 3
            for j in range(ni):
                f[pos + 3 * j] = ids[f[pos + 3 * j]]
        result.append(
            [regex_structure(token) if "[" in token else token for token in f]
        )
    return fingerprint(result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--checkpoint", type=Path, required=True)
    parser.add_argument("--environment", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument(
        "--queries", nargs="+", help="explicit subset of published query IDs"
    )
    args = parser.parse_args()
    torch.set_num_threads(1)
    root = args.release.resolve()
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    spec = importlib.util.spec_from_file_location(
        "pilot_contracts", root / "code/p0_contracts.py"
    )
    backend = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(backend)
    release = json.loads((root / "release.json").read_text())
    model = load_checkpoint(args.checkpoint)
    before = {k: v.clone() for k, v in model.state_dict().items()}
    raw_checkpoint = torch.load(args.checkpoint, weights_only=True)
    provenance = model.checkpoint_metadata
    envdoc = json.loads(args.environment.read_text())
    environment = envdoc["environment"]
    queries = json.loads((root / "queries.json").read_text())["queries"]
    indexed = json.loads((root / "plans.json").read_text())
    selected_queries = ["R6", "C3", "C5"] + [
        q["id"] for q in queries if q["id"] not in ("R6", "C3", "C5")
    ]
    if args.queries:
        if len(set(args.queries)) != len(args.queries) or set(args.queries) - {
            q["id"] for q in queries
        }:
            parser.error("query subset contains duplicates or unknown queries")
        selected_queries = args.queries
    config = dict(
        release_sha256=hashlib.sha256((root / "release.json").read_bytes()).hexdigest(),
        checkpoint_sha256=hashlib.sha256(args.checkpoint.read_bytes()).hexdigest(),
        checkpoint=str(args.checkpoint.resolve()),
        release=str(root),
        steps=60,
        restarts=2,
        seeds=[41, 43, 47],
        decode_every=10,
        lr=0.03,
        theta_frozen=True,
        environment=envdoc,
        initial_plan="canonical_plan forward",
        queries=selected_queries,
        timing_protocol=release["protocol"],
        capability_sha256=hashlib.sha256(
            (root / "code/p0_contracts.py").read_bytes()
        ).hexdigest(),
        development_families=provenance["development_families"],
        gradient_train_run_ids=raw_checkpoint["train_runs"],
        checkpoint_selection_run_ids=raw_checkpoint["validation_runs"],
        source_hashes={
            name: hashlib.sha256(
                (Path(__file__).parent / name).read_bytes()
            ).hexdigest()
            for name in (
                "online_pilot.py",
                "search.py",
                "search_constraints.py",
                "model.py",
                "representation.py",
            )
        },
    )
    write_json(out / "config.json", config)
    checkpoint_train = set(raw_checkpoint["train_runs"])
    checkpoint_valid = set(raw_checkpoint["validation_runs"])
    run_index = [
        json.loads(x) for x in (root / "run-index.jsonl").read_text().splitlines()
    ]
    train_signatures = {
        signature((root / p["folder"] / "program.tsv").read_text())
        for p in indexed
        if any(
            r["expected_signature"] == p["signature"]
            and r["run_id"] in checkpoint_train
            for r in run_index
        )
    }
    results = []
    tasks = []
    for qid in selected_queries:
        pool = [p for p in indexed if p["query"] == qid and not p["matrix_gap"]]
        base = json.loads((root / pool[0]["folder"] / "task.json").read_text())
        # Only query/layout and backend checker enter optimization. Pool timings are not loaded.
        layout = build_layout(
            base["layout"]["source"],
            slots=base["layout"]["slots"],
            label_stats=base["layout"]["label_stats"],
        )
        known = {
            signature((root / p["folder"] / "program.tsv").read_text()) for p in pool
        }
        canonical = canonical_plan(layout)

        def accept(l, p):
            backend.compile_program(l, make_task(l, p)["program"])
            return True

        try:
            initial_sig = signature(
                backend.compile_program(layout, make_task(layout, canonical)["program"])
            )
        except ValueError:
            initial_sig = None
        for seed in config["seeds"]:
            dest = out / qid / str(seed)
            dest.mkdir(parents=True)
            attempted = []

            def capability(l, p):
                try:
                    return accept(l, p)
                except ValueError as exc:
                    attempted.append(dict(plan=p.to_dict(), reason=str(exc)))
                    raise

            t0 = time.monotonic()
            try:
                result = optimize(
                    model,
                    layout,
                    environment,
                    steps=config["steps"],
                    restarts=config["restarts"],
                    seed=seed,
                    decode_every=config["decode_every"],
                    learning_rate=config["lr"],
                    time_limit_s=45,
                    accept=capability,
                )
                plan = HardPlan.from_dict(result["plan"])
                task = make_task(layout, plan)
                wire = backend.compile_program(layout, task["program"])
                sig = signature(wire)
                write_json(dest / "search.json", result)
                write_json(dest / "task.json", task)
                (dest / "program.tsv").write_text(wire)
                row = dict(
                    query=qid,
                    seed=seed,
                    status="generated",
                    planning_s=result["planning_s"],
                    predicted_s=model.time_to_seconds(result["prediction"]["log_time"]),
                    signature=sig,
                    origin=result["origin"],
                    initial=sig == initial_sig,
                    seen_query_pool=sig in known,
                    seen_training=sig in train_signatures,
                    gradient_training=qid not in ("C3", "C5", "R6", "G2", "G5"),
                    checkpoint_selection=qid in ("C3", "C5", "R6", "G2", "G5"),
                    iterations=result["iterations"],
                    rejections=result["rejected"],
                )
                tasks.append(
                    dict(
                        query=qid,
                        name="search-" + str(seed),
                        file=str((dest / "program.tsv").relative_to(out)),
                        signature=sig,
                    )
                )
            except Exception as exc:
                row = dict(
                    query=qid,
                    seed=seed,
                    status="search_failed",
                    reason=str(exc),
                    planning_s=time.monotonic() - t0,
                )
            write_json(dest / "rejected.json", attempted)
            write_json(dest / "result.json", row)
            results.append(row)
            print(qid, seed, row["status"], row.get("origin"), flush=True)
        # Frozen published baselines are replayed, never used to choose the generated plan.
        for p in pool:
            dest = out / qid / ("control-" + p["name"])
            dest.mkdir()
            wire = (root / p["folder"] / "program.tsv").read_text()
            (dest / "program.tsv").write_text(wire)
            tasks.append(
                dict(
                    query=qid,
                    name="control-" + p["name"],
                    file=str((dest / "program.tsv").relative_to(out)),
                    signature=signature(wire),
                )
            )
        expected = root / "queries" / qid / "expected-dense.tsv"
        (out / qid / "expected.tsv").write_bytes(expected.read_bytes())
    if any(not torch.equal(v, before[k]) for k, v in model.state_dict().items()):
        raise ValueError("theta changed")
    write_json(out / "search-results.json", results)
    write_json(out / "gpu-tasks.json", tasks)
    (out / "graph.tsv").write_bytes((root / "graph/graph.tsv").read_bytes())
    print("complete", len(results), "searches", flush=True)


if __name__ == "__main__":
    main()
