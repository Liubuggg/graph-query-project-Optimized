"""Paired held-out measurements of planning and execution under matched budgets."""
import time

from .measurement import gpu_values, run, run_tensor
from .planning import candidates
from .reference import execute
from .search import optimize
from .workload import digest, graph_from_files


def benchmark(task, model, backend, bin_dir, device, slot_budget, steps, seed, without_film=None):
    if task["query_group"] in model.seen_groups:
        raise ValueError("benchmark query group was used in training or checkpoint selection")
    if without_film and (
        without_film.config["film"] or task["query_group"] in without_film.seen_groups
    ):
        raise ValueError("FiLM ablation needs a separate held-out, no-FiLM checkpoint")
    native = backend == "curpq"
    expected_backend = "curpq" if native else "tensor-" + device.split(":")[0]
    if any(net.backend != expected_backend for net in (model, without_film) if net):
        raise ValueError("checkpoint and measurement backend differ")
    if "stats" in task and "answer_sha256" in task:
        stats, expected = task["stats"], task["answer_sha256"]
    else:
        graph = graph_from_files(task["graph"], task.get("labels"))
        stats = graph.stats()
        expected = digest(execute(next(candidates(task["query"], 1)), graph))
    modes = [("fixed", model), ("atomic", model), ("no_gradient", model), ("full", model)]
    if without_film:
        modes.append(("no_film", without_film))
    for name, net in modes:
        env = (
            gpu_values(device.split(":")[-1])
            if native or device.startswith("cuda")
            else {"cpu_reference": 1.0}
        )
        ctx = dict(
            stats=stats,
            environment=env,
            deadline_s=task["deadline_s"],
            memory_mib=task.get("memory_mib"),
        )
        start = time.monotonic()
        if name == "fixed":
            bundle = next(candidates(task["query"], 1, native=native))
        else:
            result = optimize(
                net,
                task["query"],
                ctx,
                slot_budget=slot_budget,
                steps=0 if name == "no_gradient" else steps,
                seed=seed,
                atomic=name == "atomic",
                native=native,
                memory_mib=task.get("memory_mib"),
            )
            bundle = result["bundle"]
        planning_s = time.monotonic() - start
        if native:
            rec, rows = run(bundle, task["graph"], bin_dir, ctx, device, task.get("labels"))
        else:
            rec, rows = run_tensor(bundle, task["graph"], ctx, device, task.get("labels"))
        if rec["status"] == "ok" and digest(rows) != expected:
            rec["status"] = "incorrect"
        yield dict(
            rec,
            mode=name,
            planning_s=planning_s,
            end_to_end_s=planning_s + rec["seconds"],
            bundle=bundle,
            query_group=task["query_group"],
            graph=task["graph"],
            planning_context=ctx,
            backend=backend,
            seed=seed,
        )
