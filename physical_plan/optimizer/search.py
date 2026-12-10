"""Online optimization of an initially unassigned physical plan matrix."""
import math
import time

import torch
from torch.nn import functional as F

from query_representation import compile_query
from .constrained_decode import Projection
from .estimator import graph_tensor
from .matrix_space import MatrixSpace
from .planning import QueryTree


def optimize(
    model,
    source,
    context,
    *,
    slot_budget=32,
    steps=40,
    seed=0,
    atomic=False,
    native=False,
    memory_mib=None
):
    """Freeze theta, update only query-local logits, then construct one hard plan."""
    started = time.perf_counter()
    if type(slot_budget) is not int or slot_budget < 1 or type(steps) is not int or steps < 0:
        raise ValueError("slot_budget must be positive and steps nonnegative")
    if memory_mib is None:
        memory_mib = context.get("memory_mib")
    else:
        context = {**context, "memory_mib": memory_mib}
    if memory_mib is not None and (
        not math.isfinite(memory_mib)
        or memory_mib <= 0
        or not getattr(model, "memory_supervised", True)
    ):
        raise ValueError(
            "memory budget requires a positive finite value and supervised memory head"
        )

    native = native or getattr(model, "backend", None) == "curpq"
    tree = QueryTree(compile_query(source, numeric=True))
    device = next(model.parameters()).device
    model.eval().requires_grad_(False)
    space = MatrixSpace(tree, slot_budget, context["stats"], native, seed, atomic=atomic).to(device)
    optimizer = torch.optim.Adam(space.parameters(), lr=0.12)
    for _ in range(steps):
        soft, constraint = space()
        pred = model(soft, context)
        objective = pred[0] + F.softplus(-pred[2]) + constraint
        if memory_mib is not None:
            objective += F.relu(pred[1] - math.log1p(memory_mib))
        optimizer.zero_grad()
        objective.backward()
        torch.nn.utils.clip_grad_norm_(space.parameters(), 5.0, error_if_nonfinite=True)
        optimizer.step()

    with torch.no_grad():
        bundle, plan = Projection(
            tree, space.discrete_scores(), atomic=atomic, native=native
        ).build()
        pred = model(graph_tensor(bundle, stats=context["stats"]), context)
        return dict(
            bundle=bundle,
            plan=plan,
            slot_budget=slot_budget,
            gradient_steps=steps,
            planning_s=time.perf_counter() - started,
            prediction=dict(
                seconds=math.expm1(float(pred[0])),
                peak_mib=math.expm1(float(pred[1]))
                if getattr(model, "memory_supervised", True)
                else None,
                completion_probability=float(pred[2].sigmoid()),
            ),
        )
