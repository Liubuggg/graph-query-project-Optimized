"""Native process submission, independent projected answers and append-only evidence."""
import json
import math
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import tempfile
import time
from uuid import uuid4

from .backend import fingerprint, reload_task
from .data import (
    answer_matches,
    check_snapshot,
    file_hash,
    layout_for,
    rows_digest,
    write_json,
    with_native_domain,
)


def _fnv(text):
    val = 14695981039346656037
    for byte in text.encode():
        val = ((val ^ byte) * 1099511628211) & ((1 << 64) - 1)
    return f"{val:016x}"


def trace_matches(native, log):
    """Bind observed query hash, order, individual waves and relation directions to the request."""
    if native["format"] != "curpq-native-request-v1":
        return False  # boundary CLI does not echo pair expressions/diagonal policy in an actual plan
    emitted = native["planir"]
    parsed = [r.split("\t") for r in emitted.splitlines()]
    selected = {r[0]: r[1] for r in parsed}

    def records(tag):
        return [
            dict(re.findall(r"(\w+)=([^\s]*)", row))
            for row in log.splitlines()
            if row.startswith("[" + tag + "] ")
        ]

    digest = _fnv(
        emitted
    )  # adapter emits normalization order (including sorted materializations)
    if not any(
        r.get("hash") == digest and r.get("heuristic") == "disabled"
        for r in records("planir")
    ):
        return False
    actual = [r for r in records("planir-actual") if r.get("hash") == digest]
    if len(actual) != 1:
        return False
    actual = actual[0]
    if native["kind"] == "rpq":
        segments = [r for r in parsed if r[0] == "segment"]
        if (
            actual.get("traversal") != selected["plan"]
            or actual.get("start_segment") != selected.get("start-segment", "0")
            or actual.get("segment_order") != ",".join(r[1] for r in segments)
        ):
            return False
        return records("planir-actual-segment") == [
            dict(id=r[1], regex=r[2], direction=r[3], policy=r[4]) for r in segments
        ]
    atoms = [r for r in parsed if r[0] == "atom"]
    material = {r[1]: r[2] for r in parsed if r[0] == "materialize"}
    directions = actual.get("relations", "").split(",")
    if (
        actual.get("variable_order") != selected["order"]
        or actual.get("atom_order") != ",".join(r[1] for r in atoms)
        or sorted(directions) != sorted(k + ":" + v for k, v in material.items())
    ):
        return False
    expected = []
    for _, name, key, src, dst, expr, mode, *pieces in atoms:
        wave, start, segments = {
            "forward": ("0", "0", "root:out:inline"),
            "reverse": ("1", "0", "root:in:inline"),
            "start-middle": ("3", "1", "left:in:inline,right:out:inline"),
        }[mode]
        expected.append(
            dict(
                id=name,
                result_key=key,
                source=src,
                destination=dst,
                wave_kind=wave,
                start_segment=start,
                segments=segments,
            )
        )
    return records("planir-actual-atom") == expected


def _answer(native, layout, stdout, stderr, scratch, expires):
    """Use disk-backed DISTINCT, including empty- and repeated-column projections."""
    crpq = native["kind"] == "crpq"
    collect = native["output_mode"] == "collect"
    cols = native["columns"]
    positions = [cols.index(c) for c in layout.output] if collect else []
    keys = [f"k{i}" for i in range(len(positions))] or ["truth"]
    raw_rows = 0
    metrics = {}
    count_match = re.search(r"\bresults=(\d+)", stderr)
    with sqlite3.connect(scratch) as db:
        db.execute(
            "CREATE TABLE answer("
            + ",".join(k + " INTEGER NOT NULL" for k in keys)
            + ", PRIMARY KEY("
            + ",".join(keys)
            + ")) WITHOUT ROWID"
        )
        insert = (
            "INSERT OR IGNORE INTO answer VALUES(" + ",".join("?" for _ in keys) + ")"
        )
        batch = []
        in_metrics = False
        with stdout.open() as f:
            for line in f:
                if raw_rows % 1024 == 0 and time.monotonic() > expires:
                    raise TimeoutError("answer projection deadline")
                if crpq and line.strip() == "metric,value":
                    in_metrics = True
                elif in_metrics:
                    k, sep, v = line.strip().partition(",")
                    if sep:
                        metrics[k] = v
                elif line.strip():
                    if not collect:
                        raise ValueError("unexpected result rows in count protocol")
                    row = tuple(map(int, line.split()))
                    if len(row) != len(cols) or any(
                        a != b
                        for c, a, b in zip(
                            cols, row, (row[cols.index(col)] for col in cols)
                        )
                    ):
                        raise ValueError("raw row violates declared output columns")
                    batch.append(
                        tuple(row[i] for i in positions) if positions else (1,)
                    )
                    raw_rows += 1
                    if len(batch) >= 4096:
                        db.executemany(insert, batch)
                        batch.clear()
        if batch:
            db.executemany(insert, batch)
        count = (
            int(metrics["result_rows"])
            if crpq
            else int(count_match[1])
            if count_match
            else None
        )
        if count is None or collect and count != raw_rows:
            raise ValueError("native result count differs from raw output")
        if not collect:
            return {"count": count}, metrics, 0.0
        db.commit()
        projection_end = time.monotonic()
        if projection_end > expires:
            raise TimeoutError("answer projection deadline")
        ordered = db.execute("SELECT * FROM answer ORDER BY " + ",".join(keys))
        result = rows_digest(ordered if positions else (() for _ in ordered))
        return result, metrics, time.monotonic() - projection_end


