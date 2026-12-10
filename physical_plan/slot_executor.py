"""Explicit host slot scheduler with cuRPQ GPU traversal and WCOJ services."""
from collections import defaultdict
import re
import resource
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

from .optimizer.reference import join


def _native_address_space():
    _, hard = resource.getrlimit(resource.RLIMIT_AS)
    resource.setrlimit(resource.RLIMIT_AS, (hard, hard))


class SlotRun:
    def __init__(self, plan, graph, bin_dir, timeout, labels, native_args=()):
        self.native_args = native_args
        self.p = plan
        self.graph = graph
        self.bin_dir = bin_dir
        self.labels = labels
        self.deadline = monotonic() + timeout
        self.vertices = set()
        for line in Path(graph).read_text().splitlines():
            if line.strip() and not line.startswith("#"):
                a, _, b = line.split()
                self.vertices.update((int(a), int(b)))
        self.ops = {o["id"]: o for o in plan["operators"]}
        self.inputs = defaultdict(list)
        for edge in plan["channels"]:
            self.inputs[edge["to"]].append(edge)
        self.full = {}
        self.by_key = defaultdict(dict)
        self.trace = []
        self.syntax = plan["syntax"]
        self.terms = plan["query_input"]["port_columns"]

    def native(self, name, args):
        begin = monotonic()
        proc = subprocess.run([str(self.bin_dir / name), *map(str,args), *self.native_args], text=True,
                              capture_output=True, timeout=max(.001,self.deadline-monotonic()),
                              preexec_fn=_native_address_space)
        if proc.returncode:
            raise ValueError(proc.stderr[-1800:])
        self.trace.append(dict(service=name, process_seconds=monotonic()-begin,
                               stdout_bytes=len(proc.stdout.encode()),
                               query_ms=re.findall(r"(?:query_ms=|gpu_query_ms,)([0-9.eE+-]+)", proc.stderr+proc.stdout),
                               initial_lgf_ms=re.findall(r"(?:plan_initial_lgf_input_ms=|lgf_load_ms,)([0-9.eE+-]+)",proc.stderr+proc.stdout)))
        return proc.stdout, proc.stderr

    def expr(self, i):
        s = self.syntax[i]
        k = s["kind"]
        parts = [self.expr(j) for j in s["children"]]
        if k == "label":
            if not re.fullmatch(r"[\w:-]+", s["label"]):
                raise ValueError("unsupported literal label")
            return "["+s["label"]+"]"
        if k == "reference":
            return parts[0]
        if k in ("+","?","*"):
            return "("+parts[0]+")"+k
        if k not in ("/","|"):
            raise ValueError("invalid path syntax")
        return "("+("|" if k=="|" else "").join(parts)+")"

    def walk(self, slot, i, direction, seeds):
        if seeds is not None:
            seeds = set(seeds) & self.vertices
            if not seeds:
                return []
        args = ["--graph",self.graph,"--regex",self.expr(i),"--plan",direction,"--no-verify"]
        for v in sorted(seeds or ()):
            args.extend(["--target" if direction=="reverse" else "--source", v])
        out, log = self.native("curpq_gpu",args)
        self.trace.append(dict(slot=slot, gpu="walk", regex=self.expr(i), direction=direction,
                               seeds=None if seeds is None else sorted(seeds)))
        return [tuple(map(int,r.split())) for r in out.splitlines()]

    def gpu_join(self, slot, tables, schemas, order):
        if any(not t for t in tables):
            return []
        with TemporaryDirectory() as tmp:
            graph = Path(tmp)/"relations.tsv"
            plan = Path(tmp)/"join.tsv"
            names = ",".join("v"+str(k) for k in order)
            lines = ["planir\t1","type\tcrpq","output\tcollect","variables\t"+names,"order\t"+names]
            with graph.open("w") as f:
                for n,(table,cols) in enumerate(zip(tables,schemas)):
                    a,b=cols
                    for row in table:
                        print(row[a],f"r{n}",row[b],file=f)
                    lines += [f"atom\ta{n}\ta{n}\tv{a}\tv{b}\t[r{n}]\tforward",
                              f"materialize\ta{n}\t"+("out" if order.index(a)<=order.index(b) else "in")]
            plan.write_text("\n".join(lines)+"\n")
            out,log=self.native("curpq_crpq_gpu",["--graph",graph,"--plan-file",plan,"--print-results"])
            head=next(x for x in log.splitlines() if x.startswith("[planir-actual]"))
            self.trace.append(dict(slot=slot,gpu="wcoj",native=head))
            return [dict(zip(order,map(int,row.split()))) for row in out.split("metric,value")[0].splitlines()]

    def evaluate(self,j,request=None):
        op=self.ops[j]
        cfg=op["attributes"]
        kind=op["operator"]
        cols=cfg["output"]
        def restrict(rows):
            if request is None or request[0] not in cols:
                return rows
            return [r for r in rows if r[request[0]] in request[1]]
        if j in self.full:
            return restrict(self.full[j])
        def read(edge,demand=None):
            mapping=edge["mapping"]
            key=next((a for a,b in mapping if demand and b==demand[0]),None)
            rows=self.evaluate(edge["from"],(key,demand[1]) if key is not None else None)
            return [{b:r[a] for a,b in mapping} for r in rows]
        edges=self.inputs[j]
        self.trace.append(dict(slot=j,operator=kind,request_keys=None if not request else len(request[1])))
        if kind=="MAT" and cfg["mode"]=="full" and request:
            return restrict(self.evaluate(j))
        if kind=="MAT" and cfg["mode"]=="keyed" and request:
            key,keys=request
            cache=self.by_key[j]
            missing=keys-cache.keys()
            if missing:
                part=read(edges[0],(key,missing))
                for v in missing:
                    cache[v]=[r for r in part if r[key]==v]
            return [r for v in keys for r in cache[v]]
        tables=[] if kind=="FIX" else [read(e,request) for e in edges]
        if kind=="FIX":
            node=next(self.syntax[i] for i in op["components"] if self.syntax[i]["kind"] in ("*","+"))
            u,v=self.syntax[node["children"][0]]["endpoints"]
            reverse=cfg["direction"]=="reverse"
            if reverse: u,v=v,u
            delta={(x,x) for x in self.vertices}
            seen=set(delta) if node["kind"]=="*" else set()
            while delta:
                body=read(edges[0],(u,{b for _,b in delta}))
                index=defaultdict(set)
                for r in body: index[r[u]].add(r[v])
                delta={(a,c) for a,b in delta for c in index[b]}-seen
                seen.update(delta)
            rows=[dict(zip(node["endpoints"],(b,a) if reverse else (a,b))) for a,b in seen]
        elif kind=="WALK":
            rows=tables[0] if tables else [{}]
            roots=op["contract"]["roots"]
            parts=op["contract"].get("segments")
            if parts:
                start=cfg["start_segment"]
                order=list(range(start,len(parts)))+list(reversed(range(start)))
                middle=[("segment",j,k) for k in range(len(parts)-1)]
                ports=[self.syntax[roots[0]]["endpoints"][0],*middle,self.syntax[roots[0]]["endpoints"][1]]
                steps=[(parts[k]["root"],parts[k]["direction"],ports[k:k+2],parts[k]["reuse"]) for k in order]
            elif cfg["direction"]=="bidirectional":
                root=self.syntax[roots[0]]
                if root["kind"]!="/": raise ValueError("bidirectional walk needs a concatenation pivot")
                steps=[(i,d,self.syntax[i]["endpoints"],False) for i,d in zip(root["children"],["forward","reverse"])]
            else:
                steps=[(i,d,self.syntax[i].get("endpoints"),False) for i,d in
                       zip(roots,cfg.get("directions",[cfg["direction"]]))]
            for i,d,uv,reuse in steps:
                if uv is None:
                    label=self.syntax[i]["label"]
                    rows=join([rows,[{cols[0]:v} for v in self.labels.get(label,[])]])
                    continue
                key=uv[int(d=="reverse")]
                seeds=None
                if rows and key in rows[0]: seeds={r[key] for r in rows}
                if request and key==request[0]: seeds=request[1] if seeds is None else seeds & request[1]
                if cfg["seed"]=="constant": seeds={self.terms[key]["value"]}
                if cfg["direction"]=="bidirectional": seeds=None
                pairs=self.walk(j,i,d,seeds) if rows else []
                if reuse:
                    pairs=set(pairs)
                    self.trace.append(dict(slot=j,relation="segment",root=i,cached_pairs=len(pairs)))
                rows=join([rows,[dict(zip(uv,(a,b))) for a,b in pairs if uv[0]!=uv[1] or a==b]])
        elif kind=="JOIN":
            if cfg["implementation"]=="wcoj":
                rows=self.gpu_join(j,tables,[[b for _,b in e["mapping"]] for e in edges],cfg["variable_order"])
            else: rows=join(tables)
        elif kind=="UNION": rows=[r for t in tables for r in t]
        elif kind=="MAT": rows=tables[0]
        else: raise ValueError(kind)
        for col in cols:
            term=self.terms[col]
            if term["kind"] in ("integer","string"):
                rows=[r for r in rows if r[col]==term["value"]]
        for i in op["filters"]:
            s=self.syntax[i]
            if s["kind"]=="node_label":
                rows=[r for r in rows if r[s["subject"]] in self.labels.get(s["label"],[])]
            else:
                a,b=s["arguments"]
                rows=[r for r in rows if (r.get(a,self.terms[a]["value"])==r.get(b,self.terms[b]["value"]))==(s["kind"]=="=")]
        rows=[dict(zip(cols,r)) for r in {tuple(r[k] for k in cols) for r in rows}]
        if request is None: self.full[j]=rows
        return restrict(rows)

    def run(self):
        start=monotonic()
        result=self.p["result"]
        rows=self.evaluate(self.p["root"])
        answer=sorted({tuple(r[k] for k in result["columns"]) for r in rows})
        actual={k:self.p[k] for k in ("root","channels","result","operators","dependency_order")}
        return dict(plan_id=self.p["plan_id"],status="ok",actual_plan=actual, actions=self.trace,
                    backend="cuRPQ GPU primitives with host slot scheduling",
                    timing_scope="multi-process host orchestration wall clock",
                    valid_for_native_timing=False,
                    execution_seconds=monotonic()-start,
                    answer=list(map(list,answer)) if result["mode"]=="rows" else len(answer))
