"""Run the GPU-conditioned RPQ/CRPQ optimizer from the project root."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

from .curpq import lower
from .measurement import gpu_values, run, run_tensor
from .planning import candidates
from .reference import execute
from .workload import evaluate, graph_from_files, observations, read_jsonl


def read(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for name in (
        "generate",
        "collect",
        "train",
        "optimize",
        "reference",
        "lower",
        "execute",
        "evaluate",
        "stats",
        "benchmark",
    ):
        cmd = sub.add_parser(name)
        cmd.add_argument("input", type=Path)
        if name in ("generate", "collect"):
            cmd.add_argument("--limit", type=int, default=32)
        if name in ("generate", "collect", "optimize"):
            cmd.add_argument("--atomic", action="store_true")
        if name in ("generate", "optimize", "train", "collect", "benchmark"):
            cmd.add_argument("--seed", type=int, default=0)
        if name in ("collect", "execute", "benchmark"):
            cmd.add_argument("--backend", choices=("curpq", "tensor"), default="curpq")
            cmd.add_argument("--tensor-device", default="cuda:0")
            cmd.add_argument("--bin-dir")
            cmd.add_argument("--gpu", default="0")
        if name in ("collect", "train", "benchmark"):
            cmd.add_argument("--output", required=True, type=Path)
        if name in ("train", "optimize", "benchmark"):
            cmd.add_argument("--device", default="cpu")
        if name == "train":
            cmd.add_argument("--epochs", type=int, default=50)
            cmd.add_argument("--no-film", action="store_true")
        if name in ("optimize", "benchmark"):
            cmd.add_argument("--slot-budget", type=int, default=32)
            cmd.add_argument("--checkpoint", required=True)
            cmd.add_argument("--steps", type=int, default=40)
        if name == "benchmark":
            cmd.add_argument("--no-film-checkpoint")
        if name == "optimize":
            cmd.add_argument("--gpu", help="read current GPU state with nvidia-smi")
            cmd.add_argument("--memory-mib", type=float)
        if name in ("generate", "optimize"):
            cmd.add_argument("--native", action="store_true")
        if name in ("reference", "execute", "stats"):
            cmd.add_argument("--labels")
        if name in ("reference", "execute"):
            cmd.add_argument("--graph", required=True)
        if name == "execute":
            cmd.add_argument("--deadline", type=float, required=True)
    a = parser.parse_args()
    if a.action in ("execute", "collect", "benchmark") and a.backend == "curpq" and not a.bin_dir:
        parser.error("cuRPQ execution requires --bin-dir")
    if a.action == "stats":
        result = graph_from_files(a.input, a.labels).stats()
    elif a.action == "generate":
        for b in candidates(a.input.read_text(), a.limit, a.seed, a.atomic, a.native):
            print(json.dumps(b, ensure_ascii=False))
        return
    elif a.action == "collect":
        with a.output.open("x", encoding="utf8") as out:
            for task in read_jsonl(a.input):
                for r in observations(
                    task,
                    a.bin_dir,
                    a.limit,
                    a.seed,
                    a.gpu if a.backend == "curpq" else a.tensor_device,
                    a.atomic,
                    a.backend,
                ):
                    out.write(json.dumps(r, ensure_ascii=False) + "\n")
                    out.flush()
        return
    elif a.action == "benchmark":
        from .experiments import benchmark
        from .training import load

        model = load(a.checkpoint, a.device)
        other = load(a.no_film_checkpoint, a.device) if a.no_film_checkpoint else None
        with a.output.open("x", encoding="utf8") as out:
            for task in read_jsonl(a.input):
                for r in benchmark(
                    task,
                    model,
                    a.backend,
                    a.bin_dir,
                    a.gpu if a.backend == "curpq" else a.tensor_device,
                    a.slot_budget,
                    a.steps,
                    a.seed,
                    other,
                ):
                    out.write(json.dumps(r, ensure_ascii=False) + "\n")
                    out.flush()
        return
    elif a.action == "train":
        import torch
        from .training import train

        records = [r for r in read_jsonl(a.input) if r["status"] in ("ok", "timeout", "oom")]
        ck = train(records, a.epochs, a.seed, not a.no_film, a.device)
        with tempfile.NamedTemporaryFile(dir=a.output.parent, delete=False) as tmp:
            torch.save(ck, tmp)
        os.replace(tmp.name, a.output)
        result = {k: v for k, v in ck.items() if k != "state"}
    elif a.action == "optimize":
        from .training import load
        from .search import optimize

        req = read(a.input)
        if a.gpu is not None:
            req["context"]["environment"] = gpu_values(a.gpu)
        result = optimize(
            load(a.checkpoint, a.device),
            req["query"],
            req["context"],
            slot_budget=a.slot_budget,
            seed=a.seed,
            steps=a.steps,
            atomic=a.atomic,
            native=a.native,
            memory_mib=a.memory_mib,
        )
    elif a.action == "evaluate":
        result = evaluate(read_jsonl(a.input))
    else:
        obj = read(a.input)
        b = obj.get("bundle", obj)
        if a.action == "lower":
            sys.stdout.write(lower(b)[0])
            return
        if a.action == "reference":
            result = sorted(execute(b, graph_from_files(a.graph, a.labels)))
        else:
            ctx = {"stats": {}, "deadline_s": a.deadline}
            if a.backend == "curpq":
                record, rows = run(b, a.graph, a.bin_dir, ctx, a.gpu, a.labels)
            else:
                record, rows = run_tensor(b, a.graph, ctx, a.tensor_device, a.labels)
            result = dict(record, rows=sorted(rows), planning_s=obj.get("planning_s"))
    print(json.dumps(result, ensure_ascii=False, allow_nan=False))


if __name__ == "__main__":
    main()
