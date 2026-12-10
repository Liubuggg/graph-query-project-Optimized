"""Compare submitted plans with equivalent ordinary cuRPQ entry points."""
import json
import os
from pathlib import Path
import subprocess
from time import monotonic

from physical_plan.native_executor import NativeExecutor

HERE = Path(__file__).resolve().parent
BIN = Path("/home/liujx26/curpq-work/0ce6d13-q5-pack/build-sm80")
DROP_PAIR = {"--regex", "--plan", "--output", "--query"}
DROP_FLAG = {"--count-only", "--no-verify", "--lgf-only"}


def main():
    root = Path(os.environ["PROBE_OUT"])
    root.mkdir()
    runs = json.loads((HERE/"runs.json").read_text())
    for group in runs:
        base = group["native_baseline"]
        args = base["args"]
        runtime = []
        i = 0
        while i < len(args):
            if args[i] in DROP_PAIR:
                i += 2
            elif args[i] in DROP_FLAG:
                i += 1
            else:
                runtime.append(args[i])
                i += 1
        if base["kind"] == "RPQ":
            runtime += ["--lgf-only", "--no-verify"]
        executor = NativeExecutor(BIN, runtime, timeout_s=180)
        for f in sorted(HERE.glob(base["id"]+"*.request.json")):
            request = json.loads(f.read_text())
            checked = executor.check(request, root/(f.stem+".check"))
            if checked["status"] != "ok":
                print(f.name, checked, flush=True)
                continue
            reply = executor.run(request, root/f.stem)
            print(f.name, reply["status"], reply["answer_count"], reply["native_query_ms"],
                  reply["process_seconds"], flush=True)
            # Build the same native query without the plan-file wrapper.
            # Preserve exact regex, atom order, materialization and join order.
            records = [line.split("\t") for line in request["planir"].splitlines()]
            if base["kind"] == "RPQ":
                regex = next(r[1] for r in records if r[0]=="regex")
                direction = next(r[1] for r in records if r[0]=="plan")
                ordinary = ["--regex",regex,"--plan",direction,"--output","count"]
                binary = BIN/"curpq_gpu"
            else:
                query = root/(f.stem+".query.tsv")
                query.write_text("\n".join("\t".join(r) for r in records if r[0] in
                    ("variables","order","atom","materialize","label","distinct"))+"\n")
                ordinary = ["--query",str(query),"--count-only"]
                binary = BIN/"curpq_crpq_gpu"
            start = monotonic()
            with (root/(f.stem+".direct.out")).open("w") as out, (root/(f.stem+".direct.err")).open("w") as err:
                proc = subprocess.run([str(binary),*runtime,*ordinary],stdout=out,stderr=err,timeout=180)
            (root/(f.stem+".direct.json")).write_text(json.dumps(dict(returncode=proc.returncode,
                process_seconds=monotonic()-start)))
    (root/"FINISHED").touch()


if __name__ == "__main__":
    main()
