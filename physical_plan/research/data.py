"""Input snapshots, independent answers and versioned evidence for measured samples."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from physical_plan.optimizer.reference import Graph
from .backend import fingerprint
from .representation import build_layout, STATS
from .representation_reference import logical_result


@contextmanager
def _new_text_file(path):
    """Publish a complete immutable file. Concurrent attempts cannot overwrite it."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        "w", encoding="utf8", dir=path.parent, delete=False
    ) as f:
        name = f.name
        try:
            yield f
            f.flush()
            os.fsync(f.fileno())
        except BaseException:
            os.unlink(name)
            raise
    try:
        os.link(name, path)
    finally:
        os.unlink(name)


def write_json(path, obj):
    with _new_text_file(path) as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
        f.write("\n")


def write_planir(path, request):
    if not request or request.get("format") != "curpq-native-request-v1":
        raise ValueError("this plan has no native PlanIR file")
    with _new_text_file(path) as f:
        f.write(request["planir"])


def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf8"))


def file_hash(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def data_rows(path, width):
    with open(path, encoding="utf8") as f:
        for line_no, line in enumerate(f, 1):
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            fields = line.split()
            if len(fields) != width:
                raise ValueError(f"{path}:{line_no}: expected {width} fields")
            yield fields


def snapshot(graph, *, vertex_labels=None, vertices=None, lgf=None, scratch=None):
    """External-memory exact label statistics on distinct directed edges."""
    paths = {
        k: str(Path(v).resolve())
        for k, v in (
            ("graph", graph),
            ("vertex_labels", vertex_labels),
            ("vertices", vertices),
            ("lgf", lgf),
        )
        if v
    }
    hashes = {k: file_hash(p) for k, p in paths.items()}
    with tempfile.TemporaryDirectory(dir=scratch) as tmp, sqlite3.connect(
        Path(tmp) / "stats.db"
    ) as db:
        db.execute(
            "CREATE TABLE edge(l TEXT, a INTEGER, b INTEGER, PRIMARY KEY(l,a,b)) WITHOUT ROWID"
        )
        db.executemany(
            "INSERT OR IGNORE INTO edge VALUES(?,?,?)",
            ((l, int(a), int(b)) for a, l, b in data_rows(graph, 3)),
        )
        db.execute("CREATE INDEX by_dest ON edge(l,b)")
        stats = {}
        for l, count, loops in db.execute(
            "SELECT l,count(*),sum(a=b) FROM edge GROUP BY l"
        ):
            values = []
            for col in ("a", "b"):
                q = f"SELECT count(*) deg FROM edge WHERE l=? GROUP BY {col}"
                size = db.execute("SELECT count(*) FROM (" + q + ")", (l,)).fetchone()[
                    0
                ]
                offset = (95 * size + 99) // 100 - 1
                pct = db.execute(
                    q + " ORDER BY deg LIMIT 1 OFFSET ?", (l, offset)
                ).fetchone()[0]
                values.append((size, pct))
            stats[l] = dict(
                zip(
                    STATS,
                    (
                        count,
                        values[0][0],
                        values[1][0],
                        values[0][1],
                        values[1][1],
                        loops,
                    ),
                )
            )
        db.execute(
            "CREATE TABLE vertex(v INTEGER PRIMARY KEY, label TEXT, conflict INTEGER DEFAULT 0)"
        )
        db.execute("INSERT OR IGNORE INTO vertex(v) SELECT a FROM edge")
        db.execute("INSERT OR IGNORE INTO vertex(v) SELECT b FROM edge")
        if "vertex_labels" in paths:
            db.executemany(
                "INSERT INTO vertex(v,label) VALUES(?,?) ON CONFLICT(v) DO UPDATE SET "
                "conflict = vertex.conflict OR (vertex.label IS NOT NULL AND vertex.label != excluded.label), "
                "label = excluded.label",
                ((int(v), label) for v, label in data_rows(paths["vertex_labels"], 2)),
            )
        native_vertices = db.execute("SELECT count(*) FROM vertex").fetchone()[0]
        if "vertices" in paths:
            db.executemany(
                "INSERT OR IGNORE INTO vertex(v) VALUES(?)",
                ((int(v),) for v, in data_rows(paths["vertices"], 1)),
            )
        vertex_count, minimum, maximum, conflicts = db.execute(
            "SELECT count(*), min(v), max(v), coalesce(sum(conflict),0) FROM vertex"
        ).fetchone()
    return dict(
        format="rpq-graph-snapshot-v1",
        paths=paths,
        hashes=hashes,
        graph_id=fingerprint(hashes),
        label_stats=stats,
        vertices=vertex_count,
        extra_vertex_count=vertex_count - native_vertices,
        native_domain=dict(
            uint32=not vertex_count or 0 <= minimum <= maximum < 2**32,
            conflicting_vertex_labels=conflicts,
        ),
        stats_id=fingerprint(stats),
    )


def check_snapshot(meta, verify=True):
    if meta["format"] != "rpq-graph-snapshot-v1" or meta["graph_id"] != fingerprint(
        meta["hashes"]
    ):
        raise ValueError("graph snapshot identity mismatch")
    if meta.get("stats_id") != fingerprint(meta["label_stats"]):
        raise ValueError("graph statistics checksum mismatch")
    if verify and {k: file_hash(p) for k, p in meta["paths"].items()} != meta["hashes"]:
        raise ValueError("graph/index files changed since registration")


def with_native_domain(meta):
    """Upgrade a pre-domain-check snapshot in memory once per native collection."""
    if "native_domain" in meta:
        return meta
    checked = snapshot(**meta["paths"])
    if checked["graph_id"] != meta["graph_id"]:
        raise ValueError("graph files changed since registration")
    return {**meta, "native_domain": checked["native_domain"]}


def layout_for(source, meta=None):
    if meta is None:
        return build_layout(source)
    check_snapshot(meta, verify=False)
    plain = build_layout(source)
    known = {
        l: meta["label_stats"].get(l, {k: None if "p95" in k else 0 for k in STATS})
        for l, k in zip(plain.labels, plain.kinds)
        if k == "LABEL"
    }
    return build_layout(source, label_stats=known)


def rows_digest(sorted_rows):
    h = hashlib.sha256()
    num = 0
    for r in sorted_rows:
        h.update((json.dumps(list(r), separators=(",", ":")) + "\n").encode())
        num += 1
    return dict(count=num, sha256=h.hexdigest())


def oracle(layout, meta):
    check_snapshot(meta)
    paths = meta["paths"]
    labels = {}
    if "vertex_labels" in paths:
        for v, label in data_rows(paths["vertex_labels"], 2):
            labels.setdefault(label, set()).add(int(v))
    vertices = (
        (int(v) for v, in data_rows(paths["vertices"], 1))
        if "vertices" in paths
        else ()
    )
    g = Graph(
        ((int(a), l, int(b)) for a, l, b in data_rows(paths["graph"], 3)),
        vertices,
        labels,
    )
    answer = rows_digest(sorted(logical_result(layout, g)))
    return dict(
        graph_id=meta["graph_id"],
        query_id=fingerprint(layout.source),
        level="A",
        method="whole-atom-thompson-product-and-natural-join",
        **answer,
    )


def template_signature(l):
    """Alpha-normalized ordered occurrences, sharing of logical labels and ports."""
    label_role = {}
    labels = [
        label_role.setdefault(label, len(label_role)) if label else None
        for label in l.labels
    ]
    return fingerprint(
        [
            l.kinds,
            labels,
            l.inverse,
            l.children,
            l.endpoints,
            l.predicates,
            [t["kind"] for t in l.ports],
            l.roots,
            l.output,
        ]
    )


def read_training_records(paths):
    """Admit only native runs with linked task, oracle and matching protocol evidence."""
    from .train import TrainingExample
    from .backend import reload_task

    examples = []
    tasks, layouts, run_ids = {}, {}, set()
    for path in paths:
        for record_path in sorted(Path(path).rglob("run.json")):
            rec = read_json(record_path)
            if rec.get("format") != "rpq-native-run-v1" or not rec.get("eligible"):
                continue
            task = read_json(record_path.parent / "task.json")
            task_hash = fingerprint(task)
            if rec["task_sha256"] != task_hash or rec["plan_id"] != task["plan_id"]:
                raise ValueError(f"{record_path}: task identity mismatch")
            if task_hash not in tasks:
                l, p = reload_task(task)
                shared = layouts.setdefault(fingerprint(task["layout"]), l)
                tasks[task_hash] = shared, p
            l, p = tasks[task_hash]
            if rec["run_id"] in run_ids:
                raise ValueError(
                    f"{record_path}: duplicate run ID or overlapping roots"
                )
            run_ids.add(rec["run_id"])
            if rec.get("backend_class", "curpq-native-gpu") != "curpq-native-gpu":
                raise ValueError(f"{record_path}: non-native record marked eligible")
            if rec["protocol"] == "native-process-and-distinct-v1":
                if (
                    task["output"] == "collect"
                    and (task["native"] or {}).get("kind") == "rpq"
                ):
                    continue  # also exclude historical runs with a forced CPU oracle
                if (task["native"] or {}).get("format") != "curpq-native-request-v1":
                    raise ValueError(
                        f"{record_path}: native task lacks traceable PlanIR"
                    )
            elif rec["protocol"] == "pilot-interface-output-ready-v2":
                from .pilot import execution_matches

                preflight = read_json(record_path.parent / "check-reply.json")
                reply = read_json(record_path.parent / "run-reply.json")
                if (
                    rec["status"] != "ok"
                    or reply["status"] != "ok"
                    or any(
                        e["plan_id"] != task["plan_id"]
                        or e["graph_id"] != rec["graph_id"]
                        for e in (preflight, reply)
                    )
                    or rec["physical_signature"] != reply["physical_signature"]
                    or rec["engine_build"] != reply["engine_build"]
                    or not execution_matches(preflight, reply)
                    or rec["seconds"]
                    != reply["timings"]["exec_ms_excl_initial_lgf"] / 1000
                ):
                    raise ValueError(f"{record_path}: invalid P0 execution evidence")
            elif rec["protocol"] != "whole-task-process-to-distinct-v1":
                raise ValueError(f"{record_path}: unknown measurement protocol")
            truth = rec["oracle"]
            if (
                truth["level"] not in ("A", "B")
                or truth["query_id"] != fingerprint(l.source)
                or truth["graph_id"] != rec["graph_id"]
                or not rec["preflight"]
                or (truth["level"] == "B" and task["output"] != "count")
            ):
                raise ValueError(f"{record_path}: invalid eligibility evidence")
            if rec["status"] == "ok":
                if not rec["physical_match"] or not answer_matches(
                    rec["answer"], truth, task["output"]
                ):
                    raise ValueError(f"{record_path}: verification evidence mismatch")
            elif rec["status"] not in ("timeout", "oom"):
                raise ValueError(f"{record_path}: incorrect status for training")
            resources = rec["resource_class"]
            group = fingerprint(
                [
                    rec["graph_id"],
                    truth["query_id"],
                    rec["engine_id"],
                    rec["protocol"],
                    task["output"],
                    resources,
                    rec["deadline_s"],
                    rec["environment"].get("budget_gib"),
                    rec.get("gpu_uuid"),
                    rec.get("pair_limit"),
                ]
            )
            examples.append(
                TrainingExample(
                    l,
                    p.M,
                    p.U,
                    rec["environment"],
                    rec["deadline_s"],
                    rec["status"],
                    rec.get("seconds"),
                    rec.get("peak_workspace_bytes"),
                    rec.get("materialized_payload_bytes"),
                    group,
                    rec["plan_id"],
                    rec["family"],
                    rec["run_id"],
                    fingerprint([rec["engine_id"], rec["protocol"], task["output"]]),
                    task["output"],
                )
            )
    return examples


def answer_matches(answer, truth, mode):
    if (
        answer.get("count") != truth.get("count")
        or type(answer.get("count")) is not int
    ):
        return False
    if mode == "count":
        return truth.get("level") in ("A", "B")
    return (
        truth.get("level") == "A"
        and bool(answer.get("sha256"))
        and answer["sha256"] == truth.get("sha256")
    )
