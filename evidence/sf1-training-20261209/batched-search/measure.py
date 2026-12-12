"""Validate and replay the frozen SF1 batch-search winners on the original A100."""
from collections import Counter
import fcntl
import importlib.util
import json
import os
from pathlib import Path
import signal
import statistics
import subprocess
import time
import traceback

ROOT = Path(__file__).resolve().parent
RUNS = ROOT.parent
BASE = RUNS / "sf1-training-20261209.bOFyRX"
FORMAL = BASE / "formal"
FOLLOWUPS = [
    RUNS / "sf1-night-variants.cf4xZY",
    RUNS / "sf1-d-variants.8NVHUB",
]
OUT = ROOT / "gpu-evaluation"
GPU_UUID = "GPU-587b3d37-1405-f68b-49d2-fa321a49afcb"
PROTECT_SHA = "4846d6e26130a7e09bbdaf14e5d6d27436ee384b8cb285ca06e0490c9b752755"
spec = importlib.util.spec_from_file_location("prior_replay", FOLLOWUPS[-1] / "measure.py")
prior = importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
pipeline = prior.pipeline
pipeline.OUT = prior.OUT = OUT
read, save, digest, key = prior.read, prior.save, prior.digest, prior.key


def process_state(pid):
    return subprocess.run(["ps", "-p", str(pid), "-o", "stat="], capture_output=True,
                          text=True, check=False).stdout.strip()


def close_previous_compute():
    for pid in (51, 723837, 723838):
        assert process_state(pid).startswith("T"), f"expected PID {pid} to be stopped"
    transitions = []
    for evaluation in [FORMAL, *(run / "gpu-evaluation" for run in FOLLOWUPS)]:
        pid = int((evaluation / "protection.pid").read_text())
        proc = Path(f"/proc/{pid}")
        state = process_state(pid)
        if not state or state.startswith("Z"):
            continue
        argv = (proc / "cmdline").read_bytes().split(b"\0")
        assert proc.stat().st_uid == os.getuid()
        assert os.fsencode(str(evaluation / "protect-isolated.sh")) in argv
        run = (proc / "fd/1").resolve().parent
        assert run.is_relative_to(evaluation / "protection-runs")
        stopped = run / "COMPUTE_STOPPED"
        if not stopped.exists() and not state.startswith("T"):
            (run / "STOP").touch()
            deadline = time.monotonic() + 80
            while not stopped.exists() and time.monotonic() < deadline:
                time.sleep(2)
            assert stopped.exists(), f"protection did not stop computing: {pid}"
        if process_state(pid) and not process_state(pid).startswith(("T", "Z")):
            assert stopped.exists()
            os.kill(pid, signal.SIGSTOP)
        transitions.append({"pid": pid, "run_dir": str(run), "state": process_state(pid)})
    save(OUT / "protection-transition.json", transitions)
    assert pipeline.idle(), "GPU has another active process"


def load_winners(snapshot, original):
    refs = {}
    for record in snapshot["records"]:
        q = record["query_id"]
        if record["status"] == "ok":
            assert record["known_count"] == refs.setdefault(q, record["known_count"])
    winners, jobs = [], {}
    for mode, count in [("paired", 20), ("budgets", 550)]:
        paths = sorted((ROOT / mode).glob("*/*/*/*/result.json"))
        assert len(paths) == count
        for path in paths:
            model, method, budget, query, _ = path.relative_to(ROOT / mode).parts
            row = read(path)
            signature, program = pipeline.compile_count(read(path.with_name("task.json")))
            assert program == path.with_name("program.tsv").read_text()
            assert (signature, query, method, budget) == (
                row["best_signature"], row["query_id"], row["method"], row["budget"])
            source = original[query]
            assert source["split"] == row["split"] and source["expected_count"] == refs.get(query)
            job = jobs.setdefault((query, signature), {
                "query_id": query, "signature": signature, "split": row["split"],
                "program": program, "roles": [], "expected_count": refs.get(query),
                "reference_plans": source["reference_plans"],
            })
            assert job["program"] == program and row["wall_s"] >= 0
            job["roles"].append(f"{mode}/{model}/{method}/{budget}")
            winners.append(dict(mode=mode, model=model, method=method, budget=budget,
                query_id=query, signature=signature, split=row["split"], search_s=row["wall_s"],
                checkpoint_sha256=row["checkpoint_sha256"], search_result=str(path)))
    assert len(jobs) == 227
    assert set(Counter((r["model"], r["budget"]) for r in winners
                       if r["mode"] == "budgets").values()) == {55}
    return winners, jobs


