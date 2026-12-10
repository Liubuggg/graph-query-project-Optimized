"""Frozen candidate pools, randomized repeated measurements and held-out releases."""
from collections import Counter
import fcntl
import math
from pathlib import Path
import random

from .backend import make_task, fingerprint, reload_task
from .data import (
    file_hash,
    check_snapshot,
    layout_for,
    read_json,
    template_signature,
    write_json,
    with_native_domain,
)
from .representation import canonical_plan
from .search import propose


def prepare(
    layout, directory, *, limit=24, seed=0, output="collect", pilot_executable=None
):
    if limit < 1:
        raise ValueError("positive candidate limit required")
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=False)
    rng = random.Random(seed)
    cases = []
    signatures = set()
    rejected = Counter()
    pilot = pilot_executable is not None
    if pilot and output != "collect":
        raise ValueError("P0 pilot requires DISTINCT collect output")
    explicit_plus = False
    if pilot:
        from .pilot import supports_explicit_plus

        explicit_plus = supports_explicit_plus(pilot_executable)

    def add(plan, source):
        task = make_task(layout, plan, output, pilot=pilot)
        wire = task["native"]
        if pilot:
            from .pilot import check

            try:
                signature = check(pilot_executable, task)
            except ValueError as exc:
                rejected[str(exc)] += 1
                return
        else:
            signature = (
                fingerprint(
                    [{k: v for k, v in wire.items() if k != "plan_id"}, layout.output]
                )
                if wire
                else task["plan_id"]
            )
        if signature in signatures:
            return
        signatures.add(signature)
        name = task["plan_id"] + ".json"
        write_json(directory / name, task)
        cases.append(
            dict(
                file=name,
                source=source,
                task_sha256=fingerprint(task),
                native=pilot or bool(wire),
                signature=signature,
                reason=None if pilot else task.get("unsupported"),
            )
        )

    for direction in ("forward", "reverse"):
        if len(cases) < limit:
            add(
                canonical_plan(layout, direction, derive_join_storage=pilot),
                "whole-" + direction,
            )
    if len(layout.roots) > 1 and len(cases) < limit:
        j = next(
            o
            for o in make_task(layout, canonical_plan(layout))["program"]["operators"]
            if o["operator"] == "JOIN"
        )
        order = j["variable_order"]
        for t in range(min(limit // 3 + 1, len(order) * 2)):
            rng.shuffle(order)
            add(
                canonical_plan(layout, order=order, derive_join_storage=pilot),
                "whole-permuted-wcoj",
            )
            if len(cases) >= limit:
                break
    for attempt in range(limit * 20):
        if len(cases) >= limit:
            break
        try:
            add(
                propose(
                    layout,
                    rng.randrange(2**31),
                    derive_join_storage=pilot,
                    explicit_plus=explicit_plus,
                ),
                "scoped-matrix-projection",
            )
        except ValueError as exc:
            rejected[str(exc)] += 1
    manifest = dict(
        format="rpq-candidate-pool-v1",
        query_id=fingerprint(layout.source),
        template_signature=template_signature(layout),
        seed=seed,
        limit=limit,
        cases=cases,
        rejected=dict(rejected),
    )
    write_json(directory / "pool.json", manifest)
    return manifest


def collect(pool, graph, truth, directory, **kwargs):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    # The kernel releases this lock after interruption. One coordinator owns
    # the schedule, while independent collection directories may run in parallel.
    with (directory / ".coordinator.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("collection already has a running coordinator") from exc
        return _collect(pool, graph, truth, directory, **kwargs)


def _collect(
    pool,
    graph,
    truth,
    directory,
    *,
    bin_dir=None,
    whole_executable=None,
    family,
    repeats=3,
    seed=0,
    deadline=900.0,
    resource_class="default",
    gpu_uuid=None,
    engine_args=None,
    budget_gib=None,
    host_row_limit=None,
):
    from .runner import run_task

    if repeats < 1 or not math.isfinite(deadline) or deadline <= 0:
        raise ValueError("invalid repetitions/deadline")
    check_snapshot(graph)
    if bin_dir:
        graph = with_native_domain(graph)
    pool = Path(pool).resolve()
    manifest = read_json(pool)
    if (
        manifest.get("format") != "rpq-candidate-pool-v1"
        or manifest["query_id"] != truth["query_id"]
    ):
        raise ValueError("pool and result oracle must identify the same query")
    cases_by_file = {c["file"]: c for c in manifest["cases"]}
    if len(cases_by_file) != len(manifest["cases"]):
        raise ValueError("duplicate task in pool")
    rng = random.Random(seed)
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    scheduled = []
    for repetition in range(repeats):
        cases = list(manifest["cases"])
        rng.shuffle(cases)
        for case in cases:
            scheduled.append([repetition, case["file"]])
    if bool(bin_dir) == bool(whole_executable):
        raise ValueError("select exactly one native or whole-task executor")
    if (
        whole_executable
        and engine_args
        or bin_dir
        and (budget_gib is not None or host_row_limit is not None)
    ):
        raise ValueError("runtime configuration does not apply to selected backend")
    bins = (
        [Path(whole_executable)]
        if whole_executable
        else [
            Path(bin_dir) / name
            for name in ("curpq_gpu", "curpq_crpq_gpu")
            if (Path(bin_dir) / name).is_file()
        ]
    )
    if not bins:
        raise FileNotFoundError("no cuRPQ binaries in supplied directory")
    protocol = dict(
        schedule=scheduled,
        binaries={p.name: file_hash(p) for p in bins},
        graph_id=graph["graph_id"],
        pool_id=fingerprint(manifest),
        oracle_id=fingerprint(truth),
        family=family,
        resource_class=resource_class,
        deadline=deadline,
        executor=str(Path(bin_dir or whole_executable).resolve()),
        budget_gib=budget_gib,
        gpu_uuid=gpu_uuid,
        engine_args=engine_args or {},
        seed=seed,
    )
    if host_row_limit is not None:
        protocol["host_row_limit"] = host_row_limit
    protocol_path = directory / "collection.json"
    if protocol_path.exists():
        if read_json(protocol_path) != protocol:
            raise ValueError("refusing to resume a different collection")
    else:
        write_json(protocol_path, protocol)
    counts = Counter()
    for repeat, file in scheduled:
        task = read_json(pool.parent / file)
        if (
            file != task["plan_id"] + ".json"
            or fingerprint(task["layout"]["source"]) != manifest["query_id"]
            or (
                "task_sha256" in cases_by_file[file]
                and fingerprint(task) != cases_by_file[file]["task_sha256"]
            )
        ):
            raise ValueError("task differs from frozen candidate pool")
        dst = directory / (str(repeat) + "-" + task["plan_id"])
        if (dst / "run.json").exists():
            prior = read_json(dst / "run.json")
            if prior["task_sha256"] != fingerprint(task):
                raise ValueError("resumed run disagrees with pool task")
            counts[prior["status"]] += 1
            continue
        # A prior crash leaves its evidence directory available for inspection.
        # Use a new attempt rather than overwriting half-written logs.
        candidate = dst
        retry = 0
        while candidate.exists() and not (candidate / "run.json").exists():
            retry += 1
            candidate = dst.with_name(dst.name + f"-retry-{retry}")
        if (candidate / "run.json").exists():
            prior = read_json(candidate / "run.json")
            if prior["task_sha256"] != fingerprint(task):
                raise ValueError("retried run disagrees with pool task")
            counts[prior["status"]] += 1
            continue
        kw = dict(
            family=family,
            deadline=deadline,
            gpu_uuid=gpu_uuid,
            resource_class=resource_class,
            verified_snapshot=True,
        )
        if whole_executable:
            from .whole_task import execute

            rec = execute(
                task,
                graph,
                truth,
                candidate,
                executable=whole_executable,
                budget_gib=budget_gib,
                host_row_limit=host_row_limit,
                expected_physical_signature=(
                    cases_by_file[file]["signature"]
                    if "execution_interfaces" in task
                    else None
                ),
                **kw,
            )
        else:
            rec = run_task(
                task,
                graph,
                truth,
                candidate,
                bin_dir=bin_dir,
                engine_args=engine_args,
                **kw,
            )
        counts[rec["status"]] += 1
    return dict(counts)


def check_partitions(train, validation):
    def signatures(samples):
        return {template_signature(ex.layout) for ex in samples}

    common = signatures(train) & signatures(validation)
    if common:
        raise ValueError(
            f"{len(common)} alpha-renamed query templates overlap training and validation"
        )
