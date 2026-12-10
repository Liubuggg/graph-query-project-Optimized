"""Public research workflow. All reusable data products use versioned JSON."""
import argparse
import json
from pathlib import Path

from .backend import make_task, reload_task
from .corpus import prepare, collect, check_partitions
from .data import (
    layout_for,
    oracle,
    read_json,
    read_training_records,
    snapshot,
    write_json,
    write_planir,
)
from .representation import HardPlan, canonical_plan


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="cmd", required=True)

    def command(name, desc):
        return sub.add_parser(name, help=desc)

    def query_args(p):
        q = p.add_mutually_exclusive_group(required=True)
        q.add_argument("--query")
        q.add_argument("--query-file", type=Path)
        p.add_argument("--snapshot", type=Path)

    p = command(
        "snapshot",
        "fingerprint graph artifacts and compute exact per-label statistics on disk",
    )
    p.add_argument("--graph", required=True)
    for name in ("lgf", "vertices", "vertex-labels", "scratch"):
        p.add_argument("--" + name)
    p.add_argument("--out", required=True)
    p = command("oracle", "independent full-binding oracle on small graphs")
    query_args(p)
    p.add_argument("--out", required=True)
    p = command(
        "workload", "generate and split reproducible RPQ/CRPQ template families"
    )
    p.add_argument("--snapshot", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--families", type=int, default=120)
    p.add_argument("--variants", type=int, default=2)
    p.add_argument("--max-depth", type=int, default=3)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--split-salt", default="rpq-split-1")
    p = command("encode", "compile fixed coordinates and a canonical hard task")
    query_args(p)
    p.add_argument("--direction", default="forward", choices=("forward", "reverse"))
    p.add_argument(
        "--pilot", action="store_true", help="derive WCOJ storage for the P0 interface"
    )
    p.add_argument("--output", choices=("count", "collect"), default="collect")
    p.add_argument("--out", required=True)
    p = command(
        "assemble", "compile selected matrix cells to a verified execution task"
    )
    query_args(p)
    p.add_argument(
        "--instructions",
        required=True,
        help="JSON list, or a named fixture with --variant",
    )
    p.add_argument("--variant")
    p.add_argument(
        "--pilot", action="store_true", help="include derived P0 execution interfaces"
    )
    p.add_argument("--output", choices=("count", "collect"), default="collect")
    p.add_argument("--out", required=True)
    p = command(
        "export",
        "emit validated cuRPQ wire request or exact matrix-side missing interface",
    )
    p.add_argument("task")
    p.add_argument("--format", choices=("request", "planir"), default="request")
    p.add_argument("--out", required=True)
    p = command(
        "prepare", "generate a seeded common pool with support/rejection accounting"
    )
    query_args(p)
    p.add_argument("--limit", type=int, default=24)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--output", choices=("count", "collect"), default="collect")
    p.add_argument(
        "--pilot-executable", type=Path, help="check the pool with curpq-pilot-task"
    )
    p.add_argument("--out", required=True)
    p = command(
        "collect", "measure or resume native executions with an independent answer"
    )
    for arg in ("pool", "snapshot", "oracle", "family", "out"):
        p.add_argument("--" + arg, required=True)
    p.add_argument("--gpu-uuid")
    p.add_argument("--resource-class", default="default")
    collector = p.add_mutually_exclusive_group(required=True)
    collector.add_argument("--bin-dir")
    collector.add_argument("--whole-executable")
    p.add_argument("--budget-gib", type=float)
    p.add_argument("--host-row-limit", help="P0 native row limit, or off")
    p.add_argument("--engine-config", help="JSON object of numeric runtime options")
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--deadline", type=float, default=900.0)
    p = command(
        "run",
        "execute a single exported task using native cuRPQ or the whole-task protocol",
    )
    for arg in ("task", "snapshot", "oracle", "family", "out"):
        p.add_argument("--" + arg, required=True)
    runner = p.add_mutually_exclusive_group(required=True)
    runner.add_argument("--bin-dir")
    runner.add_argument("--whole-executable")
    p.add_argument("--budget-gib", type=float)
    p.add_argument("--host-row-limit", help="P0 native row limit, or off")
    p.add_argument("--deadline", type=float, default=900.0)
    p.add_argument("--gpu-uuid")
    p.add_argument("--resource-class", default="default")
    p = command(
        "train",
        "fit time, memory and completion heads using verified native run directories",
    )
    p.add_argument("--train", nargs="+", required=True)
    p.add_argument("--validation", nargs="+", required=True)
    p.add_argument("--out", required=True)
    for key, default in (("epochs", 30), ("batch-size", 8), ("seed", 0)):
        p.add_argument("--" + key, type=int, default=default)
    p.add_argument("--device", default="cpu")
    p.add_argument(
        "--no-execution-dataflow",
        action="store_true",
        help="train the original dependency-only cost model for comparison",
    )
    p.add_argument("--time-scale-s", type=float, default=1.0)
    p.add_argument("--selection-completion-weight", type=float, default=0.0)
    for k, d in (
        ("ranking", 0.0),
        ("auxiliary", 0.0),
        ("timeout-bound", 0.0),
        ("timeout-ranking", 0.0),
        ("completion", 0.0),
    ):
        p.add_argument("--" + k, type=float, default=d)
    p = command(
        "search", "optimize the same matrix cells with frozen cost-model weights"
    )
    query_args(p)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--device", default="cpu")
    p.add_argument("--environment", help="JSON planning-time snapshot")
    p.add_argument("--gpu-uuid", help="measure the GPU before starting the search")
    p.add_argument("--steps", type=int, default=200)
    p.add_argument("--restarts", type=int, default=4)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--planning-budget", type=float)
    p.add_argument("--completion-weight", type=float, default=0.0)
    p.add_argument("--deadline", type=float, default=900.0)
    search_backend = p.add_mutually_exclusive_group()
    search_backend.add_argument(
        "--pilot-executable",
        type=Path,
        help="validate candidates with curpq-pilot-task",
    )
    search_backend.add_argument(
        "--all-rules",
        action="store_true",
        help="also allow tasks requiring cuRPQ extensions",
    )
    p.add_argument(
        "--output",
        choices=("count", "collect"),
        help="defaults to the checkpoint's measurement mode",
    )
    p = command("evaluate", "score verified held-out plans using a frozen checkpoint")
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--checkpoint", required=True)
    p.add_argument("--device", default="cpu")
    a = cli.parse_args(argv)
    if a.cmd in ("encode", "oracle", "prepare", "search", "assemble"):
        meta = read_json(a.snapshot) if a.snapshot else None
        l = layout_for(
            a.query if a.query is not None else a.query_file.read_text(encoding="utf8"),
            meta,
        )
    if a.cmd == "snapshot":
        write_json(
            a.out,
            snapshot(
                a.graph,
                vertex_labels=a.vertex_labels,
                vertices=a.vertices,
                lgf=a.lgf,
                scratch=a.scratch,
            ),
        )
    elif a.cmd == "workload":
        from .workload import generate

        write_json(
            a.out,
            generate(
                read_json(a.snapshot),
                a.families,
                seed=a.seed,
                max_depth=a.max_depth,
                salt=a.split_salt,
                variants=a.variants,
            ),
        )
    elif a.cmd == "oracle":
        if meta is None:
            cli.error("oracle requires --snapshot")
        write_json(a.out, oracle(l, meta))
    elif a.cmd == "encode":
        write_json(
            a.out,
            make_task(
                l,
                canonical_plan(l, a.direction, derive_join_storage=a.pilot),
                a.output,
                pilot=a.pilot,
            ),
        )
    elif a.cmd == "assemble":
        from .representation import assemble

        instructions = read_json(a.instructions)
        if a.variant:
            if instructions["query"] != l.source:
                cli.error("named instructions use different syntax coordinates")
            instructions = instructions["plans"][a.variant]
        write_json(
            a.out, make_task(l, assemble(l, instructions), a.output, pilot=a.pilot)
        )
    elif a.cmd == "export":
        task = read_json(a.task)
        reload_task(task)
        if not task["native"]:
            cli.error(task["unsupported"])
        if a.format == "planir":
            if "planir" not in task["native"]:
                cli.error(
                    "this native task uses command-line arguments instead of a plan file"
                )
            write_planir(a.out, task["native"])
        else:
            write_json(a.out, task["native"])
    elif a.cmd == "prepare":
        m = prepare(
            l,
            a.out,
            limit=a.limit,
            seed=a.seed,
            output=a.output,
            pilot_executable=a.pilot_executable,
        )
        print(
            json.dumps(
                {
                    "candidates": len(m["cases"]),
                    "native": sum(c["native"] for c in m["cases"]),
                }
            )
        )
    elif a.cmd == "collect":
        counts = collect(
            a.pool,
            read_json(a.snapshot),
            read_json(a.oracle),
            a.out,
            bin_dir=a.bin_dir,
            family=a.family,
            seed=a.seed,
            repeats=a.repeats,
            deadline=a.deadline,
            whole_executable=a.whole_executable,
            budget_gib=a.budget_gib,
            host_row_limit=a.host_row_limit,
            gpu_uuid=a.gpu_uuid,
            resource_class=a.resource_class,
            engine_args=read_json(a.engine_config) if a.engine_config else None,
        )
        print(json.dumps(counts))
    elif a.cmd == "run":
        from .runner import run_task
        from .whole_task import execute

        data = (read_json(a.task), read_json(a.snapshot), read_json(a.oracle), a.out)
        kw = dict(
            family=a.family,
            deadline=a.deadline,
            gpu_uuid=a.gpu_uuid,
            resource_class=a.resource_class,
        )
        if a.whole_executable:
            rec = execute(
                *data,
                executable=a.whole_executable,
                budget_gib=a.budget_gib,
                host_row_limit=a.host_row_limit,
                **kw
            )
        else:
            if a.budget_gib is not None or a.host_row_limit is not None:
                cli.error("budget and P0 row limit require the whole-task backend")
            rec = run_task(*data, bin_dir=a.bin_dir, **kw)
        print(
            json.dumps(
                {
                    k: rec.get(k)
                    for k in ("plan_id", "status", "reason", "eligible", "seconds")
                }
            )
        )
        if rec["status"] != "ok":
            raise SystemExit(1)
    elif a.cmd == "train":
        from .train import LossWeights, fit

        t, v = read_training_records(a.train), read_training_records(a.validation)
        check_partitions(t, v)
        report = fit(
            t,
            v,
            a.out,
            epochs=a.epochs,
            batch_size=a.batch_size,
            seed=a.seed,
            device=a.device,
            execution_dataflow=not a.no_execution_dataflow,
            time_scale_s=a.time_scale_s,
            selection_completion_weight=a.selection_completion_weight,
            weights=LossWeights(
                ranking=a.ranking,
                materialization=a.auxiliary,
                timeout_lower_bound=a.timeout_bound,
                timeout_ranking=a.timeout_ranking,
                completion=a.completion,
            ),
        )
        print(json.dumps(report, allow_nan=False))
    elif a.cmd == "search":
        from .search import optimize
        from .train import load_checkpoint
        from .runner import gpu_snapshot

        if a.environment and a.gpu_uuid:
            cli.error("choose one planning-time snapshot source")
        model = load_checkpoint(a.checkpoint, a.device)
        trained_mode = model.checkpoint_metadata.get("result_mode")
        if a.output is None:
            if trained_mode is None:
                cli.error("legacy checkpoint has no result_mode; specify --output")
            a.output = trained_mode
        elif trained_mode is not None and trained_mode != a.output:
            cli.error("search output differs from checkpoint result_mode")
        env = read_json(a.environment) if a.environment else gpu_snapshot(a.gpu_uuid)

        pilot = a.pilot_executable is not None
        explicit_plus = False
        if pilot:
            from .pilot import supports_explicit_plus

            explicit_plus = supports_explicit_plus(a.pilot_executable)

        def accept(l, p):
            task = make_task(l, p, a.output, pilot=pilot)
            if pilot:
                from .pilot import check

                return check(a.pilot_executable, task)
            if task["native"] is None:
                raise ValueError(task["unsupported"])

        result = optimize(
            model,
            l,
            env,
            time_limit_s=a.deadline,
            steps=a.steps,
            restarts=a.restarts,
            seed=a.seed,
            planning_budget_s=a.planning_budget,
            completion_weight=a.completion_weight,
            accept=None if a.all_rules else accept,
            derive_join_storage=pilot,
            explicit_plus=explicit_plus,
        )
        task = make_task(
            l, HardPlan.from_dict(result.pop("plan")), a.output, pilot=pilot
        )
        out = Path(a.out)
        out.mkdir(parents=True, exist_ok=False)
        write_json(out / "task.json", task)
        if task["native"]:
            write_json(out / "request.json", task["native"])
            if "planir" in task["native"]:
                write_planir(out / "plan.tsv", task["native"])
        write_json(
            out / "search.json",
            {
                **result,
                "predicted_s": model.time_to_seconds(result["prediction"]["log_time"]),
                "time_scale_s": model.time_scale_s,
                "environment": env,
                "plan_id": task["plan_id"],
            },
        )
    elif a.cmd == "evaluate":
        from .train import evaluate, load_checkpoint

        records = read_training_records(a.runs)
        if not records:
            cli.error("no eligible held-out records")
        from .data import template_signature

        model = load_checkpoint(a.checkpoint, a.device)
        provenance = model.checkpoint_metadata
        if set(provenance["development_families"]) & {
            ex.split_key for ex in records
        } or set(provenance["development_templates"]) & {
            template_signature(ex.layout) for ex in records
        }:
            cli.error("held-out evaluation overlaps the checkpoint development data")
        if {ex.protocol_id for ex in records} != {provenance["protocol_id"]}:
            cli.error(
                "evaluation engine or timing protocol differs from the trained release"
            )
        print(json.dumps(evaluate(model, records), allow_nan=False))


if __name__ == "__main__":
    main()
