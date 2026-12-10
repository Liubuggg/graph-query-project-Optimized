"""Whole-plan check/run adapter for the frozen cuRPQ CLI."""
import hashlib
import re
import subprocess
import tempfile
from copy import deepcopy
from pathlib import Path
from time import monotonic

from .handoff import _canonical, _syntax
from .optimizer.curpq import lower_decoded, project
from .optimizer.planning import QueryTree


class Unsupported(ValueError):
    def __init__(self, slot, field, reason):
        super().__init__(reason)
        self.slot = slot
        self.field = field


def _compile(plan):
    payload = dict(plan)
    digest = hashlib.sha256
    identity = payload.pop("plan_id")
    if identity != digest(_canonical(payload).encode()).hexdigest():
        raise ValueError("plan_id digest mismatch")
    if plan["version"] != 1 or plan["format"] != "rpq-physical-plan-v1":
        raise ValueError("unknown handoff format")
    ops = plan["operators"]
    for op in ops:
        if op["operator"] == "FIX":
            raise Unsupported(op["id"], "contract.body_slot",
                              "frozen backend cannot invoke the selected external FIX body")
    root_op = next(op for op in ops if op["id"] == plan["root"])
    if root_op["attributes"].get("implementation") == "wcoj":
        if (plan["result"]["mode"] != "rows" or
                any(op["operator"] == "MAT" and (op["attributes"]["mode"] != "full" or
                    op["contract"]["read_keys"] != "auto") for op in ops) or
                any(op["operator"] == "WALK" and ("segments" in op["attributes"] or
                    len(op["contract"]["roots"]) != 1 or op["filters"]) for op in ops)):
            raise Unsupported(root_op["id"], "operators", "requires full atoms with automatic read keys")
        try:
            return lower_decoded(plan)[0]
        except ValueError as exc:
            raise Unsupported(root_op["id"], "operators", str(exc)) from exc
    op = ops[0]
    slot = op["id"]
    if len(ops) != 1 or op["operator"] != "WALK" or plan["channels"]:
        raise Unsupported(plan["root"], "operators", "unsupported native operator composition")
    cfg = op["attributes"]
    if "segments" in cfg:
        raise Unsupported(slot, "attributes.segments",
                          "segment order and reuse require a matching native schedule; "
                          "the frozen forward WavePlan builds reuse relations before traversal")
    syntax = _syntax(QueryTree(plan["query_input"]))
    if syntax != plan["syntax"]:
        raise ValueError("syntax differs from query_input")
    root, = op["contract"]["roots"]
    if (syntax[-1]["children"] != [root] or plan["conditions"] != [root]
            or plan["dependency_order"] != [slot] or plan["root"] != slot):
        raise ValueError("root/slot mismatch")
    if "endpoints" not in syntax[root]:
        raise Unsupported(slot, "syntax", "native RPQ requires a binary path expression")
    endpoints = syntax[root]["endpoints"]
    if (len(set(endpoints)) != 2 or any(plan["query_input"]["port_columns"][i]["kind"]
            != "variable" for i in endpoints)):
        raise Unsupported(slot, "endpoints", "requires two distinct variable endpoints")
    direction = cfg["direction"]
    if (cfg != dict(output=endpoints, direction=direction, seed="all", required=[],
                    access="enumerate", path_root=root)
            or direction not in ("forward", "reverse") or op["filters"]
            or op["contract"] != dict(input_columns=[], roots=[root])):
        raise Unsupported(slot, "attributes", "requires an independent endpoint enumeration")
    expr = {}
    for node in syntax:
        kind = node["kind"]
        children = node["children"]
        if kind == "label":
            label = node["label"]
            if not re.fullmatch(r"[\w:-]+", label):
                raise Unsupported(slot, "label", "unsupported bracketed label")
            expr[node["id"]] = "[" + label + "]"
        elif kind in ("*", "+", "?"):
            expr[node["id"]] = "(" + expr[children[0]] + ")" + kind
        elif kind in ("|", "/"):
            expr[node["id"]] = "(" + ("|" if kind == "|" else "").join(expr[i] for i in children) + ")"
        elif kind == "reference":
            expr[node["id"]] = expr[children[0]]
        elif kind != "OUT":
            raise Unsupported(slot, "syntax", "unsupported WALK expression")
    mode = plan["result"]["mode"]
    if plan["result"]["columns"] != endpoints or mode != "rows":
        raise Unsupported(slot, "result", "requires distinct endpoint rows in native order")
    return f"planir\t1\ntype\trpq\nregex\t{expr[root]}\nplan\t{direction}\noutput\tcollect\n"


