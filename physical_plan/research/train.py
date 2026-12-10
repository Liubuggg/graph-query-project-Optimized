"""Versioned supervised training and split-level evaluation of measured hard plans."""
from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass, asdict
import math
import os
from pathlib import Path
import random
import statistics
import tempfile

import torch
from torch.nn import functional as F

from .model import (
    CostEstimator,
    environment_values,
    LEGACY_MODEL_VERSION,
    MODEL_VERSION,
)
from .representation import VERSION, HardPlan, validate_plan

MIB = 2**20


@dataclass
class TrainingExample:
    layout: object
    M: list
    U: list
    environment: dict
    deadline_s: float
    status: str
    time_s: float | None = None
    peak_bytes: int | None = None
    materialized_bytes: int | None = None
    group: str = ""
    plan_id: str = ""
    split_key: str = ""
    run_id: str = ""
    protocol_id: str = ""
    result_mode: str = "collect"


@dataclass(frozen=True)
class LossWeights:
    memory: float = 0.25
    completion: float = 0.5
    materialization: float = 0.0
    ranking: float = 0.0
    timeout_lower_bound: float = 0.0
    timeout_ranking: float = 0.0


def _positive(value, field, allow_zero=True):
    if (
        type(value) not in (int, float)
        or not math.isfinite(value)
        or value < 0
        or (not allow_zero and value == 0)
    ):
        raise ValueError(
            f"{field} must be finite {'nonnegative' if allow_zero else 'positive'}"
        )


def targets(ex, time_scale_s=1.0):
    """Only verified ok, enforced timeout, or confirmed resource failures are used.

    Caller establishes those identities from execution evidence. No counters from
    interrupted executions are accepted as completed work; timeout remains censored.
    """
    _positive(ex.deadline_s, "deadline", allow_zero=False)
    environment_values(ex.environment)
    if ex.status == "timeout":
        return {
            "finish_logit": 0.0,
            "lower_time": math.log1p(ex.deadline_s / time_scale_s),
        }
    if ex.status in ("oom", "memory_guard"):
        return {"finish_logit": 0.0}
    if ex.status != "ok":
        return {}
    _positive(ex.time_s, "verified execution time")
    y = {
        "log_time": math.log1p(ex.time_s / time_scale_s),
        "finish_logit": float(ex.time_s <= ex.deadline_s),
    }
    for key, value in (
        ("log_memory", ex.peak_bytes),
        ("log_materialization", ex.materialized_bytes),
    ):
        if value is not None:
            if type(value) != int or value < 0:
                raise ValueError(f"{key} requires nonnegative integer bytes")
            y[key] = math.log1p(value / MIB)
    return y


def _pairwise(records, preds, noise, *, censored=False):
    # An enforced timeout orders faster verified successes under the same
    # budget, without assigning an exact duration to the censored plan.
    groups = defaultdict(lambda: defaultdict(list))
    for ex, pred in zip(records, preds):
        if ex.status in ("ok", "timeout"):
            groups[ex.group, ex.deadline_s][ex.plan_id].append((ex, pred["log_time"]))
    query_losses = defaultdict(list)
    count = 0
    for (group, deadline), plans in groups.items():
        successes, timeouts = [], []
        for runs in plans.values():
            status = {ex.status for ex, _ in runs}
            estimate = torch.stack([pred for _, pred in runs]).mean()
            if status == {"ok"}:
                successes.append(
                    (statistics.median(ex.time_s for ex, _ in runs), estimate)
                )
            elif status == {"timeout"}:
                timeouts.append((deadline, estimate))
        successes.sort(key=lambda item: item[0])
        penalties = []
        for i, (fast, predicted_fast) in enumerate(successes):
            others = timeouts if censored else successes[i + 1 :]
            for slow, predicted_slow in others:
                if slow > fast * (1 + noise):
                    penalties.append(F.softplus(predicted_fast - predicted_slow))
        if penalties:
            count += len(penalties)
            query_losses[group].extend(penalties)
    if not query_losses:
        return None, 0
    return (
        torch.stack([torch.stack(x).mean() for x in query_losses.values()]).mean(),
        count,
    )


