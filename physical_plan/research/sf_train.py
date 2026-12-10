"""Run one reproducible arm of the audited SF1 timing experiment."""
import argparse
from collections import Counter
from hashlib import sha256
from pathlib import Path

from .data import write_json
from .sf_snapshot import load
from .train import LossWeights, evaluate, fit, load_checkpoint

ARMS = {
    "A": (False, False, False),
    "B": (True, False, False),
    "C": (False, True, False),
    "D": (True, True, False),
    "D-timeout": (True, True, True),
}


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--dataset", type=Path, required=True)
    p.add_argument("--arm", choices=ARMS, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--device", default="cuda")
    p.add_argument("--epochs", type=int, default=60)
    p.add_argument("--seed", type=int, default=41)
    p.add_argument("--batch-size", type=int, default=4)
    p.add_argument("--short-scale-s", type=float, default=0.01)
    a = p.parse_args()
    snapshot, splits = load(a.dataset)
    for records in splits.values():
        for ex in records:
            # Match the previous development run's availability feature across
            # all arms. Raw utilization is still available in the snapshot.
            ex.environment = {"free_gib": ex.environment["free_gib"]}
    small, ranked, risky = ARMS[a.arm]
    weights = LossWeights(
        memory=0,
        completion=0.25 if risky else 0,
        ranking=0.2 if ranked else 0,
        timeout_lower_bound=0.25,
        timeout_ranking=0.2 if risky else 0,
    )
    # Train the risk head in the diagnostic arm. Risk-aware reranking can be
    # measured separately with a weight fixed on development evidence.
    dp = sha256(a.dataset.read_bytes()).hexdigest()
    a.out.mkdir(parents=True, exist_ok=False)
    checkpoint = a.out / "cost.pt"
    report = fit(
        splits["train"],
        splits["validation"],
        checkpoint,
        epochs=a.epochs,
        batch_size=a.batch_size,
        seed=a.seed,
        device=a.device,
        weights=weights,
        time_scale_s=a.short_scale_s if small else 1.0,
        metadata={
            "dataset_sha256": dp,
            "arm": a.arm,
            "graph_id": snapshot["graph_id"],
            "environment_features": ["free_gib"],
        },
    )
    model = load_checkpoint(checkpoint, a.device)
    scores = {
        split: evaluate(model, splits[split]) for split in ("train", "validation")
    }
    write_json(a.out / "training.json", report)
    write_json(a.out / "metrics.json", scores)
    print(
        a.arm,
        "complete",
        report["best_epoch"],
        dict(Counter((x.status for x in splits["train"]))),
        flush=True,
    )


if __name__ == "__main__":
    main()
