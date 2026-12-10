"""SF1 native baseline and bounded host scheduler overhead probes."""
import json
import multiprocessing as mp
import os
from pathlib import Path
import resource
import subprocess
import time

from physical_plan.slot_executor import SlotRun

HERE=Path(__file__).resolve().parent
BIN=Path("/home/liujx26/curpq-work/0ce6d13-q5-pack/build-sm80")


def adapter(file, args, destination):
    # Bound Python relationship expansion before it can exhaust the pod.
    resource.setrlimit(resource.RLIMIT_AS,(16*1024**3,resource.RLIM_INFINITY))
    p=json.loads(file.read_text())
    labels={}
    label_file=args[args.index("--vertex-labels")+1]
    for line in Path(label_file).read_text().splitlines():
        if not line or line.startswith("#"):continue
        fields=line.split()
        if len(fields)==2:
            try: labels.setdefault(fields[1],set()).add(int(fields[0]))
            except ValueError: pass
    common=[]
    for flag in ["--profile","--static-hop","--batch-size","--block-width",
                 "--slice-byte-threshold","--stack-capacity","--threads","--devices",
                 "--input-buffer-bytes","--segment-buffer-bytes","--ur-buffer-bytes",
                 "--blocks-per-launch"]:
        i=args.index(flag);common+=args[i:i+2]
    graph=args[args.index("--graph")+1]
    start=time.monotonic()
    run=None
    try:
        run=SlotRun(p,graph,BIN,150,labels,common)
        result=run.run()
    except MemoryError:
        result=dict(status="memory_guard",reason="Python address-space budget 16 GiB")
    except subprocess.TimeoutExpired:
        result=dict(status="timeout",reason="150 second whole-plan probe")
    except Exception as exc:
        result=dict(status="error",reason=str(exc))
    result.update(plan_id=p["plan_id"],wall_seconds=time.monotonic()-start)
    if run:result["actions"]=run.trace
    destination.write_text(json.dumps(result)+"\n")


def main():
    out=Path(os.environ["PROBE_OUT"]);out.mkdir()
    for group in json.loads((HERE/"runs.json").read_text()):
        base=group["native_baseline"]
        for item in group["plans"]:
            file=HERE/item["file"]
            p=json.loads(file.read_text())
            if "segmented" not in file.name and "verify" not in file.name and "comment-first" not in file.name:
                args=list(base["args"])
                if base["kind"]=="RPQ":
                    args[args.index("--plan")+1]=p["operators"][0]["attributes"]["direction"]
                exe="curpq_gpu" if base["kind"]=="RPQ" else "curpq_crpq_gpu"
                start=time.monotonic()
                with (out/(file.stem+".native.out")).open("w") as stdout,(out/(file.stem+".native.err")).open("w") as stderr:
                    try:
                        proc=subprocess.run([str(BIN/exe),*args],stdout=stdout,stderr=stderr,timeout=150)
                        status=dict(returncode=proc.returncode)
                    except subprocess.TimeoutExpired:status=dict(status="timeout")
                (out/(file.stem+".native.json")).write_text(json.dumps(dict(status,seconds=time.monotonic()-start,args=args)))
            target=out/(file.stem+".adapter.json")
            child=mp.Process(target=adapter,args=(file,base["args"],target))
            child.start();child.join(170)
            if child.is_alive():
                child.terminate();child.join()
            if not target.exists():target.write_text(json.dumps(dict(status="error",reason="bounded child exited",exitcode=child.exitcode)))
            print(file.name,target.read_text()[:160],flush=True)
    (out/"FINISHED").touch()


if __name__=="__main__":main()