def batch_loss(
    records,
    preds,
    weights=LossWeights(),
    noise=0.02,
    *,
    time_scale_s=1.0,
    pair_counts=None,
    ranking_scale=1.0,
):
    if len(records) != len(preds):
        raise ValueError("need one prediction per record")
    errors = defaultdict(list)
    for ex, pred in zip(records, preds):
        for key, value in targets(ex, time_scale_s).items():
            if key == "lower_time":
                if weights.timeout_lower_bound:
                    errors[key].append(F.relu(value - pred["log_time"]).square())
            elif key in pred:
                target = pred[key].new_tensor(value)
                if key == "finish_logit":
                    l = F.binary_cross_entropy_with_logits(pred[key], target)
                else:
                    l = F.huber_loss(pred[key], target)
                errors[key].append(l)
    coefficients = {
        "log_time": 1.0,
        "log_memory": weights.memory,
        "finish_logit": weights.completion,
        "log_materialization": weights.materialization,
        "lower_time": weights.timeout_lower_bound,
    }
    terms = {
        key: torch.stack(values).mean()
        for key, values in errors.items()
        if coefficients[key]
    }
    parts = [coefficients[key] * value for key, value in terms.items()]
    for name, weight, censored in (
        ("rank", weights.ranking, False),
        ("timeout_rank", weights.timeout_ranking, True),
    ):
        if weight:
            rank, count = _pairwise(records, preds, noise, censored=censored)
            if pair_counts is not None:
                pair_counts[name] += count
            if rank is not None:
                parts.append(weight * ranking_scale * rank)
                terms[name] = rank
    return (torch.stack(parts).sum() if parts else None), terms


def _batches(records, batch_size, max_cells, rng):
    # Keep comparable plans near each other for the within-query ranking loss.
    group_rows = defaultdict(list)
    for ex in records:
        group_rows[ex.group].append(ex)
    groups = list(group_rows)
    rng.shuffle(groups)
    batches = []
    batch, count = [], 0
    for group in groups:
        plans = defaultdict(list)
        for ex in group_rows[group]:
            plans[ex.plan_id].append(ex)
        stacks = list(plans.values())
        rng.shuffle(stacks)
        for stack in stacks:
            rng.shuffle(stack)
        for i in range(max(map(len, stacks))):
            for stack in stacks:
                if i >= len(stack):
                    continue
                ex = stack[i]
                cells = len(ex.M) * (len(ex.M) + 1) + len(ex.U) * len(ex.layout.ports)
                if batch and (len(batch) >= batch_size or count + cells > max_cells):
                    batches.append(batch)
                    batch, count = [], 0
                batch.append(ex)
                count += cells
        if batch:
            batches.append(batch)
            batch, count = [], 0
    rng.shuffle(batches)
    return batches


