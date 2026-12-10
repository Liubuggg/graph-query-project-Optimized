"""Differentiable cost of hard and relaxed three-matrix cuRPQ plans (torch >= 2.2)."""
from __future__ import annotations

import math
from dataclasses import dataclass

import torch
from torch import Tensor, nn
from torch.nn import functional as F

from .execution_dataflow import PREPARATION_ROLES, READ_ROLES
from .execution_features import exact_features, layout_features, relaxed_features
from .representation import TYPES, VERSION

LEGACY_MODEL_VERSION = "curpq-cost-44-v1"
MODEL_VERSION = "curpq-cost-44-v2"
ENV_FIELDS = ("free_gib", "budget_gib", "utilization")
STATIC_ROLES = (
    "first",
    "second",
    "alternative",
    "body",
    "source",
    "target",
    "operand",
    "call_source",
    "call_target",
)
PLAN_ROLES = ("component", "dependency", "entry", "binding", "binding_position")
ROLES = STATIC_ROLES + PLAN_ROLES
WIDTH = 128


def environment_values(snapshot=None):
    """Planning-time snapshot. Missing is distinct from measured zero."""
    snapshot = {} if snapshot is None else snapshot
    if not isinstance(snapshot, dict) or set(snapshot) - set(ENV_FIELDS):
        raise ValueError(f"expected planning-time environment fields {ENV_FIELDS}")
    values, known = [], []
    for field in ENV_FIELDS:
        raw = snapshot.get(field)
        if raw is None:
            values.append(0.0)
            known.append(0.0)
            continue
        if isinstance(raw, bool) or not isinstance(raw, (float, int)):
            raise ValueError(f"invalid {field}")
        if not math.isfinite(raw) or raw < 0 or (field == "utilization" and raw > 1):
            raise ValueError(f"invalid {field}")
        values.append(float(raw) if field == "utilization" else math.log1p(raw))
        known.append(1.0)
    return values + known


@dataclass
class PreparedLayout:
    X: Tensor
    n: int
    k: int
    p: int
    fixed_edges: dict
    slot_types: Tensor
    u_owner: Tensor
    u_step: Tensor
    layout: object
    execution: tuple | None

    @classmethod
    def from_layout(cls, layout, device, dtype, execution_dataflow=True):
        if layout.version != VERSION:
            raise ValueError("unrecognized three-matrix representation version")
        n, k, p = len(layout.kinds), len(layout.slots), len(layout.ports)
        if not n or not k or not p:
            raise ValueError("the query needs syntax, physical slots and ports")
        edges = {role: [] for role in STATIC_ROLES}
        for i, children in enumerate(layout.children):
            kind = layout.kinds[i]
            for pos, j in enumerate(children):
                role = (
                    ("first", "second")[pos]
                    if kind == "CONCAT"
                    else ("alternative" if kind == "ALT" else "body")
                )
                edges[role].append((j, i))
                if kind in ("STAR", "PLUS"):
                    src, dst = layout.endpoints[j]
                    edges["call_source"].append((n + k + src, i))
                    edges["call_target"].append((n + k + dst, i))
        for i, ports in layout.predicates.items():
            edges["operand"].extend((n + k + v, int(i)) for v in ports)
        for matrix, role in ((layout.Vs, "source"), (layout.Vt, "target")):
            for i, row in enumerate(matrix):
                edges[role].extend((n + k + j, i) for j, val in enumerate(row) if val)

        def indices(data):
            return torch.as_tensor(data, device=device, dtype=torch.long)

        fixed = {
            name: tuple(indices(idx) for idx in zip(*pairs))
            for name, pairs in edges.items()
            if pairs
        }
        features = torch.as_tensor(layout.X, device=device, dtype=dtype)
        return cls(
            features,
            n,
            k,
            p,
            fixed,
            indices([TYPES.index(op) - 15 for op in layout.slots]),
            indices([slot for slot, step in layout.u_rows]),
            indices([step for slot, step in layout.u_rows]),
            layout,
            layout_features(layout, features) if execution_dataflow else None,
        )


