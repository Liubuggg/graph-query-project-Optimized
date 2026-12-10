"""Submit one complete PlanIR to the existing cuRPQ process."""
import hashlib
import json
import re
import subprocess
from pathlib import Path
from time import monotonic, sleep


class NativeExecutor:
    """Runtime configuration is copied from a verified native command."""

    def __init__(self, bin_dir, runtime_args, timeout_s=600, memory_limit_bytes=112 * 1024**3):
        self.memory_limit_bytes = memory_limit_bytes
        self.bin_dir = Path(bin_dir).resolve()
        self.runtime_args = list(runtime_args)
        forbidden = {"--plan-file", "--regex", "--query", "--plan", "--plan-left",
                     "--plan-right", "--output", "--count-only", "--print-results",
                     "--source", "--target", "--validate-plan", "--explain-plan"}
        if forbidden.intersection(self.runtime_args):
            raise ValueError("runtime_args must contain only graph and execution configuration")
        self.timeout_s = timeout_s

    def _prepare(self, request, directory):
        if request.get("format") != "curpq-native-request-v1":
            raise ValueError("unknown native request format")
        text = request["planir"]
        if not isinstance(text, str) or not text.startswith("planir\t1\n"):
            raise ValueError("planir must contain the complete PlanIR v1 text")
        records = [line.split("\t") for line in text.splitlines() if line and not line.startswith("#")]
        kind = next(r[1] for r in records if r[0] == "type")
        output = next(r[1] for r in records if r[0] == "output")
        if kind not in ("rpq", "crpq") or output not in ("count", "collect"):
            raise ValueError("invalid type or output")
        path = directory / "plan.tsv"
        path.write_text(text, encoding="utf8")
        exe = self.bin_dir / ("curpq_gpu" if kind == "rpq" else "curpq_crpq_gpu")
        args = [str(exe), *self.runtime_args, "--plan-file", str(path)]
        if kind == "crpq" and output == "collect":
            args.append("--print-results")
        return args, kind, output

    def check(self, request, directory):
        """Call the frozen parser without loading the graph or running kernels."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=True)
        args, _, _ = self._prepare(request, directory)
        proc = subprocess.run([*args, "--validate-plan"], capture_output=True,
                              text=True, timeout=min(30, self.timeout_s))
        (directory / "check.stderr").write_text(proc.stderr)
        return dict(plan_id=request["plan_id"], status="ok" if proc.returncode == 0 else
                    "unsupported", diagnostics=proc.stderr)

    def run(self, request, directory):
        """One native query process. Collected rows stay in a file."""
        directory = Path(directory)
        directory.mkdir(parents=True, exist_ok=False)
        args, kind, output = self._prepare(request, directory)
        (directory / "request.json").write_text(json.dumps(request, ensure_ascii=False))
        (directory / "command.json").write_text(json.dumps(args))
        start = monotonic()
        with (directory / "stdout.log").open("w") as stdout, (directory / "stderr.log").open("w") as stderr:
            try:
                with subprocess.Popen(args, stdout=stdout, stderr=stderr) as proc:
                    status = "ok"
                    peak_rss = 0
                    while proc.poll() is None:
                        if monotonic() - start > self.timeout_s:
                            status = "timeout"
                            proc.kill()
                            break
                        stat = Path(f"/proc/{proc.pid}/status")
                        try:
                            rss = re.search(r"VmRSS:\s+(\d+) kB", stat.read_text())
                            if rss:
                                peak_rss = max(peak_rss, int(rss[1]) * 1024)
                        except FileNotFoundError:
                            pass
                        if peak_rss > self.memory_limit_bytes:
                            status = "memory_guard"
                            proc.kill()
                            break
                        sleep(.1)
                    proc.wait()
                    if status == "ok" and proc.returncode:
                        status = "error"
            except subprocess.TimeoutExpired:
                status = "timeout"
        elapsed = monotonic() - start
        log = (directory / "stderr.log").read_text()
        metrics = {}
        # Scan result output without loading collected bindings into Python.
        if kind == "crpq":
            with (directory / "stdout.log").open() as stream:
                in_metrics = False
                for line in stream:
                    if line.strip() == "metric,value":
                        in_metrics = True
                    elif in_metrics and "," in line:
                        key, value = line.strip().split(",", 1)
                        metrics[key] = value
        query = re.search(r"\bquery_ms=([0-9.eE+-]+)", log)
        initial = re.search(r"\bplan_initial_lgf_input_ms=([0-9.eE+-]+)", log)
        count = re.search(r"\bresults=(\d+)", log)
        query_ms = float(query[1]) if query else float(metrics["gpu_query_ms"]) if "gpu_query_ms" in metrics else None
        initial_ms = float(initial[1]) if initial else None
        answer = int(count[1]) if count else int(metrics["result_rows"]) if "result_rows" in metrics else None
        trace = [line for line in log.splitlines() if line.startswith("[planir")]
        if status == "ok" and (answer is None or not trace):
            status = "error"
        expected = request.get("expected_count")
        if status == "ok" and expected is not None and answer != expected:
            status = "incorrect"
        reply = dict(plan_id=request["plan_id"], status=status, answer_count=answer,
                     output_mode=output, native_query_ms=query_ms, initial_lgf_ms=initial_ms,
                     query_excluding_initial_lgf_ms=None if query_ms is None or initial_ms is None else query_ms-initial_ms,
                     process_seconds=elapsed, peak_rss_bytes=peak_rss, native_trace=trace, metrics=metrics,
                     collected_rows_path=str(directory / "stdout.log") if output == "collect" else None,
                     planir_sha256=hashlib.sha256(request["planir"].encode()).hexdigest(),
                     timing_scope="single native cuRPQ query process")
        (directory / "reply.json").write_text(json.dumps(reply, ensure_ascii=False, indent=2))
        return reply
