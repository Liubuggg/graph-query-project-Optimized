"""Paired discovery and full-workload search budget comparisons on frozen SF1."""
from collections import Counter
import importlib.util
from pathlib import Path
import sys
import time

import torch

from physical_plan.research.backend import make_task, reload_task
from physical_plan.research.representation import HardPlan
from physical_plan.research.train import load_checkpoint

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent / "sf1-training-20261209.bOFyRX"
FORMAL = BASE / "formal"
RUNS = ROOT.parent
MODELS = {
    "C": FORMAL / "C/cost.pt",
    "scale03": RUNS / "sf1-extension-queue.VYuq5h/training/C-intermediate-time-scale/cost.pt",
}
STARTS = (41, 42, 43, 44, 47, 48)
BUDGETS = {"full": (STARTS, 60), "2x60": ((41, 42), 60),
           "1x60": ((41,), 60), "1x20": ((41,), 20), "1x10": ((41,), 10)}
REPRESENTATIVE = ("20fad5bb", "6ece078e", "d5dc92b1", "faf68215", "a27e0e68")


def load_module(name, source):
    spec = importlib.util.spec_from_file_location(name, source)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def main(mode):
    torch.set_num_threads(1)
    pipeline = load_module("sf1_baseline_pipeline", FORMAL / "pipeline.py")
    experiment = load_module("physical_plan.research.batched_experiment_search", ROOT / "search.py")
    dataset = BASE / "dataset.json"
    if pipeline.digest(dataset) != pipeline.SHA:
        raise RuntimeError("SF1 dataset hash mismatch")
    rows = pipeline.read(dataset)["records"]
    queries = {}
    for row in rows:
        queries.setdefault(row["query_id"], row)
    if Counter(row["split"] for row in queries.values()) != {"train": 39, "validation": 8, "test": 8}:
        raise RuntimeError("unexpected query coverage")
    if mode == "paired":
        queries = {key: row for prefix in REPRESENTATIVE for key, row in queries.items()
                   if key.startswith(prefix)}
        if len(queries) != len(REPRESENTATIVE):
            raise RuntimeError("representative query unavailable")
        modes = {"cpu-serial": ("cpu", False), "gpu-batch": ("cuda", True)}
        budgets = {"full": BUDGETS["full"]}
    else:
        modes = {"cpu-serial": ("cpu", False)}
        budgets = BUDGETS

    known = {}
    for directory in (
        FORMAL / "gpu",
        RUNS / "sf1-night-variants.cf4xZY/gpu-evaluation/gpu",
        RUNS / "sf1-d-variants.8NVHUB/gpu-evaluation/gpu",
    ):
        for path in directory.glob("*/*/measurement.json"):
            rr = pipeline.read(path)
            known.setdefault((rr["query_id"], rr["signature"]), []).append({
                "status": rr["status"], "exec_s": rr.get("exec_s"), "path": str(path),
            })
    for name, checkpoint in MODELS.items():
        ckpt_hash = pipeline.digest(checkpoint)
        for method, (device, batched) in modes.items():
            model = load_checkpoint(checkpoint, device)
            for query, row in queries.items():
                layout, _ = reload_task(row["task"])
                env = pipeline.read(FORMAL / "search" / query / "planning-environment.json")["environment"]
                for budget, (starts, steps) in budgets.items():
                    out = ROOT / mode / name / method / budget / query
                    out.mkdir(parents=True, exist_ok=True)
                    if (out / "result.json").exists():
                        continue

                    def task_for(plan):
                        return make_task(layout, plan, "count", pilot=True)

                    if device == "cuda":
                        torch.cuda.synchronize()
                    started = time.monotonic()
                    result = experiment.optimize(
                        model, layout, env, time_limit_s=300, steps=steps, decode_every=10,
                        start_seeds=starts, batch_starts=batched, trace_hard=True,
                        accept=lambda _, plan: pipeline.compile_count(task_for(plan))[0],
                        derive_join_storage=True, explicit_plus=True,
                    )
                    if device == "cuda":
                        torch.cuda.synchronize()
                    elapsed = time.monotonic() - started
                    task = task_for(HardPlan.from_dict(result["plan"]))
                    signature, program = pipeline.compile_count(task)
                    if signature != result["best_signature"]:
                        raise RuntimeError("final signature differs from checked winner")
                    (out / "program.tsv").write_text(program)
                    pipeline.save(out / "task.json", task)
                    pipeline.save(out / "result.json", {
                        **result, "query_id": query, "split": row["split"],
                        "checkpoint_sha256": ckpt_hash, "method": method, "budget": budget,
                        "starts": starts, "steps": steps, "decode_every": 10,
                        "wall_s": elapsed, "known_measurements": known.get((query, signature), []),
                    })
                    with (ROOT / "progress.tsv").open("a") as log:
                        print(mode, name, method, budget, query[:8], f"{elapsed:.4f}",
                              signature[:12], sep="\t", file=log)
                    print(mode, name, method, budget, query[:8], f"{elapsed:.3f}s", flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