def main():
    assert (ROOT / "PAIRED_DONE").exists() and (ROOT / "QUEUE_DONE").exists()
    assert subprocess.check_output(["hostname", "-s"], text=True).strip() == "sg-liujx26-261207-e2ddd-default0-0"
    assert digest(BASE / "dataset.json") == pipeline.SHA
    assert digest(BASE / "protect.sh") == PROTECT_SHA
    assert digest(pipeline.BINARY) == pipeline.BUILD
    snapshot = read(BASE / "dataset.json")
    for entry in snapshot["input_profile"]["files"].values():
        assert digest(Path(entry["path"])) == entry["sha256"]
    old = read(FORMAL / "schedule.json")
    original = {r["query_id"]: r for r in old if "original_control" in r["roles"]}
    winners, jobs = load_winners(snapshot, original)
    save(OUT / "winner-mapping.json", winners)
    sources = [(FORMAL, {key(r): r for r in old})]
    sources += [(run / "gpu-evaluation", {key(r): r for r in read(run / "schedule.json")})
                for run in FOLLOWUPS]
    gpu = pipeline.collector.gpu_snapshot()
    assert gpu["uuid"] == GPU_UUID
    audit, reused = [], {}
    for k, job in jobs.items():
        rejected = []
        for directory, scheduled in sources:
            if k not in scheduled:
                continue
            try:
                reused[k] = prior.reuse(job, gpu, snapshot, scheduled[k], directory)
                break
            except (AssertionError, ValueError, KeyError, OSError) as exc:
                rejected.append({"source": str(directory), "reason": repr(exc)})
        audit.append({"query_id": k[0], "signature": k[1], "roles": job["roles"],
                      "reused": reused.get(k), "rejected_prior": rejected})
    pending = [job for k, job in jobs.items() if k not in reused]
    save(OUT / "reuse-audit.json", audit)
    save(OUT / "execution-schedule.json", pending)
    historical_walls = [r["process_wall_s"] for r in reused.values() if r.get("process_wall_s")]
    pipeline.status("preflight_complete", reused=len(reused), pending=len(pending),
                    earlier_median_wall_s=statistics.median(historical_walls))
    close_previous_compute()
    measured = {**reused, **{key(r): dict(r, evidence="new_same_gpu")
                             for r in pipeline.measure(snapshot, pending)}}
    assert len(measured) == len(jobs)
    save(OUT / "measurements.json", list(measured.values()))
    for mode in ("paired", "budgets"):
        output = []
        for winner in winners:
            if winner["mode"] != mode:
                continue
            execution = measured[key(winner)]
            duration = execution.get("exec_s") if execution["status"] in {"ok", "ok_no_reference"} else None
            output.append(dict(winner, execution_status=execution["status"],
                               execution_s=duration, execution=execution,
                               total_s=winner["search_s"] + duration if duration is not None else None))
        save(OUT / f"{mode}.json", output)
    pipeline.status("complete", reused=len(reused), measured=len(pending),
                    statuses=dict(Counter(r["status"] for r in measured.values())),
                    protection=prior.start_protection())


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True)
    with (OUT / "lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            main()
        except Exception:
            pipeline.status("failed", error=traceback.format_exc())
            raise