class CurpqExecutor:
    """Bind graph, binary and wall-clock limit once per experiment."""

    def __init__(self, graph, bin_dir, timeout_s=600, labels=None):
        self.labels = labels or {}
        self.graph = Path(graph).resolve()
        self.binary = Path(bin_dir).resolve() / "curpq_gpu"
        self.timeout_s = timeout_s

    def check(self, plan):
        reply = {"plan_id": plan.get("plan_id")}
        try:
            _compile(plan)
        except Unsupported as exc:
            return dict(reply, status="unsupported", slot=exc.slot, field=exc.field, reason=str(exc))
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            return dict(reply, status="error", reason=str(exc))
        return dict(reply, status="ok", validation="adapter")

    def run(self, plan):
        reply = self.check(plan)
        if reply["status"] != "ok":
            return reply
        tsv = _compile(plan)
        crpq = "type\tcrpq\n" in tsv
        binary = self.binary.with_name("curpq_crpq_gpu") if crpq else self.binary
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "selected.tsv"
            path.write_text(tsv, encoding="utf8")
            start = monotonic()
            try:
                proc = subprocess.run([str(binary), *(["--print-results"] if crpq else []), "--graph", str(self.graph),
                                       "--plan-file", str(path)], capture_output=True, text=True,
                                      timeout=self.timeout_s)
            except subprocess.TimeoutExpired:
                return dict(reply, status="timeout")
            except OSError as exc:
                return dict(reply, status="error", reason=str(exc))
            elapsed = monotonic() - start
        if proc.returncode:
            return dict(reply, status="error", reason=proc.stderr[-2000:])
        if crpq:
            try:
                return _join_reply(plan, tsv, proc, elapsed, reply)
            except (ValueError, KeyError, IndexError) as exc:
                return dict(reply, status="error", reason=str(exc))
        direction = plan["operators"][0]["attributes"]["direction"]
        trace = re.search(r"^\[planir-actual\] hash=\S+ traversal=(\w+) segment_order= start_segment=0$",
                          proc.stderr, re.M)
        if not trace or trace[1] != direction:
            return dict(reply, status="error", reason="native traversal trace mismatch")
        try:
            answer = [list(map(int, row.split())) for row in proc.stdout.splitlines()]
            if any(len(row) != 2 for row in answer):
                raise ValueError("unexpected native row width")
            query_ms = float(re.search(r"\bquery_ms=([\d.eE+-]+)", proc.stderr)[1])
            initial_ms = float(re.search(r"\bplan_initial_lgf_input_ms=([\d.eE+-]+)", proc.stderr)[1])
        except (TypeError, ValueError) as exc:
            return dict(reply, status="error", reason=f"invalid native output: {exc}")
        actual = {k: deepcopy(plan[k]) for k in ("operators", "channels", "root",
                                                  "dependency_order", "result")}
        actual["operators"][0]["attributes"]["direction"] = trace[1]
        return dict(reply, status="ok", actual_plan=actual, native_trace=trace[0], answer=answer,
                    execution_seconds=(query_ms-initial_ms)/1000, native_query_ms=query_ms,
                    initial_lgf_ms=initial_ms, process_seconds=elapsed)

def _join_reply(plan, tsv, proc, elapsed, reply):
    records = [line.split("\t") for line in tsv.splitlines()]
    atoms = [r for r in records if r[0] == "atom"]
    order = next(r[1] for r in records if r[0] == "order")
    relations = [r for r in records if r[0] == "materialize"]
    traces = [line for line in proc.stderr.splitlines() if line.startswith("[planir-actual")]
    header = next((line for line in traces if line.startswith("[planir-actual]")), "")
    expected = " atom_order=" + ",".join(r[1] for r in atoms) + " variable_order=" + order
    if expected + " relations=" not in header:
        raise ValueError("native join order mismatch: " + header)
    if set(header.split(" relations=")[1].split(",")) != {r[1]+":"+r[2] for r in relations}:
        raise ValueError("native materialization direction mismatch")
    for _, atom, key, src, dst, regex, direction in atoms:
        kind = {"forward": 0, "reverse": 1}[direction]
        if not any(f"id={atom} result_key={key} source={src} destination={dst} wave_kind={kind} "
                   in line for line in traces):
            raise ValueError("native atom trace mismatch: " + atom)
    rows, marker, metrics = proc.stdout.partition("metric,value\n")
    if not marker:
        raise ValueError("missing CRPQ metrics")
    counters = dict(line.split(",", 1) for line in metrics.splitlines() if "," in line)
    columns = [int(v[1:]) for v in order.split(",")]
    start = monotonic()
    answer = set()
    for row in rows.splitlines():
        binding = list(map(int, row.split()))
        if len(binding) != len(columns):
            raise ValueError("native binding width mismatch")
        value = project(plan["query_input"], columns, binding)
        if value is not None:
            answer.add(value)
    project_s = monotonic()-start
    actual = {k: deepcopy(plan[k]) for k in ("operators", "channels", "root", "dependency_order", "result")}
    by_id = {op["id"]: op for op in actual["operators"]}
    for edge in actual["channels"]:
        mat = by_id[edge["to"]]
        if mat["operator"] == "MAT":
            walk = by_id[edge["from"]]
            side = dict((r[1],r[2]) for r in relations)["a"+str(walk["id"])]
            mat["contract"]["read_keys"] = [walk["attributes"]["output"][int(side=="in")]]
    query_ms = float(counters["gpu_query_ms"])
    return dict(reply, status="ok", actual_plan=actual, native_trace=traces,
                answer=sorted(map(list,answer)), native_query_ms=query_ms,
                process_seconds=elapsed, projection_seconds=project_s,
                execution_seconds=query_ms/1000+project_s)