@torch.no_grad()
def evaluate(model, records, *, completion_weight=0.0):
    """Plan selection on the timed, verified common subset; failures separately identified."""
    model.eval()
    error = defaultdict(list)
    groups = defaultdict(lambda: defaultdict(list))
    finish = []
    time_errors = defaultdict(lambda: defaultdict(list))
    bucket_queries = defaultdict(set)
    timeout_violations = []
    for ex in records:
        y = targets(ex, model.time_scale_s)
        if not y:
            continue
        pred = model(ex.layout, ex.M, ex.U, ex.environment, ex.deadline_s)
        for key in ("log_time", "log_memory", "log_materialization"):
            if key in y and key in model.supervised_heads:
                error[key].append(abs(pred[key].item() - y[key]))
        if "finish_logit" in y and "finish_logit" in model.supervised_heads:
            finish.append(
                (pred["finish_logit"].sigmoid().item() - y["finish_logit"]) ** 2
            )
        score = pred["log_time"]
        if completion_weight:
            score = score + completion_weight * F.softplus(-pred["finish_logit"])
        estimate = model.time_to_seconds(pred["log_time"].item())
        if ex.status == "timeout":
            timeout_violations.append(estimate < ex.deadline_s)
        if ex.status == "ok":
            bucket = next(
                (
                    name
                    for upper, name in ((0.1, "<100ms"), (1, "100ms–1s"), (30, "1–30s"))
                    if ex.time_s < upper
                ),
                ">=30s",
            )
            for key in ("all", bucket):
                bucket_queries[key].add(ex.group)
                time_errors[key]["absolute_seconds"].append(abs(ex.time_s - estimate))
                if estimate > 0:
                    time_errors[key]["fold"].append(
                        max(ex.time_s, estimate) / min(ex.time_s, estimate)
                    )
        groups[ex.group][ex.plan_id].append((ex.status, ex.time_s, score.item()))
    ratios, wins, losses, family_fail = [], 0, 0, []
    decisions = {}
    for group, plans in groups.items():
        estimate = {
            k: statistics.median(row[2] for row in runs) for k, runs in plans.items()
        }
        if len(estimate) >= 2:
            winner = min(estimate, key=lambda k: (estimate[k], k))
            family_fail.append(
                sum(row[0] != "ok" for row in plans[winner]) / len(plans[winner])
            )
        verified = {
            k: statistics.median(row[1] for row in rows)
            for k, rows in plans.items()
            if all(row[0] == "ok" for row in rows)
        }
        winner = min(estimate, key=lambda k: (estimate[k], k))
        decisions[group] = dict(
            selected=winner,
            available=len(verified),
            candidates=len(estimate),
            selected_success=winner in verified,
            selected_over_best=(
                verified[winner] / min(verified.values())
                if winner in verified
                else None
            ),
        )
        if len(verified) < 2:
            continue
        selected = min(verified, key=lambda k: (estimate[k], k))
        optimum = min(verified.values())
        if optimum > 0:
            ratios.append(verified[selected] / optimum)
        for i, a in enumerate(sorted(verified)):
            for b in sorted(verified)[i + 1 :]:
                if verified[a] != verified[b]:
                    correct = (verified[a] - verified[b]) * (
                        estimate[a] - estimate[b]
                    ) > 0
                    wins += float(correct) if estimate[a] != estimate[b] else 0.5
                    losses += 1
    feasible = [d for d in decisions.values() if d["available"]]
    mixed = [d for d in feasible if d["available"] < d["candidates"]]
    regrets = [d["selected_over_best"] for d in feasible if d["selected_success"]]
    return {
        "n_records": len(records),
        "query_decisions": decisions,
        "all_failed_queries": len(decisions) - len(feasible),
        "feasible_queries": len(feasible),
        "mixed_queries": len(mixed),
        "avoidable_selected_failure_rate": (
            statistics.mean(not d["selected_success"] for d in feasible)
            if feasible
            else None
        ),
        "mixed_selected_failure_rate": (
            statistics.mean(not d["selected_success"] for d in mixed) if mixed else None
        ),
        "selected_ratio_median": statistics.median(regrets) if regrets else None,
        "selected_ratio_max": max(regrets) if regrets else None,
        "timeout_below_bound_fraction": statistics.mean(timeout_violations)
        if timeout_violations
        else None,
        "time_errors_by_bucket": {
            k: dict(
                count=len(v["absolute_seconds"]),
                queries=len(bucket_queries[k]),
                mae_s=statistics.mean(v["absolute_seconds"]),
                median_ae_s=statistics.median(v["absolute_seconds"]),
                median_fold=statistics.median(v["fold"]) if v["fold"] else None,
            )
            for k, v in time_errors.items()
        },
        "absolute_log_error": {k: statistics.mean(v) for k, v in error.items()},
        "time_count": len(error["log_time"]),
        "finish_count": len(finish),
        "finish_brier": statistics.mean(finish) if finish else None,
        "comparable_groups": len(ratios),
        "verified_selection_ratio": statistics.mean(ratios) if ratios else None,
        "all_candidates_selected_failure_rate": statistics.mean(family_fail)
        if family_fail
        else None,
        "pairwise_accuracy": wins / losses if losses else None,
    }


