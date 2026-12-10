"""Workload ingestion, native observations and query-level evaluation."""
from collections import defaultdict
import hashlib
import json
from pathlib import Path

from .measurement import run, run_tensor
from .planning import candidates
from .reference import Graph, execute


def data_rows(path):
    with open(path, encoding="utf8") as stream:
        for line in stream:
            if line.strip() and not line.lstrip().startswith("#"):
                yield line.split()


def graph_from_files(path, labels=None):
    by_label = defaultdict(set)
    if labels:
        for v, label in data_rows(labels):
            by_label[label].add(int(v))
    return Graph(((int(u), label, int(v)) for u, label, v in data_rows(path)), labels=by_label)


def digest(rows):
    h = hashlib.sha256()
    for row in sorted(rows):
        h.update((json.dumps(row, separators=(",", ":")) + "\n").encode())
    return h.hexdigest()


def observations(task, bin_dir, limit, seed, device, atomic=False, backend="curpq"):
    if "stats" in task and "answer_sha256" in task:
        stats, expected = task["stats"], task["answer_sha256"]
    else:
        graph = graph_from_files(task["graph"], task.get("labels"))
        stats = graph.stats()
        base = next(candidates(task["query"], 1))
        expected = digest(execute(base, graph))
    for bundle in candidates(task["query"], limit, seed, atomic, native=backend == "curpq"):
        ctx = {
            "stats": stats,
            "deadline_s": task["deadline_s"],
            "memory_mib": task.get("memory_mib"),
        }
        if backend == "curpq":
            record, rows = run(bundle, task["graph"], bin_dir, ctx, device, task.get("labels"))
            record["backend"] = "curpq"
        else:
            record, rows = run_tensor(bundle, task["graph"], ctx, device, task.get("labels"))
        if record["status"] == "ok" and digest(rows) != expected:
            record["status"] = "incorrect"
        yield dict(
            record,
            bundle=bundle,
            query_group=task["query_group"],
            graph=str(task["graph"]),
            answer_sha256=digest(rows) if record["status"] in ("ok", "incorrect") else None,
            expected_sha256=expected,
        )


def read_jsonl(path):
    with Path(path).open(encoding="utf8") as stream:
        for i, line in enumerate(stream, 1):
            if line.strip():
                try:
                    yield json.loads(line)
                except ValueError as exc:
                    raise ValueError(f"{path}:{i}: invalid JSON") from exc


def evaluate(records):
    """Compare eligible measured plans within the same graph, query and environment."""
    groups = defaultdict(list)
    for r in records:
        key = json.dumps(
            [r["query_group"], r["bundle"]["query"], r["graph"], r.get("backend"), r["context"]],
            sort_keys=True,
        )
        groups[key].append(r)
    output = []
    for group in groups.values():
        ok = [r for r in group if r["status"] == "ok"]
        best = min((r["seconds"] for r in ok), default=None)
        output.append(
            dict(
                query_group=group[0]["query_group"],
                measured_best_s=best,
                measurements=[
                    dict(
                        mode=r.get("mode"),
                        status=r["status"],
                        seconds=r["seconds"],
                        end_to_end_s=r["seconds"] + r["planning_s"]
                        if r.get("planning_s") is not None
                        else None,
                        ratio=r["seconds"] / best if best and r["status"] == "ok" else None,
                    )
                    for r in group
                ],
            )
        )
    return output
