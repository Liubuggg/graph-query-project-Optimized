"""File protocol for cuRPQ backends that consume the complete research task DAG."""
from pathlib import Path
import math
import os
import signal
import subprocess
import time
from uuid import uuid4

from .backend import fingerprint, reload_task
from .data import (
    answer_matches,
    check_snapshot,
    file_hash,
    layout_for,
    read_json,
    rows_digest,
    write_json,
)
from .runner import gpu_snapshot, validate_oracle
from .pilot import PROTOCOL as PILOT_PROTOCOL, checked_signature, execution_matches


def execute(
    task,
    meta,
    truth,
    destination,
    *,
    executable,
    family,
    deadline=900.0,
    gpu_uuid=None,
    budget_gib=None,
    resource_class="default",
    backend_class="curpq-native-gpu",
    verified_snapshot=False,
    host_row_limit=None,
    expected_physical_signature=None,
):
    """Call check/run, verify the engine's executed program and projected answer.

    stdout/stderr go to attempt-local files. The executable writes reply.json
    atomically before exiting. Wall time uses one process returning the final
    answer. Audit I/O after process exit is outside the supervised interval.
    """
    layout, _ = reload_task(task)
    check_snapshot(meta, verify=not verified_snapshot)
    if layout.label_stats != layout_for(layout.source, meta).label_stats:
        raise ValueError("stale plan graph statistics")
    if (
        not family
        or not math.isfinite(deadline)
        or deadline <= 0
        or budget_gib is not None
        and (not math.isfinite(budget_gib) or budget_gib <= 0)
        or backend_class not in ("curpq-native-gpu", "reference")
    ):
        raise ValueError("invalid resource or backend configuration")
    validate_oracle(truth, meta["graph_id"], layout.source)
    dest = Path(destination).resolve()
    dest.mkdir(parents=True, exist_ok=False)
    binary = Path(executable).resolve()
    task_file = dest / "task.json"
    write_json(task_file, task)
    context = dict(
        format="three-matrix-context-v1",
        paths=meta["paths"],
        graph_id=meta["graph_id"],
        deadline_s=deadline,
        budget_gib=budget_gib,
        gpu_uuid=gpu_uuid,
        backend_class=backend_class,
    )
    write_json(dest / "context.json", context)
    rec = dict(
        format="rpq-native-run-v1",
        task_sha256=fingerprint(task),
        graph_id=meta["graph_id"],
        plan_id=task["plan_id"],
        oracle=truth,
        family=family,
        run_id=uuid4().hex,
        resource_class=resource_class,
        deadline_s=deadline,
        backend_class=backend_class,
        environment={},
        gpu_uuid=gpu_uuid,
        protocol="whole-task-process-to-distinct-v1",
        status="error",
        eligible=False,
        preflight=False,
        physical_match=False,
    )
    phase = "check"
    pilot = "execution_interfaces" in task
    if host_row_limit is not None and not pilot:
        raise ValueError("host_row_limit requires a P0 pilot task")
    if pilot:
        rec["protocol"] = PILOT_PROTOCOL
    try:
        env = os.environ.copy()
        if gpu_uuid:
            env["CUDA_VISIBLE_DEVICES"] = gpu_uuid
        rec["environment"] = gpu_snapshot(gpu_uuid)
        executable_hash = file_hash(binary)
        for phase in ("check", "run"):
            reply_path = dest / (phase + "-reply.json")
            args = [
                str(binary),
                phase,
                "--task",
                str(task_file),
                "--context",
                str(dest / "context.json"),
                "--reply",
                str(reply_path),
                "--rows",
                str(dest / "rows.tsv"),
            ]
            if pilot and host_row_limit is not None:
                args.extend(["--host-row-limit", str(host_row_limit)])
            with (dest / (phase + ".stdout")).open("wb") as out, (
                dest / (phase + ".stderr")
            ).open("wb") as err:
                t0 = time.monotonic()
                if pilot and phase == "run":
                    # The backend owns the native deadline. Keep a separate
                    # watchdog for wrapper failures and reap its subprocesses.
                    with subprocess.Popen(
                        args, stdout=out, stderr=err, env=env, start_new_session=True
                    ) as proc:
                        try:
                            proc.wait(timeout=deadline + 60)
                        except subprocess.TimeoutExpired:
                            try:
                                os.killpg(proc.pid, signal.SIGKILL)
                            except ProcessLookupError:
                                pass
                            proc.wait()
                            raise
                else:
                    proc = subprocess.run(
                        args,
                        stdout=out,
                        stderr=err,
                        timeout=deadline if phase == "run" else 30,
                        env=env,
                    )
                elapsed = time.monotonic() - t0
            if proc.returncode:
                rec["status"] = phase + "_process_error"
                return rec
            rep = read_json(reply_path)
            if (
                rep.get("format") != "three-matrix-reply-v1"
                or rep.get("plan_id") != task["plan_id"]
                or rep.get("graph_id") != meta["graph_id"]
                or rep.get("backend_class") != backend_class
                or (not pilot and not rep.get("engine_build"))
            ):
                raise ValueError(
                    "executor reply does not identify this task, graph and engine"
                )
            if pilot:
                if (
                    rep.get("status") == "ok"
                    or phase == "run"
                    and rep.get("native_program")
                ):
                    signature = checked_signature(rep)
                    if (
                        expected_physical_signature is not None
                        and signature != expected_physical_signature
                    ):
                        raise ValueError(
                            "P0 physical signature differs from the checked candidate pool"
                        )
                    if rep.get("deadline_s") != deadline:
                        raise ValueError("P0 deadline differs from the requested value")
                    if (
                        phase == "run"
                        and rep["host_row_limit"] != preflight["host_row_limit"]
                    ):
                        raise ValueError("P0 host row limit changed after check")
                    rec["host_row_limit"] = rep["host_row_limit"]
                    rec["deadline_scope"] = rep["deadline_scope"]
                if phase == "check":
                    preflight = rep
                else:
                    engine = rep.get("engine_build")
                    if not isinstance(engine, str) or not engine.startswith("sha256:"):
                        raise ValueError("P0 run omitted the native binary identity")
                    rec["engine_build"] = engine
                    rec["engine_id"] = fingerprint(
                        [executable_hash, engine, backend_class]
                    )
                    rec["physical_signature"] = rep.get("physical_signature")
                    rec["last_native_activity"] = rep.get("last_native_activity")
                    rec["native_process_exited"] = rep.get("native_process_exited")
            elif phase == "check":
                rec["engine_build"] = rep["engine_build"]
                rec["engine_id"] = fingerprint(
                    [executable_hash, rep["engine_build"], backend_class]
                )
            elif rep["engine_build"] != rec["engine_build"]:
                raise ValueError("engine build changed after check")
            status = rep.get("status")
            if (
                phase == "run"
                and status == "timeout"
                and not pilot
                and elapsed < deadline
            ):
                raise ValueError(
                    "early backend timeout lacks a full deadline observation"
                )
            if status == "ok" or (phase == "run" and status in ("oom", "timeout")):
                if (
                    "enforced_budget_gib" not in rep
                    or rep["enforced_budget_gib"] != budget_gib
                ):
                    raise ValueError("backend workspace budget acknowledgement differs")
            if status != "ok":
                if status not in (
                    "unsupported",
                    "timeout",
                    "oom",
                    "error",
                    "incorrect",
                    "host_row_guard",
                    "host_memory_guard",
                    "gpu_oom",
                ):
                    raise ValueError("unknown backend status")
                rec.update(
                    status=status
                    if phase == "run" or status == "unsupported"
                    else "preflight_error",
                    reason=rep.get("reason", ""),
                )
                return rec
            if phase == "check":
                rec["preflight"] = True
                if budget_gib is not None:
                    rec["environment"]["budget_gib"] = budget_gib
                continue
            rec["process_seconds"] = elapsed
            rec["physical_match"] = (
                execution_matches(preflight, rep)
                if pilot
                else fingerprint(rep.get("actual_program"))
                == fingerprint(task["program"])
            )
            if not rec["physical_match"]:
                rec["status"] = "plan_mismatch"
                return rec
            count = rep["result_count"]
            if type(count) is not int or count < 0:
                raise ValueError("invalid projected result count")
            answer = {"count": count}
            if task["output"] == "collect":
                # The protocol requires canonical sorted DISTINCT integer rows.
                def rows():
                    prior = None
                    with (dest / "rows.tsv").open() as f:
                        for line in f:
                            row = tuple(map(int, line.split()))
                            if (
                                len(row) != len(layout.output)
                                or prior is not None
                                and row <= prior
                            ):
                                raise ValueError("noncanonical projected result stream")
                            prior = row
                            yield row

                answer = rows_digest(rows())
                if answer["count"] != count:
                    raise ValueError("stream and engine result_count differ")
            rec["answer"] = answer
            if not answer_matches(answer, truth, task["output"]):
                rec["status"] = (
                    "incorrect"
                    if truth["level"] == "A"
                    or (task["output"] == "count" and truth["level"] == "B")
                    else "unverified_answer"
                )
                return rec
            for key in ("peak_workspace_bytes", "materialized_payload_bytes"):
                v = rep.get(key)
                if v is not None and (type(v) is not int or v < 0):
                    raise ValueError("invalid metric " + key)
                rec[key] = v
            if pilot:
                timing = rep["timings"]
                milliseconds = timing["exec_ms_excl_initial_lgf"]
                if (
                    timing.get("initial_subtracted") is not False
                    or not math.isfinite(milliseconds)
                    or milliseconds < 0
                ):
                    raise ValueError("invalid P0 native execution clock")
                ready = next(
                    (
                        e
                        for e in rep["statistics_events"]
                        if e["event"] == "ready" and e["valid"]
                    ),
                    None,
                )
                # READY is the P0 training-stage snapshot. Keep launch observations
                # separate so a caller cannot accidentally mix two stages.
                rec["prelaunch_environment"] = rec["environment"]
                rec["environment"] = (
                    {"free_gib": ready["free_bytes"] / 2**30} if ready else {}
                )
                rec["timings"] = timing
                elapsed = milliseconds / 1000
            rec.update(status="ok", seconds=elapsed)
    except subprocess.TimeoutExpired:
        rec["status"] = (
            ("wrapper_timeout" if pilot else "timeout")
            if phase == "run"
            else "preflight_error"
        )
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        subprocess.SubprocessError,
    ) as exc:
        rec.update(status="error", reason=str(exc))
    finally:
        rec["eligible"] = (
            backend_class == "curpq-native-gpu"
            and rec["preflight"]
            and (
                rec["status"] == "ok"
                if pilot
                else rec["status"] in ("ok", "timeout", "oom")
            )
            and (
                truth["level"] == "A"
                or truth["level"] == "B"
                and task["output"] == "count"
            )
        )
        write_json(dest / "run.json", rec)
    return rec
