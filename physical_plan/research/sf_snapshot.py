"""Freeze the measured SF1 first-batch prefix for CountOnly development training."""
from collections import Counter, defaultdict
from hashlib import sha256
import argparse
import json
import math
from pathlib import Path
import time

from .backend import make_task, reload_task
from .data import template_signature
from .pilot import PROTOCOL, execution_matches

BUILD = "a1b1ca700da5a705e93d51560c396c0d2e3f995c67f0a9837b6fcc4679a7a12f"


def _read(path):
    return json.loads(path.read_bytes())


def _hash(path):
    return sha256(path.read_bytes()).hexdigest()


def _status(row, log, events):
    state = row["status"]
    if state == "ok":
        return "ok"
    if state == "timeout":
        ready = row.get("ready_observed") and any(
            line.startswith("READY ") for line in log
        )
        finished = any(line.startswith("TIME ") for line in log) or any(
            event.get("event") == "summary" and event.get("status") == "ok"
            for event in events
        )
        if ready and not finished and row.get("process_wall_s", 0) >= row["deadline_s"]:
            return "timeout"
        return "timeout_pending_review"
    return {"host_memory_guard": "memory_guard", "gpu_oom": "oom"}.get(state, state)


def freeze(root, output, compile_task):
    release = root / "release-v3"
    src = root / "SF" / "SF1"
    runtime = _read(root / "SF/runtime.json")
    if runtime["engine_build"] != BUILD or runtime["output_mode"] != "count":
        raise ValueError("unexpected SF build or result mode")
    deadline = runtime["per_graph_deadline_after_ready_s"]["SF1"]
    if deadline != 300:
        raise ValueError("unexpected SF1 execution deadline")
    inputs = _read(root / "SF/SF1-input.json")
    frozen_sha = inputs["files"]["graph"]["sha256"]
    release_manifest = _read(release / "release.json")
    index = "manifests/SF1-first60.json"
    if _hash(release / index) != release_manifest["files"][index]:
        raise ValueError("first batch manifest changed")
    queries = _read(release / index)
    rows, coverage = [], []
    splits = defaultdict(set)
    for query in queries:
        qid = query["query_id"]
        batch = []
        for plan in query["plans"]:
            original = plan["native_signature"]
            directory = src / qid / original / "1"
            measurement = directory / "measurement.json"
            if measurement.exists():
                batch.append((plan, directory, measurement, _read(measurement)))
        states = Counter(row["status"] for _, _, _, row in batch)
        verdict = {
            "query_id": qid,
            "split": query["split"],
            "expected": len(query["plans"]),
            "observed": len(batch),
            "statuses": dict(states),
        }
        coverage.append(verdict)
        answers = {
            row.get("answer", {}).get("count")
            for _, _, _, row in batch
            if row["status"] == "ok"
        }
        if states["count_disagreement"] or len(answers) > 1:
            verdict["status"] = "query_count_disagreement"
            continue
        if len(batch) != len(query["plans"]):
            verdict["status"] = "incomplete_at_snapshot"
            continue
        verdict["status"] = "complete"
        kept = Counter()
        for plan, directory, measurement, row in batch:
            if row["status"] not in ("ok", "timeout", "host_memory_guard", "gpu_oom"):
                continue
            if (
                row["graph_id"],
                row["query_id"],
                row["deadline_s"],
                row["output_mode"],
                row["pinned_collect_signature"],
                row["repeat"],
            ) != (
                "sha256:" + frozen_sha,
                qid,
                deadline,
                "count",
                plan["native_signature"],
                1,
            ):
                raise ValueError(f"measurement identity mismatch: {measurement}")
            task_file = release / plan["task"]
            if _hash(task_file) != release_manifest["files"][plan["task"]]:
                raise ValueError(f"task hash mismatch: {task_file}")
            layout, hard = reload_task(_read(task_file))
            task = make_task(layout, hard, "count", pilot=True)
            native_file = directory / "program.tsv"
            native = native_file.read_text()
            signature = sha256(native.encode()).hexdigest()
            if row["signature"] != signature or compile_task(task) != native:
                raise ValueError(f"CountOnly program mismatch: {directory}")
            log_file = directory / "native.log"
            log = log_file.read_text(errors="replace").splitlines()
            events_file = directory / "native.stats.jsonl"
            events = []
            if events_file.exists():
                lines = events_file.read_text().splitlines()
                for i, line in enumerate(lines):
                    try:
                        events.append(json.loads(line))
                    except json.JSONDecodeError:
                        if i != len(lines) - 1 or row["status"] == "ok":
                            raise
            status = _status(row, log, events)
            if status == "timeout_pending_review":
                kept[status] += 1
                continue
            timings = None
            if status == "ok":
                evidence = dict(
                    protocol=PROTOCOL,
                    native_program=native,
                    physical_signature=signature,
                    statistics_events=events,
                )
                summary = next((e for e in events if e["event"] == "summary"), {})
                timings = row["timings"]["exec_ms_excl_initial_lgf"] / 1000
                if (
                    not execution_matches(evidence, evidence)
                    or summary.get("output_mode") != "count"
                    or summary.get("result_rows") != row["answer"]["count"]
                    or not math.isclose(
                        summary["exec_ms"] / 1000, timings, rel_tol=1e-9
                    )
                    or not 0 < timings <= deadline
                ):
                    raise ValueError(f"invalid success evidence: {directory}")
            gpu = row["gpu_pre"]
            env = {
                "free_gib": float(gpu["memory.free"]) / 1024,
                "utilization": float(gpu["utilization.gpu"]) / 100,
            }
            splits[template_signature(layout)].add(query["split"])
            rows.append(
                dict(
                    query_id=qid,
                    family=query["template_id"],
                    split=query["split"],
                    status=status,
                    time_s=timings,
                    deadline_s=deadline,
                    environment=env,
                    gpu_pre=gpu,
                    signature=signature,
                    known_count=row.get("answer", {}).get("count"),
                    task=task,
                    measurement=str(measurement),
                    measurement_sha256=_hash(measurement),
                    native_program_sha256=signature,
                    native_log_sha256=_hash(log_file),
                    native_statistics_sha256=_hash(events_file)
                    if events_file.exists()
                    else None,
                )
            )
            kept[status] += 1
        verdict["admitted"] = dict(kept)
    if any(len(v) > 1 for v in splits.values()):
        raise ValueError("template leakage across dataset splits")
    counts = Counter(f"{row['split']}:{row['status']}" for row in rows)
    if not all(counts[f"{split}:ok"] for split in ("train", "validation")):
        raise ValueError("training and validation require at least one audited success")
    snapshot = dict(
        schema="sf1-count-first-batch-v1",
        created_unix=time.time(),
        graph_id="sha256:" + frozen_sha,
        count_evidence="cross-plan or single run CountOnly, no independent full-answer oracle",
        engine_build=BUILD,
        protocol_id=f"SF1:{frozen_sha}:{BUILD}:ready-count:300",
        source=str(src),
        manifest_sha256=release_manifest["files"][index],
        counts=dict(counts),
        query_coverage=coverage,
        input_profile=inputs,
        runtime=runtime,
        records=rows,
    )
    with output.open("x") as dest:
        json.dump(snapshot, dest, ensure_ascii=False, indent=2)
        dest.write("\n")
    return snapshot["counts"]


def load(path):
    """Return the snapshot and training examples grouped by the fixed split."""
    from .train import TrainingExample

    snapshot = _read(Path(path))
    if snapshot["schema"] != "sf1-count-first-batch-v1":
        raise ValueError("unrecognized SF training snapshot")
    result = defaultdict(list)
    for row in snapshot["records"]:
        layout, plan = reload_task(row["task"])
        result[row["split"]].append(
            TrainingExample(
                layout=layout,
                M=plan.M,
                U=plan.U,
                environment=row["environment"],
                deadline_s=row["deadline_s"],
                status=row["status"],
                time_s=row["time_s"],
                group=row["query_id"],
                plan_id=row["signature"],
                split_key=row["family"],
                run_id=f'{row["query_id"]}:{row["signature"]}:1',
                protocol_id=snapshot["protocol_id"],
                result_mode="count",
            )
        )
    return snapshot, dict(result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run-root", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    from pilot_executor import checked_compile

    print(json.dumps(freeze(args.run_root, args.out, checked_compile), sort_keys=True))


if __name__ == "__main__":
    main()
