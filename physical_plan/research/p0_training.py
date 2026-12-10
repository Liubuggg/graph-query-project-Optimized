"""Audited P0-v2 development training using the unchanged three-matrix estimator."""
import argparse
from collections import Counter, defaultdict
import copy
import csv
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import statistics
import subprocess
import sys

import torch

from .backend import fingerprint, reload_task
from .data import write_json, template_signature
from .model import CostEstimator
from .representation import build_layout
from .search import optimize
from .train import (
    TrainingExample,
    LossWeights,
    batch_loss,
    fit,
    load_checkpoint,
    evaluate,
    MODEL_VERSION,
)
from .representation import VERSION


def load_release(root):
    manifest = json.loads((root / "release.json").read_text())
    if (
        manifest["schema"]
        not in ("so6m-P0-contracts-v2", "so6m-P0-base-and-targeted-reassembly-v3")
        or manifest["protocol"] != "p0-contract-output-ready-v1"
    ):
        raise ValueError("unsupported P0 release or clock")
    for name, digest in manifest["files"].items():
        path = (root / name).resolve()
        if (
            not path.is_relative_to(root.resolve())
            or hashlib.sha256(path.read_bytes()).hexdigest() != digest
        ):
            raise ValueError("release checksum mismatch " + name)
    subprocess.run(
        [
            sys.executable,
            str(root / "code/p0_contract_check.py"),
            "--release",
            str(root),
        ],
        check=True,
    )
    env = json.loads((root / "environment.json").read_text())
    plans = json.loads((root / "plans.json").read_text())
    indexed = {p["signature"]: p for p in plans}
    supervision = json.loads((root / "supervision.json").read_text())
    if manifest.get("training_rows"):
        published = [
            json.loads(x)
            for x in (root / manifest["training_rows"]).read_text().splitlines()
        ]
        indexed_rows = [
            json.loads(x)
            for x in (root / "run-index.jsonl").read_text().splitlines()
            if json.loads(x)["eligible"]
        ]
        if published != indexed_rows:
            raise ValueError("published eligible rows disagree with reviewed index")
    cache, all_runs, examples, excluded = {}, [], [], Counter()
    collisions, encodings = [], {}
    query_sources = defaultdict(set)
    for line in (root / "run-index.jsonl").read_text().splitlines():
        r = json.loads(line)
        all_runs.append(r)
        p = indexed[r["expected_signature"]]
        folder = root / p["folder"]
        if p["signature"] not in cache:
            task = json.loads((folder / "task.json").read_text())
            rebuilt = build_layout(
                task["layout"]["source"],
                slots=task["layout"]["slots"],
                label_stats=task["layout"]["label_stats"],
            )
            normalized = copy.deepcopy(task)
            for a, b in zip(task["layout"]["X"], rebuilt.X):
                if len(a) != len(b) or any(
                    not math.isclose(x, y, rel_tol=1e-14, abs_tol=1e-15)
                    for x, y in zip(a, b)
                ):
                    raise ValueError("derived feature mismatch")
            normalized["layout"]["X"] = rebuilt.X
            l, h = reload_task(normalized)
            tensors = json.loads((folder / "tensors.json").read_text())
            for name, value in dict(
                X44=task["layout"]["X"],
                M=h.M,
                U=h.U,
                S=l.S,
                Vs=l.Vs,
                Vt=l.Vt,
                scopes=l.scopes,
                ports=l.ports,
                u_rows=json.loads(json.dumps(l.u_rows)),
                slots=l.slots,
                kinds=l.kinds,
                children=l.children,
            ).items():
                if tensors[name] != json.loads(json.dumps(value)):
                    raise ValueError("tensor dictionary mismatch " + name)
            if task["plan_id"] != p["plan_id"]:
                raise ValueError("plan ID mismatch")
            key = fingerprint([task["layout"], h.M, h.U])
            if key in encodings and encodings[key] != p["signature"]:
                collisions.append(
                    dict(query=p["query"], plan=p["name"], matrix_gap=p["matrix_gap"])
                )
            encodings[key] = p["signature"]
            cache[p["signature"]] = (l, h, task)
        l, h, task = cache[p["signature"]]
        query_sources[p["query"]].add(l.source)
        wire = (folder / "program.tsv").read_text()
        run = root / "runs" / r["run_id"]
        expected = root / "queries" / r["query"] / "expected-original.tsv"
        if r["status"] == "ok":
            if (run / "rows-original.tsv").read_bytes() != expected.read_bytes() or r[
                "actual_actions"
            ] != wire.splitlines():
                raise ValueError("answer or actions differ " + r["run_id"])
            log = (run / "stderr.log").read_text()
            if not all(
                q["observed"] and q["expected"] in log for q in r["operation_proof"]
            ):
                raise ValueError("operator evidence mismatch")
        if r["phase"] != "measure":
            excluded[r["phase"]] += 1
            continue
        if p["matrix_gap"]:
            excluded["external_seed_not_encoded"] += 1
            continue
        if not r["eligible"]:
            excluded["ineligible_" + r["status"]] += 1
            continue
        if not (
            r["eligible"]
            and r["time_valid"]
            and r["status"] == "ok"
            and r["signature_verified"]
            and r["full_answer_verified"]
            and r["protocol"] == manifest["protocol"]
            and r["graph_id"] == manifest["files"]["graph/graph.tsv"]
            and r["actual_signature"] == p["signature"]
            and r["initial_subtracted"] is False
        ):
            raise ValueError("ineligible formal record")
        ms = r["exec_ms_excl_initial_lgf"]
        if not math.isfinite(ms) or ms <= 0 or ms != r["query_raw_ms"]:
            raise ValueError("invalid ready-to-output clock")
        environment = dict(free_gib=r["free_gib"])
        if r.get("utilization") is not None:
            if not 0 <= r["utilization"] <= 1 or not r.get("utilization_window"):
                raise ValueError("utilization requires a measured prior window")
            window = r["utilization_window"]
            if (
                window["samples"] < 2
                or window["end_ns"] > r["resource_timestamp_ns"]
                or window["start_ns"] >= window["end_ns"]
            ):
                raise ValueError("utilization window is not a preceding observation")
            environment["utilization"] = r["utilization"]
        log = (run / "stderr.log").read_text()
        import re

        clock = re.search(r"TIME .*exec_ms=([0-9.]+)", log)
        ready = re.search(r"READY free_bytes=([0-9]+)", log)
        if (
            not clock
            or float(clock[1]) != ms
            or not ready
            or int(ready[1]) / 2**30 != r["free_gib"]
        ):
            raise ValueError("native clock/READY mismatch")
        group = fingerprint(
            [
                r["graph_id"],
                r["query"],
                env["binary_sha256"],
                r["protocol"],
                r["deadline_s"],
                "collect",
            ]
        )
        ex = TrainingExample(
            l,
            h.M,
            h.U,
            environment,
            r["deadline_s"],
            "ok",
            ms / 1000,
            group=group,
            plan_id=p["signature"],
            split_key=r["query"],
            run_id=r["run_id"],
            protocol_id=fingerprint([env["binary_sha256"], r["protocol"], "collect"]),
            result_mode="collect",
        )
        examples.append((r, p, ex))
    if len(examples) != supervision["training_time_valid"]:
        raise ValueError("unexpected eligible sample count")
    return manifest, env, all_runs, examples, collisions, dict(excluded)