def _checked(records, split):
    kept, statuses = [], Counter()
    for ex in records:
        statuses[ex.status] += 1
        if not targets(ex):
            continue
        if not all(
            isinstance(v, str) and v
            for v in (ex.group, ex.plan_id, ex.split_key, ex.run_id)
        ):
            raise ValueError(
                f"{split}: group, plan_id, split_key and run_id are required"
            )
        validate_plan(ex.layout, HardPlan(ex.M, ex.U))
        kept.append(ex)
    if not any(ex.status == "ok" for ex in kept):
        raise ValueError(f"{split} needs verified timed hard plans")
    if len({ex.run_id for ex in kept}) != len(kept):
        raise ValueError(f"{split} contains duplicate run IDs")
    return kept, dict(statuses)


def _atomic_checkpoint(payload, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    os.close(fd)
    try:
        torch.save(payload, tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def fit(
    records,
    validation_records,
    checkpoint,
    *,
    epochs=30,
    batch_size=8,
    seed=0,
    device="cpu",
    weights=LossWeights(),
    learning_rate=1e-3,
    weight_decay=1e-4,
    max_cells=150000,
    noise=0.02,
    film=True,
    execution_dataflow=True,
    time_scale_s=1.0,
    selection_completion_weight=0.0,
    metadata=None,
):
    """Train on verified runs. Save the best validation checkpoint atomically."""
    if Path(checkpoint).exists():
        raise FileExistsError(f"choose a new checkpoint path: {checkpoint}")
    if min(epochs, batch_size, max_cells) < 1:
        raise ValueError("epochs, batch_size and max_cells must be positive")
    for key, weight in asdict(weights).items():
        _positive(weight, key)
    _positive(learning_rate, "learning rate", allow_zero=False)
    _positive(weight_decay, "weight decay")
    _positive(noise, "noise")
    _positive(time_scale_s, "time scale", allow_zero=False)
    _positive(selection_completion_weight, "selection completion weight")
    if selection_completion_weight and not weights.completion:
        raise ValueError("selection completion penalty requires completion supervision")
    train, counts = _checked(records, "train")
    valid, val_counts = _checked(validation_records, "validation")
    from .data import template_signature

    template_keys = {template_signature(x.layout) for x in train}
    if template_keys & {template_signature(x.layout) for x in valid}:
        raise ValueError("template overlaps training and validation")
    protocols = {x.protocol_id for x in train + valid}
    if len(protocols) != 1:
        raise ValueError(
            "mixed engine builds, execution protocols or result modes in one training release"
        )
    modes = {x.result_mode for x in train + valid}
    if len(modes) != 1 or not modes <= {"collect", "count"}:
        raise ValueError("one supervised result mode (count or collect) is required")
    result_mode = next(iter(modes))
    if metadata and metadata.get("result_mode", result_mode) != result_mode:
        raise ValueError("result_mode metadata disagrees with verified observations")
    for field in ("split_key", "group", "run_id"):
        if {getattr(x, field) for x in train} & {getattr(x, field) for x in valid}:
            raise ValueError(f"{field} overlaps training and validation")
    rng = random.Random(seed)
    torch.manual_seed(seed)
    config = dict(
        film=film,
        auxiliary=bool(weights.materialization),
        execution_dataflow=execution_dataflow,
        time_scale_s=time_scale_s,
    )
    model = CostEstimator(**config).to(device)
    optim = torch.optim.AdamW(
        model.parameters(), lr=learning_rate, weight_decay=weight_decay
    )
    target_counts = Counter(key for ex in train for key in targets(ex))
    if weights.materialization and not target_counts["log_materialization"]:
        raise ValueError(
            "auxiliary materialization objective has no measured training labels"
        )
    coefficients = {
        "log_time": 1.0,
        "log_memory": weights.memory,
        "finish_logit": weights.completion,
        "log_materialization": weights.materialization,
    }
    supervised = sorted(
        key for key, v in coefficients.items() if v and target_counts[key]
    )
    model.supervised_heads = set(supervised)
    if selection_completion_weight:
        finish_labels = {targets(ex)["finish_logit"] for ex in train}
        if finish_labels != {0.0, 1.0}:
            raise ValueError(
                "completion scoring needs both successful and failed training observations"
            )
    history, best, best_epoch = [], None, None
    for epoch in range(1, epochs + 1):
        model.train()
        per_head = defaultdict(list)
        pair_counts = Counter()
        batches = _batches(train, batch_size, max_cells, rng)
        batches_by_query = Counter(batch[0].group for batch in batches)
        for batch in batches:
            prepared = {}
            preds = []
            for ex in batch:
                key = id(ex.layout)
                if key not in prepared:
                    prepared[key] = model.prepare(ex.layout)
                preds.append(
                    model(prepared[key], ex.M, ex.U, ex.environment, ex.deadline_s)
                )
            loss, terms = batch_loss(
                batch,
                preds,
                weights,
                noise,
                time_scale_s=time_scale_s,
                pair_counts=pair_counts,
                ranking_scale=len(batches)
                / (len(batches_by_query) * batches_by_query[batch[0].group]),
            )
            if loss is None:
                continue
            if not torch.isfinite(loss):
                raise ValueError(f"nonfinite training loss at epoch {epoch}")
            optim.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(
                model.parameters(), 1.0, error_if_nonfinite=True
            )
            optim.step()
            for key, value in terms.items():
                per_head[key].append(float(value.detach()))
        metrics = (
            evaluate(model, valid, completion_weight=selection_completion_weight)
            if selection_completion_weight
            else evaluate(model, valid)
        )
        score = (
            metrics["avoidable_selected_failure_rate"] or 0.0,
            metrics["selected_ratio_median"]
            if metrics["selected_ratio_median"] is not None
            else math.inf,
            metrics["selected_ratio_max"]
            if metrics["selected_ratio_max"] is not None
            else math.inf,
            metrics["absolute_log_error"]["log_time"],
        )
        history.append(
            {
                "epoch": epoch,
                "validation": metrics,
                "ranking_pairs": dict(pair_counts),
                "train_batch_means": {
                    k: statistics.mean(v) for k, v in per_head.items()
                },
            }
        )
        if best is None or score < best:
            best, best_epoch = score, epoch
            provenance = {
                **(metadata or {}),
                "result_mode": result_mode,
                "protocol_id": next(iter(protocols)),
                "development_families": sorted({x.split_key for x in train + valid}),
                "development_templates": sorted(
                    {template_signature(x.layout) for x in train + valid}
                ),
            }
            _atomic_checkpoint(
                {
                    "version": MODEL_VERSION,
                    "representation": VERSION,
                    "model_config": config,
                    "state": model.state_dict(),
                    "supervised_heads": supervised,
                    "epoch": epoch,
                    "seed": seed,
                    "loss_weights": asdict(weights),
                    "target_counts": dict(target_counts),
                    "validation": metrics,
                    "metadata": provenance,
                    "train_runs": [x.run_id for x in train],
                    "validation_runs": [x.run_id for x in valid],
                    "training_config": {
                        "learning_rate": learning_rate,
                        "weight_decay": weight_decay,
                        "batch_size": batch_size,
                        "max_cells": max_cells,
                        "noise": noise,
                        "selection_completion_weight": selection_completion_weight,
                        "epochs": epochs,
                    },
                },
                checkpoint,
            )
    return {
        "version": MODEL_VERSION,
        "best_epoch": best_epoch,
        "epochs": history,
        "supervised_heads": supervised,
        "target_counts": dict(target_counts),
        "train_status_counts": counts,
        "validation_status_counts": val_counts,
    }


def load_checkpoint(path, device="cpu"):
    raw = torch.load(path, map_location=device, weights_only=True)
    if (
        raw.get("version") not in (MODEL_VERSION, LEGACY_MODEL_VERSION)
        or raw.get("representation") != VERSION
    ):
        raise ValueError("cost checkpoint version mismatch")
    config = dict(raw["model_config"])
    if raw["version"] == LEGACY_MODEL_VERSION:
        config["execution_dataflow"] = False
    model = CostEstimator(**config).to(device)
    model.load_state_dict(raw["state"], strict=True)
    model.supervised_heads = set(raw["supervised_heads"])
    model.checkpoint_metadata = raw.get("metadata", {})
    return model.eval().requires_grad_(False)
