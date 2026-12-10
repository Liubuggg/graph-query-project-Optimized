import json
import os
import re
import subprocess
from pathlib import Path
from physical_plan.examples.handoff.sf1.atom_boundaries.run_native import run_case

here = Path(__file__).resolve().parent
out = Path(os.environ["PROBE_OUT"])
out.mkdir()
manifest = json.loads((here/"runs.json").read_text())
runtime = json.loads((here.parent/"runs.json").read_text())[1]["native_baseline"]["args"]
i = runtime.index("--query")
del runtime[i:i+2]
runtime.remove("--count-only")
g = str(here/"fixture.tsv")
subprocess.run([os.environ["LGF_BUILDER"],"--graph",g,"--output",str(out/"small.lgf"),"--block-width","1048576","--slice-byte-threshold","1073741824"],check=True)
small = ["--graph",g,"--lgf",str(out/"small.lgf"),*runtime[runtime.index("--profile"):]]
results = []
reference = None
def measure(case, phase):
    global reference
    folder = out/(phase+"-"+case["name"])
    fixture = phase=="fixture"
    reply = run_case(folder,json.loads((here/case["file"]).read_text()),small if fixture else runtime,
                     list(map(tuple,case["fixture_full_rows"])) if fixture else None,
                     projection="x",expected_keys=manifest["fixture_expected_x"])
    reply.update(phase=phase,name=case["name"])
    if reply["status"]=="ok":
        if reply["columns"] != case["order"]:
            reply["status"]="incorrect_columns"
        if not fixture:
            projected = (folder/"distinct-x.txt").read_bytes()
            if reference is None:
                reference = projected
            reply["set_agrees"] = projected == reference
            if not reply["set_agrees"]:
                reply["status"]="incorrect_set"
    log = folder/"stderr.log"
    if log.exists():
        reply["atoms"]=[dict(re.findall(r"(\w+)=([^ ]+)",line)) for line in log.read_text().splitlines() if line.startswith("[curpq-crpq-atom]")]
    results.append(reply)
    (out/"summary.json").write_text(json.dumps(results,indent=2))
    print(phase,case["name"],reply["status"],reply.get("distinct_x"),flush=True)
    return reply
valid = [c for c in manifest["cases"] if measure(c,"fixture")["status"]=="ok"]
finished = []
for c in valid:
    r=measure(c,"sf1")
    if r["status"]=="ok":
        finished.append((float(r["metrics"]["gpu_query_ms"]),c))
if finished:
    fastest=min(finished,key=lambda v:v[0])[1]
    base=next((c for _,c in finished if c["name"]=="whole-atoms"),None)
    if base:
        for c in ([fastest,base] if fastest!=base else [base]):
            measure(c,"repeat")
