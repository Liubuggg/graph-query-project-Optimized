"""Bounded SF1 discussion-plan comparison on the frozen native executor."""
import json
import os
from pathlib import Path
import subprocess
from time import monotonic

from physical_plan.native_executor import NativeExecutor

HERE = Path(__file__).resolve().parent
BIN = Path("/home/liujx26/curpq-work/0ce6d13-q5-pack/build-sm80")


def main():
    root = Path(os.environ["PROBE_OUT"])
    root.mkdir()
    prior = json.loads((HERE.parent/"runs.json").read_text())[1]["native_baseline"]["args"]
    runtime = []
    i = 0
    while i < len(prior):
        if prior[i] == "--query":
            i += 2
        elif prior[i] == "--count-only":
            i += 1
        else:
            runtime.append(prior[i])
            i += 1
    executor = NativeExecutor(BIN, runtime, timeout_s=180)
    summary = []
    for group in json.loads((HERE/"runs.json").read_text()):
        name = group["query_id"]
        start = monotonic()
        direct_args = [str(BIN/"curpq_crpq_gpu"),*runtime,"--query",str(HERE/group["direct_query"]),"--count-only"]
        with (root/(name+".direct.out")).open("w") as stdout, (root/(name+".direct.err")).open("w") as stderr:
            try:
                proc = subprocess.run(direct_args,stdout=stdout,stderr=stderr,timeout=180)
                direct_status = "ok" if not proc.returncode else "error"
            except subprocess.TimeoutExpired:
                direct_status = "timeout"
        metrics = dict(line.strip().split(",",1) for line in
                       (root/(name+".direct.out")).read_text().splitlines() if "," in line)
        direct = dict(query=name,kind="direct",status=direct_status,
                      process_seconds=monotonic()-start,metrics=metrics,args=direct_args)
        summary.append(direct)
        for case in group["cases"]:
            request = json.loads((HERE/case["request"]).read_text())
            checked = executor.check(request, root/(case["request"]+".check"))
            if checked["status"] == "ok":
                reply = executor.run(request,root/case["request"])
            else:
                reply = checked
            reply.update(query=name,variant=case["variant"],
                         independent_correctness="unverified",
                         count_matches_direct=None if "result_rows" not in metrics else
                         reply.get("answer_count")==int(metrics["result_rows"]))
            summary.append(reply)
            (root/"summary.json").write_text(json.dumps(summary,indent=2))
            print(name,case["variant"],reply["status"],reply.get("answer_count"),
                  reply.get("native_query_ms"),flush=True)
    (root/"FINISHED").touch()


if __name__ == "__main__":
    main()
