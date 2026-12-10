"""Run the frozen collector and project DISTINCT x outside the timed query."""
import hashlib
import json
import os
from pathlib import Path
import resource
import shutil
import subprocess
from time import monotonic, sleep

from physical_plan.native_executor import NativeExecutor

HERE = Path(__file__).resolve().parent
BIN = Path("/home/liujx26/curpq-work/0ce6d13-q5-pack/build-sm80")
GIB = 1024**3
FILE_LIMIT = 512 * 1024**2


def file_limit():
    resource.setrlimit(resource.RLIMIT_FSIZE, (FILE_LIMIT, FILE_LIMIT))


def run_case(root, request, runtime, expected_rows):
    root.mkdir()
    executor = NativeExecutor(BIN, runtime)
    result = executor.check(request, root)
    if result["status"] != "ok":
        return result
    args, _, _ = executor._prepare(request, root)
    (root / "command.json").write_text(json.dumps(args))
    columns = next(line.split("\t")[1].split(",") for line in request["planir"].splitlines()
                   if line.startswith("order\t"))
    result.update(columns=columns, projection="external DISTINCT v0", peak_rss=0)
    output = root / "stdout.log"
    start = monotonic()
    with output.open("w") as out, (root / "stderr.log").open("w") as err:
        proc = subprocess.Popen(args, stdout=out, stderr=err, preexec_fn=file_limit)
        try:
            while proc.poll() is None:
                try:
                    rss = next(int(row.split()[1])*1024 for row in Path(f"/proc/{proc.pid}/status").read_text().splitlines() if row.startswith("VmRSS:"))
                except (FileNotFoundError, StopIteration):
                    rss = 0
                result["peak_rss"] = max(result["peak_rss"], rss)
                if rss > 106*GIB or int(Path("/sys/fs/cgroup/memory.current").read_text()) > 115*GIB:
                    result["status"] = "memory_guard"
                elif monotonic()-start > 180:
                    result["status"] = "timeout"
                elif shutil.disk_usage(root).free < 4*GIB or output.stat().st_size >= FILE_LIMIT:
                    result["status"] = "disk_guard"
                if result["status"] != "ok":
                    break
                sleep(.2)
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()
    result.update(process_s=monotonic()-start, rc=proc.returncode, bytes=output.stat().st_size)
    if result["status"] == "ok" and proc.returncode:
        result["status"] = "disk_guard" if output.stat().st_size >= FILE_LIMIT else "error"
    if result["status"] != "ok":
        return result
    start = monotonic()
    keys, metrics, rows = set(), {}, 0
    fixture_rows = []
    with output.open() as stream:
        for line in stream:
            if line.strip() == "metric,value":
                break
            binding = tuple(map(int, line.split()))
            if len(binding) != len(columns):
                raise ValueError(f"unexpected row width: {binding}")
            keys.add(binding[columns.index("v0")])
            rows += 1
            if expected_rows is not None:
                fixture_rows.append(binding)
        for line in stream:
            if "," in line:
                key, value = line.rstrip().split(",", 1)
                metrics[key] = value
    canonical = "".join(f"{x}\n" for x in sorted(keys)).encode()
    (root / "distinct-x.txt").write_bytes(canonical)
    result.update(project_s=monotonic()-start, full_rows=rows, distinct_x=len(keys),
                  digest=hashlib.sha256(canonical).hexdigest(), metrics=metrics)
    if int(metrics["result_rows"]) != rows:
        result["status"] = "incorrect"
    if expected_rows is not None:
        result["fixture_bindings"] = fixture_rows
        if sorted(fixture_rows) != sorted(expected_rows) or keys != {1,9}:
            result["status"] = "incorrect"
    return result


def main():
    manifest = json.loads((HERE/"runs.json").read_text())
    out = Path(os.environ["PROBE_OUT"])
    out.mkdir()
    graph = out/"fixture.tsv"
    graph.write_text("".join(f"{x}\t{label}\t{y}\n" for x,label,y in manifest["fixture"]["edges"]))
    prior = json.loads((HERE.parent/"runs.json").read_text())[1]["native_baseline"]["args"]
    runtime = prior.copy()
    i = runtime.index("--query")
    del runtime[i:i+2]
    runtime.remove("--count-only")
    fixture = ["--graph",str(graph),*runtime[runtime.index("--profile"):]]
    expected = {"atoms":[(1,30),(1,31),(9,31)],
                "split-H":[(1,1,30),(1,2,31),(9,2,31)],
                "split-both":[(1,1,30,3),(1,2,31,4),(9,2,31,4)]}
    results, passed = [], set()
    for scale in ("fixture","sf1"):
        for case in manifest["cases"]:
            name = case["variant"]
            if "native_stage" not in case:
                if scale == "sf1":
                    results.append(dict(variant=name,plan_id=case["plan_id"],scale=scale,status="unsupported",
                        reason="slot 0 traversal_chain: missing carry/close_on/first-match native operation" if name=="closed-walk" else "slot 1 verify_pair: missing native correlated upstream pair channel"))
                continue
            if scale=="sf1" and name not in passed:
                results.append(dict(variant=name,scale=scale,plan_id=case["plan_id"],status="blocked_fixture"))
                continue
            request = json.loads((HERE/case["native_stage"]).read_text())
            reply=run_case(out/(scale+"-"+name),request,fixture if scale=="fixture" else runtime,
                           expected[name] if scale=="fixture" else None)
            reply.update(variant=name,scale=scale)
            if scale=="fixture" and reply["status"]=="ok":
                passed.add(name)
            print(scale,name,reply["status"],reply.get("distinct_x"),flush=True)
            results.append(reply)
            (out/"summary.json").write_text(json.dumps(results,indent=2))
    (out/"summary.json").write_text(json.dumps(results,indent=2))


if __name__ == "__main__":
    main()
