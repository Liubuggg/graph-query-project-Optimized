"""Model features for exact and relaxed P0 execution dataflow."""
import torch

from collections import defaultdict

from .execution_dataflow import (
    PREPARATION_ROLES,
    derive_execution_dataflow,
)
from .representation import HardPlan, validate_plan


def layout_features(layout, ref):
    n = len(layout.kinds)
    descendants = [[0] * n for _ in range(n)]
    for root, children in enumerate(layout.children):
        pending = list(children)
        while pending:
            node = pending.pop()
            descendants[root][node] = 1
            pending.extend(layout.children[node])
    slots = {
        kind: ref.new_tensor([op == kind for op in layout.slots])
        for kind in ("JOIN", "WALK", "UNION", "FIX", "MAT")
    }
    return (
        ref.new_tensor(descendants),
        slots,
        ref.new_tensor([kind == "LABEL" for kind in layout.kinds]),
        ref.new_tensor(layout.Vs),
        ref.new_tensor(layout.Vt),
    )


def exact_features(layout, M, U, B, D):
    def binary_rows(matrix):
        if isinstance(matrix, torch.Tensor):
            matrix = matrix.detach().tolist()
        if any(cell not in (0, 1) for row in matrix for cell in row):
            raise ValueError("exact execution features require binary matrices")
        return [[int(cell) for cell in row] for row in matrix]

    plan = HardPlan(binary_rows(M), binary_rows(U))
    flow = derive_execution_dataflow(layout, validate_plan(layout, plan))
    reads = defaultdict(list)
    for read in flow.reads:
        reads[read.role].append((read.consumer, read.producer))

    def encode(ref, entries, shape):
        table = torch.zeros(shape, dtype=ref.dtype)
        for row, column in entries:
            table[row, column] += 1
        return table.to(ref.device)

    return (
        {role: encode(D, pairs, D.shape) for role, pairs in reads.items()},
        encode(
            B,
            (
                (event.producer, PREPARATION_ROLES.index(event.role))
                for event in flow.preparations
            ),
            (B.shape[0], len(PREPARATION_ROLES)),
        ),
        encode(B, flow.direct_labels, B.shape),
    )


def relaxed_features(static, B, D, mat):
    """Surrogates for candidate search. Discrete scope and alias proofs happen at decode."""
    descendants, slots, is_label, sources, targets = static
    join = slots["JOIN"][:, None]
    walk = slots["WALK"][:, None]
    fix = slots["FIX"][:, None]
    alias = slots["MAT"][:, None]
    # Cache substitution connects a selected expression to a stored subexpression.
    # A soft footprint can cover more than one possible expression.
    nested = ((B @ descendants) @ B.T).clamp(0, 1)
    cache = D * walk * nested * mat[None, :]
    binding = D * walk - cache
    provided = (B @ (sources + targets)).clamp(0, 1)
    two_ends = ((B @ sources).clamp(0, 1) @ provided.T).clamp(0, 1) * (
        (B @ targets).clamp(0, 1) @ provided.T
    ).clamp(0, 1)
    reads = {
        "wcoj_index": D * join,
        "binding_rows": binding * (1 - two_ends),
        "verify_rows": binding * two_ends,
        "cache_index": cache,
        "union_rows": D * slots["UNION"][:, None],
        "alias": D * alias,
        "frontier": D * fix * (1 - mat[None, :]),
        "closure_index": D * fix * mat[None, :],
    }
    # A preparation belongs to its producer regardless of consumer fan-out.
    required = 1 - (1 - reads["wcoj_index"]).prod(dim=0)
    private_fix = (
        (D * fix).sum(dim=0).clamp(0, 1)
        * (1 - (D * (1 - fix)).sum(dim=0).clamp(0, 1))
        * slots["WALK"]
    )
    can_prepare = 1 - slots["MAT"]
    preparations = torch.stack(
        (
            required * (1 - private_fix) * can_prepare,
            mat * (1 - required) * (1 - private_fix) * can_prepare,
            mat * private_fix,
        ),
        dim=1,
    )
    return reads, preparations, B * join * is_label[None, :]
