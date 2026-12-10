"""Query-grouped validation and masked supervision from measured runs."""
import math
import random

import torch
from torch.nn import functional as F

from .estimator import Estimator, graph_tensor


def sample(record):
    status = record["status"]
    if status not in ("ok", "timeout", "oom"):
        raise ValueError("only completed, timeout and OOM observations are training labels")
    g = graph_tensor(record["bundle"], stats=record["context"]["stats"])
    return g, record


def loss(model, example):
    graph, r = example
    pred = model(graph, r["context"])
    ok = r["status"] == "ok"
    deadline = r["context"]["deadline_s"]
    if ok and (not math.isfinite(r["seconds"]) or r["seconds"] < 0):
        raise ValueError("invalid completion time")
    finished = float(ok and r["seconds"] <= deadline)
    value = F.binary_cross_entropy_with_logits(pred[2], pred.new_tensor(finished))
    if ok:
        value = value + F.smooth_l1_loss(pred[0], pred.new_tensor(math.log1p(r["seconds"])))
    elif r["status"] == "timeout":
        value = value + F.relu(math.log1p(deadline) - pred[0])
    if r.get("peak_mib") is not None and ok:
        if not math.isfinite(r["peak_mib"]) or r["peak_mib"] < 0:
            raise ValueError("invalid peak memory")
        value = value + F.smooth_l1_loss(pred[1], pred.new_tensor(math.log1p(r["peak_mib"])))
    return value


def train(records, epochs=50, seed=0, film=True, device="cpu"):
    if not records or epochs < 1:
        raise ValueError("training requires measurements and positive epochs")
    rng = random.Random(seed)
    torch.manual_seed(seed)
    backends = {r.get("backend", "external") for r in records}
    if len(backends) != 1:
        raise ValueError("train separate checkpoints for different execution backends")
    groups = sorted({r["query_group"] for r in records})
    if len(groups) < 2:
        raise ValueError("at least two independent query groups required for validation")
    rng.shuffle(groups)
    val = set(groups[: max(1, len(groups) // 5)])
    train_rows = [sample(r) for r in records if r["query_group"] not in val]
    val_rows = [sample(r) for r in records if r["query_group"] in val]
    ctx = train_rows[0][1]["context"]
    model = Estimator(
        sorted(k for k in ctx["stats"] if k not in ("label_edges", "label_vertices")),
        sorted(ctx["environment"]),
        film,
    ).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=0.001)
    best = None
    for epoch in range(epochs):
        model.train()
        rng.shuffle(train_rows)
        for row in train_rows:
            optimizer.zero_grad()
            loss(model, row).backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 5.0)
            optimizer.step()
        model.eval()
        with torch.no_grad():
            score = sum(float(loss(model, r)) for r in val_rows) / len(val_rows)
        if not math.isfinite(score):
            raise ValueError("nonfinite validation loss")
        if best is None or score < best["validation_loss"]:
            best = dict(
                format=2,
                config=model.config,
                state={k: v.detach().cpu().clone() for k, v in model.state_dict().items()},
                epoch=epoch + 1,
                validation_loss=score,
                validation_groups=sorted(val),
                training_groups=sorted(set(groups) - val),
                backend=next(iter(backends)),
                memory_supervised=any(
                    r.get("peak_mib") is not None and r["status"] == "ok" for _, r in train_rows
                ),
                seed=seed,
            )
    return best


def load(path, device="cpu"):
    ck = torch.load(path, map_location=device, weights_only=True)
    if ck.get("format") != 2:
        raise ValueError("checkpoint requires the current physical attribute feature schema (v2)")
    model = Estimator(**ck["config"]).to(device)
    model.seen_groups = set(ck["training_groups"] + ck["validation_groups"])
    model.memory_supervised = ck["memory_supervised"]
    model.backend = ck["backend"]
    model.load_state_dict(ck["state"])
    return model.eval().requires_grad_(False)
