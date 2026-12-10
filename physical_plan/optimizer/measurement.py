"""Execute a native plan in its own process and collect labelled observations."""
import hashlib
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

from .curpq import lower, project


def gpu_values(device):
    values = (
        subprocess.check_output(
            [
                "nvidia-smi",
                "-i",
                str(device),
                "--query-gpu=memory.free,memory.total,utilization.gpu",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=5,
        )
        .strip()
        .split(",")
    )
    return dict(zip(("free_mib", "total_mib", "utilization_pct"), map(float, values)))


def run(bundle, graph_path, bin_dir, context, device="0", labels=None):
    tsv, order = lower(bundle)
    crpq = "type\tcrpq\n" in tsv
    exe = Path(bin_dir) / ("curpq_crpq_gpu" if crpq else "curpq_gpu")
    env = {**os.environ, "CUDA_VISIBLE_DEVICES": str(device)}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "plan.tsv"
        path.write_text(tsv)
        args = [str(exe.resolve()), "--plan-file", str(path), "--graph", str(graph_path)]
        if labels:
            args += ["--vertex-labels", str(labels)]
        if crpq:
            args += ["--print-results"]
        validated = subprocess.run(
            args + ["--validate-plan"], env=env, capture_output=True, text=True, timeout=30
        )
        if validated.returncode:
            raise ValueError("cuRPQ rejected PlanIR: " + validated.stderr[-1600:])
        context = {**context, "environment": gpu_values(device)}
        peak = None
        start = time.monotonic()
        with tempfile.TemporaryFile(mode="w+") as out, tempfile.TemporaryFile(mode="w+") as err:
            with subprocess.Popen(args, env=env, stdout=out, stderr=err) as proc:
                status = "ok"
                try:
                    while proc.poll() is None:
                        remaining = context["deadline_s"] - (time.monotonic() - start)
                        if remaining <= 0:
                            status = "timeout"
                            proc.kill()
                            break
                        try:
                            data = subprocess.check_output(
                                [
                                    "nvidia-smi",
                                    "-i",
                                    str(device),
                                    "--query-compute-apps=pid,used_gpu_memory",
                                    "--format=csv,noheader,nounits",
                                ],
                                text=True,
                                timeout=min(1, remaining),
                            )
                            for line in data.splitlines():
                                pid, _, mib = line.partition(",")
                                if pid.strip() == str(proc.pid) and mib.strip().isdigit():
                                    peak = max(peak or 0, int(mib))
                        except (subprocess.SubprocessError, OSError):
                            pass
                        try:
                            proc.wait(timeout=min(0.05, max(0, remaining)))
                        except subprocess.TimeoutExpired:
                            pass
                finally:
                    if proc.poll() is None:
                        proc.kill()
                    proc.wait()
                err.seek(0)
                diagnostics = err.read()
                if proc.returncode and status != "timeout":
                    status = (
                        "oom"
                        if re.search(r"out of memory|cudaErrorMemoryAllocation", diagnostics, re.I)
                        else "error"
                    )
            internal_ms = None
            metric = re.search(r"(?:^|\s)query_ms=([0-9.eE+-]+)", diagnostics)
            if metric:
                internal_ms = float(metric[1])
            rows = set()
            if status == "ok":
                out.seek(0)
                for line in out:
                    if crpq and line.startswith("metric,value"):
                        for item in out:
                            key, _, value = item.strip().partition(",")
                            if key == "gpu_query_ms":
                                internal_ms = float(value)
                        break
                    raw = tuple(map(int, line.split()))
                    if len(raw) != len(order):
                        raise ValueError("unexpected native result width")
                    result = project(bundle["query"], order, raw)
                    if result is not None:
                        rows.add(result)
        seconds = time.monotonic() - start
        if seconds > context["deadline_s"] and status == "ok":
            status = "timeout"
        observed = dict(
            status=status,
            seconds=seconds,
            peak_mib=peak,
            backend_query_s=internal_ms / 1000 if internal_ms is not None else None,
            context=context,
            memory_metric="sampled process MiB",
            plan_sha256=hashlib.sha256(tsv.encode()).hexdigest(),
            diagnostics=diagnostics[-1600:],
        )
        return observed, rows


def run_tensor(bundle, graph_path, context, device="cuda:0", labels=None):
    import json
    import sys

    if device.startswith("cuda"):
        context = {**context, "environment": gpu_values(device.partition(":")[2] or "0")}
    else:
        context = {**context, "environment": {"cpu_reference": 1.0}}
    request = dict(
        bundle=bundle, graph=str(graph_path), device=device, labels=str(labels) if labels else None
    )
    start = time.monotonic()
    try:
        proc = subprocess.run(
            [sys.executable, "-m", "physical_plan.optimizer.tensor_worker"],
            input=json.dumps(request),
            capture_output=True,
            text=True,
            timeout=context["deadline_s"],
        )
        if proc.returncode:
            raise RuntimeError(proc.stderr[-1600:])
        r = json.loads(proc.stdout)
        r["backend_query_s"] = r.pop("seconds", None)
    except subprocess.TimeoutExpired:
        r = dict(rows=[], status="timeout", peak_mib=None)
    rows = {tuple(row) for row in r.pop("rows")}
    r.update(
        seconds=time.monotonic() - start,
        context=context,
        backend="tensor-" + device.split(":")[0],
        memory_metric="torch.cuda.max_memory_allocated MiB",
    )
    return r, rows