class RelationalLayer(nn.Module):
    def __init__(self, execution_dataflow):
        super().__init__()
        self.self_projection = nn.Linear(WIDTH, WIDTH)
        roles = ROLES + (*READ_ROLES, "direct_label") if execution_dataflow else ROLES
        self.send = nn.ModuleDict(
            {r: nn.Linear(WIDTH, WIDTH, bias=False) for r in roles}
        )
        self.reply = nn.ModuleDict(
            {r: nn.Linear(WIDTH, WIDTH, bias=False) for r in roles}
        )
        self.norm = nn.LayerNorm(WIDTH)

    def forward(self, h, layout, blocks, reads, direct_labels):
        result = self.self_projection(h)
        for role, (src, dst) in layout.fixed_edges.items():
            result = result.index_add(0, dst, self.send[role](h.index_select(0, src)))
            result = result.index_add(0, src, self.reply[role](h.index_select(0, dst)))
        # Each block uses destination rows and sender columns. Dense block products
        # propagate derivatives even into currently-zero *permitted* soft cells.
        syntax, slots, ports = h.split((layout.n, layout.k, layout.p))
        ts, tw, tv = result.split((layout.n, layout.k, layout.p))
        B, D, entry, bind, positioned = blocks
        tw = tw + self.send["component"](B @ syntax)
        ts = ts + self.reply["component"](B.T @ slots)
        tw = (
            tw
            + self.send["dependency"](D @ slots)
            + self.reply["dependency"](D.T @ slots)
        )
        if direct_labels is not None:
            tw = tw + self.send["direct_label"](direct_labels @ syntax)
            ts = ts + self.reply["direct_label"](direct_labels.T @ slots)
        for role, table in reads.items():
            tw = tw + self.send[role](table @ slots) + self.reply[role](table.T @ slots)
        for role, table in (
            ("entry", entry),
            ("binding", bind),
            ("binding_position", positioned),
        ):
            tw = tw + self.send[role](table @ ports)
            tv = tv + self.reply[role](table.T @ slots)
        return self.norm(h + F.relu(torch.cat((ts, tw, tv))))


def _head(inputs):
    return nn.Sequential(nn.Linear(inputs, 32), nn.ReLU(), nn.Linear(32, 1))