def main():
    a = argparse.ArgumentParser(description=__doc__)
    a.add_argument("--release", type=Path, required=True)
    a.add_argument("--out", type=Path, required=True)
    a.add_argument("--epochs", type=int, default=120)
    args = a.parse_args()
    torch.set_num_threads(1)
    torch.manual_seed(41)
    out = args.out
    out.mkdir(parents=True, exist_ok=False)
    manifest, env, raw, rows, collisions, excluded = load_release(args.release)
    groups = defaultdict(list)
    for r, p, ex in rows:
        groups[p["signature"]].append((r, p, ex))
    # Median time and median pre-execution memory are drawn from the same plan's three runs.
    aggregated = []
    for sig, items in groups.items():
        ex = copy.copy(items[0][2])
        ex.time_s = statistics.median(x[2].time_s for x in items)
        ex.environment = {
            "free_gib": statistics.median(x[2].environment["free_gib"] for x in items)
        }
        known = [
            x[2].environment.get("utilization")
            for x in items
            if "utilization" in x[2].environment
        ]
        if len(known) == len(items):
            ex.environment["utilization"] = statistics.median(known)
        ex.run_id = "median-" + sig
        aggregated.append(ex)
    query_of = {ex.plan_id: p["query"] for r, p, ex in rows}
    plan_of = {ex.plan_id: p["name"] for r, p, ex in rows}
    summary = {}
    for q in sorted(set(query_of.values())):
        qs = [ex for ex in aggregated if query_of[ex.plan_id] == q]
        summary[q] = dict(
            plans=len(qs),
            runs=sum(query_of[e.plan_id] == q for _, _, e in rows),
            templates=sorted({template_signature(e.layout) for e in qs}),
        )
    audit = dict(
        release_sha256=hashlib.sha256(
            (args.release / "release.json").read_bytes()
        ).hexdigest(),
        protocol=manifest["protocol"],
        raw_runs=len(raw),
        eligible_runs=len(rows),
        median_plan_records=len(aggregated),
        excluded=excluded,
        heads=dict(
            log_time=len(rows),
            finish_logit=len(rows),
            log_memory=0,
            log_materialization=0,
        ),
        median_heads=dict(
            log_time=len(aggregated),
            finish_logit=len(aggregated),
            log_memory=0,
            log_materialization=0,
        ),
        queries=summary,
        encoding_collisions=collisions,
        limitations=[
            "all records development_pilot",
            "completion labels all positive; whole-process deadline",
            "label statistics absent in published X",
            "R2/R5 rewritten layouts differ from whole-atom layout",
            "shared GPU load; budget/allocator peak/materialization payload unmeasured",
        ],
        worked_sample=dict(
            run_id=rows[0][0]["run_id"],
            raw_ms=rows[0][0]["exec_ms_excl_initial_lgf"],
            time_s=rows[0][2].time_s,
            environment=rows[0][2].environment,
            initial_subtracted=False,
        ),
    )
    write_json(out / "data_audit.json", audit)
    print("audit", len(rows), "runs", len(aggregated), "plans", flush=True)
    # Full-development fitting is explicit and is never reported as held-out evaluation.
    model = CostEstimator()
    model.supervised_heads = {"log_time", "finish_logit"}
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001, weight_decay=0.0001)
    weights = LossWeights()
    history = []
    for epoch in range(args.epochs):
        model.train()
        terms_log = defaultdict(list)
        for q in sorted(summary):
            batch = [e for _, _, e in rows if query_of[e.plan_id] == q]
            optimizer.zero_grad(set_to_none=True)
            loss, terms = batch_loss(
                batch,
                [model(e.layout, e.M, e.U, e.environment, e.deadline_s) for e in batch],
                weights,
            )
            loss.backward()
            torch.nn.utils.clip_grad_norm_(
                model.parameters(), 1, error_if_nonfinite=True
            )
            optimizer.step()
            for k, v in terms.items():
                terms_log[k].append(v.item())
        history.append(
            dict(
                epoch=epoch + 1,
                loss={k: statistics.mean(v) for k, v in terms_log.items()},
            )
        )
        if (epoch + 1) % 20 == 0:
            print("fit epoch", epoch + 1, history[-1]["loss"], flush=True)
    torch.save(
        dict(
            version=MODEL_VERSION,
            representation=VERSION,
            model_config=dict(auxiliary=False, film=True),
            state=model.state_dict(),
            supervised_heads=sorted(model.supervised_heads),
            metadata=dict(
                result_mode="collect",
                protocol_id=aggregated[0].protocol_id,
                development_families=sorted(summary),
                development_templates=sorted(
                    {template_signature(e.layout) for e in aggregated}
                ),
                release_sha256=audit["release_sha256"],
                purpose="all-development fitting only",
            ),
            training_config=dict(
                seed=41,
                epochs=args.epochs,
                lr=0.001,
                weight_decay=0.0001,
                median_per_plan=False,
            ),
        ),
        out / "development-fit.pt",
    )
    write_json(out / "fit_history.json", history)
    frozen = load_checkpoint(out / "development-fit.pt")
    table = []
    for ex in aggregated:
        with torch.no_grad():
            pred = frozen(ex.layout, ex.M, ex.U, ex.environment, ex.deadline_s)
            direct = model.eval()(ex.layout, ex.M, ex.U, ex.environment, ex.deadline_s)
        if not torch.equal(pred["log_time"], direct["log_time"]):
            raise ValueError("checkpoint reload differs")
        measured = [e.time_s for _, _, e in rows if e.plan_id == ex.plan_id]
        table.append(
            dict(
                query=query_of[ex.plan_id],
                plan=plan_of[ex.plan_id],
                signature=ex.plan_id,
                measured_s=ex.time_s,
                min_s=min(measured),
                max_s=max(measured),
                predicted_s=frozen.time_to_seconds(pred["log_time"].item()),
                finish_probability=pred["finish_logit"].sigmoid().item(),
            )
        )
    with (out / "predictions.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(table[0]))
        w.writeheader()
        w.writerows(table)
    metrics = evaluate(frozen, aggregated)
    metrics["scope"] = "resubstitution on all-development fit"
    metrics["constant_log_error"] = statistics.mean(
        abs(
            math.log1p(e.time_s)
            - statistics.mean(math.log1p(x.time_s) for x in aggregated)
        )
        for e in aggregated
    )
    selection = []
    for q in summary:
        candidates = [r for r in table if r["query"] == q]
        selected = min(candidates, key=lambda r: r["predicted_s"])
        default = next(
            (r for r in candidates if r["plan"] == "whole-forward"), candidates[0]
        )
        best = min(r["measured_s"] for r in candidates)
        selection.append(
            dict(
                query=q,
                selected=selected["plan"],
                ratio=selected["measured_s"] / best,
                default=default["plan"],
                default_ratio=default["measured_s"] / best,
                robust_pairs=sum(
                    x["max_s"] < y["min_s"] for x in candidates for y in candidates
                ),
            )
        )
    write_json(out / "selection.json", selection)
    write_json(out / "fit_metrics.json", metrics)
    # Query families and alpha-equivalent templates remain on one side.
    valid_q = {"C3", "C5", "R6", "G2", "G5"}
    valid_templates = {
        template_signature(e.layout)
        for e in aggregated
        if query_of[e.plan_id] in valid_q
    }
    valid = [e for e in aggregated if template_signature(e.layout) in valid_templates]
    train = [
        e for e in aggregated if template_signature(e.layout) not in valid_templates
    ]
    write_json(
        out / "split.json",
        dict(
            seed=41,
            train_runs=[e.run_id for e in train],
            validation_runs=[e.run_id for e in valid],
            train_queries=sorted({query_of[e.plan_id] for e in train}),
            validation_queries=sorted({query_of[e.plan_id] for e in valid}),
        ),
    )
    raw_train = [
        e for _, _, e in rows if template_signature(e.layout) not in valid_templates
    ]
    raw_valid = [
        e for _, _, e in rows if template_signature(e.layout) in valid_templates
    ]
    report = fit(
        raw_train,
        raw_valid,
        out / "development-split.pt",
        epochs=min(args.epochs, 60),
        seed=41,
        batch_size=4,
    )
    write_json(out / "split_training.json", report)
    split = load_checkpoint(out / "development-split.pt")
    split_table = []
    for ex in aggregated:
        with torch.no_grad():
            pred = split(ex.layout, ex.M, ex.U, ex.environment, ex.deadline_s)
        split_table.append(
            dict(
                query=query_of[ex.plan_id],
                plan=plan_of[ex.plan_id],
                split="validation" if ex in valid else "train",
                measured_s=ex.time_s,
                predicted_s=split.time_to_seconds(pred["log_time"].item()),
            )
        )
    with (out / "split_predictions.csv").open("w") as f:
        w = csv.DictWriter(f, fieldnames=list(split_table[0]))
        w.writeheader()
        w.writerows(split_table)
    ex = next(e for e in aggregated if query_of[e.plan_id] == "C5")
    before = {k: v.clone() for k, v in frozen.state_dict().items()}
    from .search_constraints import SoftSpace

    space = SoftSpace(ex.layout, seed=41)
    soft_m, soft_u = space.relaxation(0.7)
    cost = frozen(ex.layout, soft_m, soft_u, ex.environment, ex.deadline_s)["log_time"]
    gradients = torch.autograd.grad(cost, tuple(space.parameters()))
    gradient_check = dict(
        nonzero={k: int((g.abs() > 0).sum()) for k, g in zip(space.logits, gradients)},
        finite=all(bool(torch.isfinite(g).all()) for g in gradients),
        fixed_syntax_equal=bool(
            torch.equal(
                soft_m[: len(ex.layout.kinds), : len(ex.layout.kinds)],
                torch.tensor(ex.layout.S, dtype=soft_m.dtype),
            )
        ),
    )
    if not gradient_check["finite"] or not gradient_check["fixed_syntax_equal"]:
        raise ValueError("soft input gradient or fixed block failed")
    write_json(out / "gradient_check.json", gradient_check)
    result = optimize(
        frozen,
        ex.layout,
        ex.environment,
        steps=8,
        restarts=1,
        seed=41,
        time_limit_s=ex.deadline_s,
    )
    if any(not torch.equal(v, before[k]) for k, v in frozen.state_dict().items()):
        raise ValueError("search updated theta")
    write_json(out / "search_check.json", result)
    write_json(
        out / "software.json",
        dict(
            python=sys.version,
            torch=str(torch.__version__),
            training_source_sha256=hashlib.sha256(
                Path(__file__).read_bytes()
            ).hexdigest(),
            source_hashes={
                f: hashlib.sha256((Path(__file__).parent / f).read_bytes()).hexdigest()
                for f in (
                    "model.py",
                    "train.py",
                    "representation.py",
                    "search.py",
                    "search_constraints.py",
                )
            },
            config=dict(
                seed=41,
                epochs=args.epochs,
                auxiliary=0,
                ranking=0,
                device="cpu",
                threads=1,
            ),
        ),
    )
    print("complete", str(out), flush=True)


if __name__ == "__main__":
    main()