def gpu_snapshot(uuid):
    """Record actual prior utilization and free memory on the selected physical device."""
    if not uuid:
        return {}
    result = subprocess.run(
        [
            "nvidia-smi",
            "-i",
            uuid,
            "--query-gpu=uuid,memory.free,utilization.gpu",
            "--format=csv,noheader,nounits",
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    ident, free, util = [v.strip() for v in result.stdout.strip().split(",")]
    if ident != uuid:
        raise ValueError("expected full GPU UUID for resource snapshot")
    return dict(free_gib=float(free) / 1024, utilization=float(util) / 100)


def validate_oracle(oracle, graph_id, source):
    if (
        oracle.get("graph_id") != graph_id
        or oracle.get("query_id") != fingerprint(source)
        or oracle.get("level") not in ("A", "B", "C", "D")
        or not oracle.get("method")
    ):
        raise ValueError("expected an oracle attributed to this graph and query")
    if oracle["level"] in ("A", "B") and (
        type(oracle.get("count")) is not int or oracle["count"] < 0
    ):
        raise ValueError("independent answer requires an exact nonnegative count")
    if oracle["level"] == "A" and not re.fullmatch(
        "[0-9a-f]{64}", oracle.get("sha256", "")
    ):
        raise ValueError("independent set answer requires canonical SHA-256")


def run_task(
    task,
    snapshot,
    oracle,
    destination,
    *,
    bin_dir,
    family,
    deadline=900.0,
    gpu_uuid=None,
    pair_limit=64000000,
    resource_class="default",
    engine_args=None,
    verified_snapshot=False,
):
    """One immutable attempt directory; failed, unsupported and unverified runs stay auditable."""
    if (
        not family
        or not resource_class
        or not math.isfinite(deadline)
        or deadline <= 0
        or pair_limit < 1
    ):
        raise ValueError("invalid run protocol")
    l, _ = reload_task(task)
    check_snapshot(snapshot, verify=not verified_snapshot)
    if fingerprint(layout_for(l.source, snapshot).label_stats) != fingerprint(
        l.label_stats
    ):
        raise ValueError("task graph statistics disagree with the registered graph")
    validate_oracle(oracle, snapshot["graph_id"], l.source)
    attempt = Path(destination)
    attempt.mkdir(parents=True, exist_ok=False)
    write_json(attempt / "task.json", task)
    native = task["native"]
    rec = dict(
        format="rpq-native-run-v1",
        task_sha256=fingerprint(task),
        plan_id=task["plan_id"],
        run_id=uuid4().hex,
        graph_id=snapshot["graph_id"],
        family=family,
        deadline_s=deadline,
        resource_class=resource_class,
        protocol="native-process-and-distinct-v1",
        eligible=False,
        preflight=False,
        physical_match=False,
        oracle=oracle,
        environment={},
        status="unsupported",
        started_unix=time.time(),
    )
    try:
        if native is None:
            rec["reason"] = task["unsupported"]
            return rec
        domain = with_native_domain(snapshot)["native_domain"]
        if not domain["uint32"]:
            rec["reason"] = "native vertex identifiers must fit uint32"
            return rec
        if domain["conflicting_vertex_labels"] and "NODE_LABEL" in l.kinds:
            rec["reason"] = "native graph loader keeps only the last label per vertex"
            return rec
        if snapshot.get("extra_vertex_count", 0):
            rec[
                "reason"
            ] = "extra isolated vertices cannot be supplied to the native graph loader"
            return rec
        kind = native["kind"]
        files = snapshot["paths"]
        binary = Path(bin_dir).resolve() / (
            "curpq_gpu" if kind == "rpq" else "curpq_crpq_gpu"
        )
        knobs = engine_args or {}
        allowed = {
            "threads",
            "static-hop",
            "block-width",
            "blocks-per-launch",
            "batch-size",
            "stack-capacity",
            "slice-byte-threshold",
            "ur-buffer-bytes",
            "input-buffer-bytes",
            "segment-buffer-bytes",
        }
        if any(
            k not in allowed or type(v) is not int or v <= 0 for k, v in knobs.items()
        ):
            raise ValueError("unrecognized numeric runtime setting")
        common = [arg for k, v in sorted(knobs.items()) for arg in ("--" + k, str(v))]
        # Both native programs together define the engine for cross-plan comparisons.
        binaries = {
            name: file_hash(Path(bin_dir) / name)
            for name in ("curpq_gpu", "curpq_crpq_gpu")
            if (Path(bin_dir) / name).is_file()
        }
        if binary.name not in binaries:
            raise FileNotFoundError(binary)
        rec.update(
            engine_id=fingerprint([binaries, knobs]),
            binaries=binaries,
            configuration=knobs,
        )
        env = os.environ.copy()
        if gpu_uuid:
            env["CUDA_VISIBLE_DEVICES"] = gpu_uuid
        args = [str(binary), *common]
        if native["format"] == "curpq-native-request-v1":
            path = (attempt / "plan.tsv").resolve()
            path.write_text(native["planir"], encoding="utf8")
            args += ["--graph", files["graph"], "--plan-file", str(path)]
            if "lgf" in files:
                args += ["--lgf", files["lgf"]]
            if "vertex_labels" in files:
                args += ["--vertex-labels", files["vertex_labels"]]
            if kind == "crpq" and native["output_mode"] == "collect":
                args.append("--print-results")
            pre = subprocess.run(
                args + ["--validate-plan"],
                capture_output=True,
                text=True,
                timeout=30,
                env=env,
            )
            (attempt / "check.log").write_text(pre.stderr + pre.stdout)
            if pre.returncode:
                rec.update(
                    status="unsupported"
                    if "UNSUPPORTED_OPERATOR" in pre.stderr
                    else "preflight_error",
                    reason=pre.stderr[-1200:],
                )
                return rec
        else:
            if "lgf" not in files:
                rec["reason"] = "boundary argv needs registered prepared LGF"
                return rec
            args += [
                "--lgf",
                files["lgf"],
                "--lgf-only",
                "--no-verify",
                "--plan",
                "forward",
                "--output",
                "collect",
                *native["arguments"],
            ]
            if "--candidate-driver" in args:
                args += ["--plan-max-intermediate-pairs", str(pair_limit)]
        rec["preflight"] = True
        write_json(attempt / "command.json", args)
        rec.update(
            environment=gpu_snapshot(gpu_uuid),
            gpu_uuid=gpu_uuid,
            snapshot_unix=time.time(),
            pair_limit=pair_limit,
        )
        start = time.monotonic()
        stdout = attempt / "stdout.log"
        stderr = attempt / "stderr.log"
        with stdout.open("wb") as out, stderr.open("wb") as err:
            try:
                result = subprocess.run(
                    args, stdout=out, stderr=err, env=env, timeout=deadline
                )
            except subprocess.TimeoutExpired:
                rec.update(status="timeout", process_seconds=time.monotonic() - start)
                return rec
        rec["process_seconds"] = time.monotonic() - start
        log = stderr.read_text(errors="replace")
        if result.returncode:
            oom = re.search(
                r"cudaErrorMemoryAllocation|CUDA_ERROR_OUT_OF_MEMORY|cudaMalloc[^\n]*out of memory",
                log,
                re.I,
            )
            rec.update(status="oom" if oom else "engine_error", reason=log[-1200:])
            return rec
        rec["physical_match"] = trace_matches(native, log)
        with tempfile.TemporaryDirectory(dir=attempt) as tmp:
            answer, metrics, audit_s = _answer(
                native, l, stdout, log, Path(tmp) / "rows.db", start + deadline
            )
        rec.update(
            answer=answer,
            seconds=time.monotonic() - start - audit_s,
            native_metrics=metrics,
            answer_audit_seconds=audit_s,
        )
        if not answer_matches(answer, oracle, task["output"]):
            rec["status"] = (
                "incorrect"
                if oracle["level"] in ("A", "B")
                and (task["output"] == "count" or oracle["level"] == "A")
                else "unverified_answer"
            )
        elif not rec["physical_match"]:
            rec["status"] = "unverified_physical_trace"
        else:
            rec["status"] = "ok"
    except TimeoutError as exc:
        rec.update(status="timeout", reason=str(exc))
    except (
        OSError,
        subprocess.SubprocessError,
        ValueError,
        KeyError,
        sqlite3.Error,
    ) as exc:
        rec.update(status="error", reason=str(exc))
    finally:
        rec["eligible"] = bool(
            rec["preflight"]
            and oracle["level"] in ("A", "B")
            and (task["output"] == "count" or oracle["level"] == "A")
            and native is not None
            and native["format"] == "curpq-native-request-v1"
            and not (native["kind"] == "rpq" and task["output"] == "collect")
            and rec["status"] in ("ok", "timeout", "oom")
        )
        write_json(attempt / "run.json", rec)
    return rec