class CostEstimator(nn.Module):
    def __init__(
        self, *, auxiliary=False, film=True, execution_dataflow=True, time_scale_s=1.0
    ):
        super().__init__()
        if not math.isfinite(time_scale_s) or time_scale_s <= 0:
            raise ValueError("time scale must be positive and finite")
        self.time_scale_s = float(time_scale_s)
        self.use_film = film
        self.use_execution_dataflow = execution_dataflow
        if execution_dataflow:
            self.preparation_projection = nn.Linear(
                len(PREPARATION_ROLES), WIDTH, bias=False
            )
        self.node_projection = nn.Linear(44, WIDTH)
        self.mat_vector = nn.Parameter(torch.empty(WIDTH))
        nn.init.normal_(self.mat_vector, std=0.04)
        self.environment_mlp = nn.Sequential(
            nn.Linear(6, 32), nn.ReLU(), nn.Linear(32, 32)
        )
        self.slot_embedding = nn.Embedding(5, 32)
        self.film = nn.Sequential(
            nn.Linear(64, 64), nn.ReLU(), nn.Linear(64, 2 * WIDTH)
        )
        nn.init.zeros_(self.film[-1].weight)
        nn.init.zeros_(self.film[-1].bias)
        self.layers = nn.ModuleList(
            RelationalLayer(execution_dataflow) for _ in range(3)
        )
        self.attention = nn.Sequential(
            nn.Linear(WIDTH, 32), nn.Tanh(), nn.Linear(32, 1, bias=False)
        )
        self.shared = nn.Sequential(
            nn.Linear(288, WIDTH), nn.ReLU(), nn.Linear(WIDTH, 64), nn.ReLU()
        )
        self.time_head, self.memory_head, self.finish_head = (
            _head(64),
            _head(64),
            _head(65),
        )
        self.aux_head = nn.Linear(64, 1) if auxiliary else None
        self.supervised_heads = set()

    def time_to_seconds(self, log_time):
        return self.time_scale_s * math.expm1(log_time)

    def prepare(self, layout):
        anchor = self.mat_vector
        return PreparedLayout.from_layout(
            layout, anchor.device, anchor.dtype, self.use_execution_dataflow
        )

    def forward(
        self, layout, M, U, environment=None, deadline_s=900.0, *, relaxed=None
    ):
        if not math.isfinite(deadline_s) or deadline_s <= 0:
            raise ValueError("deadline_s must be positive finite seconds")
        static = layout if isinstance(layout, PreparedLayout) else self.prepare(layout)
        x, n, k, p = static.X, static.n, static.k, static.p

        def tensor(val):
            return torch.as_tensor(val, device=x.device, dtype=x.dtype)

        raw_M, raw_U = M, U
        M, U = tensor(M), tensor(U)
        if M.shape != (n + k, n + k + 1) or U.shape != (len(static.u_owner), p):
            raise ValueError("plan table shape disagrees with query layout")
        B, D, mat = M[n:, :n], M[n:, n:-1], M[n:, -1]
        owner, step = static.u_owner, static.u_step
        walk = (step == 0) & (static.slot_types[owner] == TYPES.index("WALK") - 15)
        join = step > 0

        def fold(weights):
            return x.new_zeros((k, p)).index_add(0, owner, U * weights[:, None])

        blocks = (
            B,
            D,
            fold(walk),
            fold(join),
            fold(join / step.clamp(min=1).to(x.dtype)),
        )
        active_u = x.new_zeros(k).scatter_reduce(0, owner, U.amax(dim=1), reduce="amax")
        active_slots = torch.stack(
            (B.amax(1), D.amax(1), D.amax(0), mat, active_u)
        ).amax(0)
        active = torch.cat((x.new_ones(n), active_slots, x.new_ones(p)))
        materialized = F.pad(mat, (n, p))
        h = self.node_projection(x)
        reads, direct_labels = {}, None
        if self.use_execution_dataflow:
            if relaxed is None:
                relaxed = M.requires_grad or U.requires_grad
            if relaxed:
                reads, preparation, direct_labels = relaxed_features(
                    static.execution, B, D, mat
                )
            else:
                reads, preparation, direct_labels = exact_features(
                    static.layout, raw_M, raw_U, B, D
                )
            # Normalize away redundant explicit bits on required indexes. The
            # typed work remains visible through the shared preparation features.
            h = h + F.pad(self.preparation_projection(preparation), (0, 0, n, p))
        else:
            h = h + materialized[:, None] * self.mat_vector
        h = F.relu(h)
        g = self.environment_mlp(tensor(environment_values(environment)))
        for i, layer in enumerate(self.layers):
            h = layer(h, static, blocks, reads, direct_labels)
            if i == 0 and self.use_film:
                kind = self.slot_embedding(static.slot_types)
                gamma, beta = self.film(
                    torch.cat((g.expand(k, -1), kind), dim=1)
                ).chunk(2, -1)
                h = torch.cat((h[:n], (1 + gamma) * h[n : n + k] + beta, h[n + k :]))
        scores = self.attention(h).squeeze(-1)
        # Keep the derivative of a zero-weight slot. Bounded tanh and shifting
        # by the overall maximum stabilize weights on padded and real slots.
        weight = active * (scores - scores.max()).exp()
        att = (weight / weight.sum()) @ h
        z = self.shared(torch.cat((active @ h, att, g)))
        finish_input = torch.cat((z, tensor([math.log1p(deadline_s)])))
        pred = {
            "log_time": F.softplus(self.time_head(z)).squeeze(-1),
            "log_memory": F.softplus(self.memory_head(z)).squeeze(-1),
            "finish_logit": self.finish_head(finish_input).squeeze(-1),
        }
        if self.aux_head is not None:
            pred["log_materialization"] = self.aux_head(z).squeeze(-1)
        return pred
