"""Caller side of the whole-plan check/run interface, independent of transport."""
import json
import math
from copy import deepcopy
from pathlib import Path
from time import perf_counter
from typing import Protocol

from .handoff import _canonical, export_plan
from .matrix import require


class Executor(Protocol):
    """One instance is bound to one graph and one resource configuration."""

    def check(self, plan: dict) -> dict: ...
    def run(self, plan: dict) -> dict: ...


def _physical_match(plan, echo):
    """Compare normalized active slots and typed channels; independent slots can reorder."""
    require(isinstance(echo, dict), "missing actual_plan")
    for field in ("root", "result"):
        if _canonical(plan[field]) != _canonical(echo.get(field)):
            return False
    if sorted(map(_canonical, plan["channels"])) != sorted(map(_canonical, echo["channels"])):
        return False
    actual = {op["id"]: op for op in echo["operators"]}
    order = echo["dependency_order"]
    if (len(actual) != len(echo["operators"]) or len(actual) != len(plan["operators"])
            or len(order) != len(actual) or set(order) != set(actual)):
        return False
    positions = {slot: i for i, slot in enumerate(order)}
    if any(positions[e["from"]] >= positions[e["to"]] for e in plan["channels"]):
        return False
    for selected in plan["operators"]:
        op = deepcopy(actual.get(selected["id"]))
        if not isinstance(op, dict):
            return False
        # 'auto' delegates only local physical choices, never a port or label name.
        for group in ("attributes", "contract"):
            for key, value in selected[group].items():
                if value == "auto" and op[group].get(key) is not None:
                    op[group][key] = "auto"
        if _canonical(op) != _canonical(selected):
            return False
    return True


def _answer_matches(plan, answer, expected):
    if plan["result"]["mode"] != "rows":
        return type(answer) is int and answer >= 0 and type(expected) is int and answer == expected
    width = len(plan["result"]["columns"])
    if not all(isinstance(rows, list) and all(isinstance(row, list) and len(row) == width
               for row in rows) for rows in (answer, expected)):
        return False
    return sorted(map(_canonical, answer)) == sorted(map(_canonical, expected))


def submit(bundle, executor: Executor, record_path, *, source=None, query_id=None,
           result_mode=None, expected=None, search_seconds=None):
    """Persist one independent attempt. Caller supplies prior optimizer search time."""
    if search_seconds is not None:
        require(type(search_seconds) in (int, float) and math.isfinite(search_seconds)
                and search_seconds >= 0, "invalid search time")
    start = perf_counter()
    plan = export_plan(bundle, source=source, query_id=query_id, result_mode=result_mode)
    elapsed = perf_counter() - start
    record = dict(plan_id=plan["plan_id"], query_id=plan["query_id"], export_seconds=elapsed,
                  planning_seconds=None if search_seconds is None else search_seconds + elapsed,
                  valid_performance=False)
    for phase in ("check", "run"):
        try:
            reply = getattr(executor, phase)(deepcopy(plan))
            require(isinstance(reply, dict) and reply.get("plan_id") == plan["plan_id"],
                    "response does not identify submitted plan")
            status = reply.get("status")
            require(status in ("ok", "unsupported", "timeout", "memory_guard", "incorrect",
                               "error"), "unknown execution status")
            record[phase] = reply
            record["status"] = status
            if status != "ok":
                break
            if phase == "run":
                seconds = reply.get("execution_seconds")
                require(type(seconds) in (int, float) and math.isfinite(seconds) and seconds >= 0,
                        "invalid execution_seconds")
                if not _physical_match(plan, reply.get("actual_plan")):
                    record["status"] = "plan_mismatch"
                elif expected is None:
                    record["status"] = "unverified"
                elif not _answer_matches(plan, reply.get("answer"), expected):
                    record["status"] = "incorrect"
                else:
                    record["valid_performance"] = reply.get("valid_for_native_timing", True)
        except (OSError, ValueError, KeyError, TypeError) as exc:
            record.update(status="error", phase=phase, reason=str(exc))
            break
    # A new file per attempt avoids overwriting earlier observations of this plan.
    data = json.dumps(record, ensure_ascii=False, allow_nan=False)
    with Path(record_path).open("x", encoding="utf8") as stream:
        stream.write(data + "\n")
    return record
