"""Continuous B, A, T and physical attribute parameters for a single query."""
import torch
from torch import nn
from torch.nn import functional as F

from physical_plan.matrix import OPERATORS
from .estimator import WIDTH, bucket, query_tensor

# T has one additional idle category; emitted PlanIR uses the original five columns.
IDLE = len(OPERATORS)
ATTRIBUTES = {
    "direction": ("forward", "reverse"),
    "access": ("enumerate", "extend", "verify_pair"),
    "implementation": ("binary", "wcoj"),
    "mode": ("full", "keyed"),
}


class MatrixSpace(nn.Module):
    def __init__(self, tree, capacity, stats, native, seed, *, atomic=False):
        super().__init__()
        m, p = len(tree.kind), len(tree.q["port_columns"])
        self.k = capacity
        rng = torch.Generator().manual_seed(seed)

        def parameter(*shape):
            return nn.Parameter(torch.randn(shape, generator=rng) * 0.1)

        self.B = parameter(m, capacity)
        self.A = parameter(capacity, capacity)
        self.T = parameter(capacity, IDLE + 1)
        self.pi = nn.ParameterDict(
            {name: parameter(capacity, len(options)) for name, options in ATTRIBUTES.items()}
        )
        self.order = parameter(capacity, p)
        self.segment = parameter(capacity, m)
        self.start = parameter(capacity, m)
        self.reuse = parameter(capacity, m)
        self.segments_enabled = native and not atomic
        for name, value in zip(
            ("nodes", "relations", "type_base", "mask_base"), query_tensor(tree.q, capacity, stats)
        ):
            self.register_buffer(name, value)
        compat = torch.zeros(m, IDLE)
        for i, kind in enumerate(tree.kind):
            ops = {"WALK"}
            if kind in ("*", "+") and not native:
                ops.add("FIX")
            if kind in ("|", "?") and not native:
                ops.add("UNION")
            if kind in ("AND", "/"):
                ops.add("JOIN")
            if kind in ("OUT", "=", "≠", "node_label"):
                ops.update(OPERATORS)
            if kind == "reference" and not native:
                ops.add("MAT")
            for op in ops:
                compat[i, OPERATORS.index(op)] = 1
        self.register_buffer("compatible", compat)
        enabled = torch.ones(IDLE + 1, dtype=torch.bool)
        if native or atomic:
            enabled[[OPERATORS.index("FIX"), OPERATORS.index("UNION")]] = False
        self.register_buffer("enabled", enabled)
        self.register_buffer("offdiag", ~torch.eye(capacity, dtype=torch.bool))
        self.register_buffer(
            "order_bins",
            torch.tensor(
                [[bucket(("precedes", a, b)) for b in range(p)] for a in range(p)], dtype=torch.long
            ).reshape(p, p),
        )
        for name in ("segment", "segment_start", "reuse"):
            self.register_buffer(
                name + "_bins", torch.tensor([bucket((name, i)) for i in range(m)])
            )

    def forward(self):
        t = self.T.masked_fill(~self.enabled, -torch.inf).softmax(-1)[:, :IDLE]
        active = t.sum(1)
        b = self.B.sigmoid() * (self.compatible @ t.T)
        a = self.A.sigmoid() * self.offdiag * active[:, None] * active[None, :]
        m, k = b.shape
        offset = len(self.nodes) - k
        x, adj, types, mask = (
            buf.clone() for buf in (self.nodes, self.relations, self.type_base, self.mask_base)
        )
        types[offset:] = t
        mask[offset:] = active
        adj[13, offset:, :m] = b.T
        adj[14, offset:, offset:] = a.T
        adj[16, offset:, offset:] = a
        attrs = x.new_zeros(k, WIDTH)
        gates = {
            "direction": t[:, 0] + t[:, 1],
            "access": t[:, 0],
            "implementation": t[:, 2],
            "mode": t[:, 4],
        }
        for field, opts in ATTRIBUTES.items():
            probs = self.pi[field].softmax(-1) * gates[field][:, None]
            for idx, value in enumerate(opts):
                attrs[:, bucket([field, value])] += probs[:, idx]
        p = self.order.shape[1]
        if p:
            pref = (self.order[:, :, None] - self.order[:, None, :]).sigmoid()
            pref = pref * (1 - torch.eye(p, device=x.device)) * t[:, 2, None, None]
            attrs.scatter_add_(1, self.order_bins.flatten().expand(k, -1), pref.flatten(1))
        if self.segments_enabled:
            weight = t[:, 0, None] * b.T
            for bins, probs in (
                (self.segment_bins, self.segment.sigmoid()),
                (self.segment_start_bins, self.start.softmax(1)),
                (self.reuse_bins, self.reuse.sigmoid()),
            ):
                attrs.scatter_add_(1, bins.expand(k, -1), weight * probs)
        x[offset:] = attrs
        coverage = F.relu(1 - b.sum(1)).square().mean()
        # Every active operator must receive its required number of providers.
        minimum = t[:, 1] + 2 * t[:, 2] + 2 * t[:, 3] + t[:, 4]
        arity = F.relu(minimum - a.sum(0)).square().mean()
        # Directed dependencies must be acyclic. trace(exp(A∘A))-k vanishes on DAGs.
        acyclic = (torch.linalg.matrix_exp(a.square() / k).diagonal().sum() - k) / k
        return (x, adj, types, mask), coverage + arity + acyclic

    def discrete_scores(self):
        """CPU logits used only after optimization; no computational graph retained."""

        def copy(x):
            return x.detach().cpu().tolist()

        return dict(
            B=copy(self.B),
            A=copy(self.A),
            T=copy(self.T),
            pi={name: copy(value) for name, value in self.pi.items()},
            order=copy(self.order),
            segment=copy(self.segment),
            start=copy(self.start),
            reuse=copy(self.reuse),
        )
