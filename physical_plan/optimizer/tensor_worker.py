"""Isolated tensor execution so the parent can enforce an experiment timeout."""
import json
import sys
import time

import torch

from .tensor_runtime import TensorGraph
from .workload import graph_from_files


def main():
    req = json.load(sys.stdin)
    device = req["device"]
    graph = graph_from_files(req["graph"], req.get("labels"))
    if device.startswith("cuda"):
        torch.cuda.reset_peak_memory_stats(device)
    started = time.monotonic()
    try:
        rows = TensorGraph(graph, device).execute(req["bundle"])
        seconds = time.monotonic() - started
        peak = (
            torch.cuda.max_memory_allocated(device) / 2**20 if device.startswith("cuda") else None
        )
        print(json.dumps(dict(rows=sorted(rows), seconds=seconds, peak_mib=peak, status="ok")))
    except torch.OutOfMemoryError:
        print(
            json.dumps(
                dict(rows=[], seconds=time.monotonic() - started, peak_mib=None, status="oom")
            )
        )


if __name__ == "__main__":
    main()
