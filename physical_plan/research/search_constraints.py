"""Continuous relaxation of the variable cells of a fixed three-matrix layout.

Coverage and port propagation are differentiable necessary-condition guides.
The discrete rule checker proves scoped task coverage, liveness and correlation.
All independent variables live in the M and U coordinates, including idle slots.
"""
import torch
from torch import nn
from torch.nn import functional as F


def union_probability(values, axis):
    """Noisy OR, exact on booleans including the empty disjunction."""
    return 1 - (1 - values).prod(dim=axis)


def binary_residual(values):
    if not values.numel():
        return values.sum()
    return (4 * values * (1 - values)).mean()


def _mean(items, zero):
    return torch.stack([t.reshape(()) for t in items]).mean() if items else zero


class SoftSpace(nn.Module):
    """Static impossible assignments have no trainable parameter at all."""

    def __init__(
        self, layout, seed=0, *, dtype=torch.float32, pilot=False, explicit_plus=False
    ):
        super().__init__()
        self.layout = layout
        self.pilot = pilot
        n, k, p = len(layout.kinds), len(layout.slots), len(layout.ports)
        self.n, self.k, self.p = n, k, p
        self.register_buffer("fixed", torch.tensor(layout.S, dtype=dtype))
        self.register_buffer(
            "ports",
            torch.tensor(layout.Vs, dtype=dtype)
            .maximum(torch.tensor(layout.Vt, dtype=dtype))
            .reshape(n, p),
        )
        self.parts = {}
        self.logits = nn.ParameterDict()
        generator = torch.Generator().manual_seed(seed)

        def register(name, mask):
            index = mask.flatten().nonzero().flatten()
            self.register_buffer(name + "_index", index)
            self.parts[name] = tuple(mask.shape)
            self.logits[name] = nn.Parameter(
                torch.randn(len(index), generator=generator, dtype=dtype) * 0.01
            )

        cover = torch.zeros(k, n, dtype=torch.bool)
        dependencies = ~torch.eye(k, dtype=torch.bool)
        for i, op in enumerate(layout.slots):
            for j, kind in enumerate(layout.kinds):
                cover[i, j] = (
                    (op == "WALK" and layout.endpoints[j] is not None)
                    or (
                        op == "JOIN"
                        and kind in {"LABEL", "CONCAT", "EQ", "NEQ", "NODE_LABEL"}
                    )
                    or (op == "UNION" and kind in {"ALT", "OPT"})
                    or (
                        op == "FIX"
                        and (
                            kind == "STAR"
                            or kind == "PLUS"
                            and (not pilot or explicit_plus)
                        )
                    )
                    or (op == "MAT" and layout.endpoints[j] is not None)
                )
        port_mask = torch.zeros(len(layout.u_rows), p, dtype=torch.bool)
        for r, (i, step) in enumerate(layout.u_rows):
            if layout.slots[i] == "WALK":
                # A mid-spine entry is always an endpoint of some fragment.
                for ends in layout.endpoints:
                    if ends:
                        port_mask[r, list(ends)] = True
            elif layout.slots[i] == "JOIN" and step:
                port_mask[r] = self.ports.bool().any(0)
        register("cover", cover)
        register("deps", dependencies)
        register("mat", torch.ones(k, dtype=torch.bool))
        for i, (slot, step) in enumerate(layout.u_rows):
            if layout.slots[slot] == "JOIN":
                for j, args in layout.predicates.items():
                    if layout.kinds[j] == "NODE_LABEL":
                        port_mask[i, args[0]] = True
        register("order", port_mask)
        self.register_buffer("port_mask", port_mask)
        self.register_buffer(
            "walk_rows",
            torch.tensor(
                [layout.slots[i] == "WALK" for i, _ in layout.u_rows], dtype=torch.bool
            ),
        )
        self.register_buffer(
            "owners", torch.tensor([i for i, _ in layout.u_rows], dtype=torch.long)
        )
        self.register_buffer(
            "is_walk", torch.tensor([s == "WALK" for s in layout.slots])
        )
        self.register_buffer(
            "is_join", torch.tensor([s == "JOIN" for s in layout.slots])
        )
        roles = torch.tensor(
            [
                [kind == tag for tag in ("LABEL", "NODE_LABEL", "CONCAT")]
                for kind in layout.kinds
            ],
            dtype=torch.bool,
        )
        self.register_buffer("input_role", roles)
        # A WALK covering one regular expression can substitute more than
        # one complete materialized descendant. Ordinary binding-driven WALK
        # has one upstream. A universal one-input penalty biases valid caches.
        descendants = [0] * n
        for i, children in enumerate(layout.children):
            descendants[i] = sum(1 + descendants[c] for c in children)
        self.register_buffer(
            "extra_cached_inputs",
            torch.tensor([max(0, d - 1) for d in descendants], dtype=dtype),
        )
        self.register_buffer(
            "is_materializer", torch.tensor([s == "MAT" for s in layout.slots])
        )
        self.join_blocks = [
            (j, [r for r, (s, _) in enumerate(layout.u_rows) if s == j])
            for j in range(k)
            if layout.slots[j] == "JOIN"
        ]

    def dense(self, name, tau):
        param = self.logits[name]
        return (
            param.new_zeros(self.parts[name])
            .flatten()
            .scatter(0, getattr(self, name + "_index"), param / tau)
            .reshape(self.parts[name])
        )

    def relaxation(self, tau):
        if not tau > 0:
            raise ValueError("temperature must be positive")

        def switch(name):
            x = self.logits[name]
            return (
                x.new_zeros(self.parts[name])
                .flatten()
                .scatter(0, getattr(self, name + "_index"), (x / tau).sigmoid())
                .reshape(self.parts[name])
            )

        b, d, m = (switch(name) for name in ("cover", "deps", "mat"))
        active = union_probability(torch.cat((b, d), 1), 1)
        raw_order = self.dense("order", tau)
        # A masked finite minimum avoids nan on the unused rows of FIX/UNION.
        logits = raw_order.masked_fill(
            ~self.port_mask, torch.finfo(raw_order.dtype).min
        )
        entry = logits.softmax(1) * self.port_mask
        u = (
            torch.where(self.walk_rows[:, None], entry, switch("order"))
            * active[self.owners, None]
        )
        upper = F.pad(self.fixed, (0, self.k + 1))
        mtx = torch.cat((upper, torch.cat((b, d, m[:, None]), 1)))
        return mtx, u

    def residuals(self, matrix, u):
        n, k = self.n, self.k
        b, d, m = matrix[n:, :n], matrix[n:, n:-1], matrix[n:, -1]
        active = union_probability(torch.cat((b, d), 1), 1)
        zero = matrix.sum() * 0
        # Unique sink plus acyclic ordinary edges entails reachability of the root.
        consumers = union_probability(d, 0)
        sinks = active * (1 - consumers)
        dag_device = "cpu" if d.device.type == "mps" else d.device
        e = (d / max(1, k)).to(device=dag_device, dtype=torch.float64)
        acyclic = (torch.linalg.matrix_exp(e).diagonal().sum() - k).to(d)
        struct = [
            (sinks.sum() - 1).square(),
            acyclic,
            F.relu(d - active[None, :]).square().mean(),
            F.relu(m - active).square().mean(),
        ]
        counts = d.sum(1)
        allowed_arity = []
        for i, op in enumerate(self.layout.slots):
            if op == "WALK":
                bound = active[i] + b[i] @ self.extra_cached_inputs
                allowed_arity.append(F.relu(counts[i] - bound).square())
            if op in {"FIX", "MAT"}:
                allowed_arity.append((counts[i] - active[i]).square())
            if op == "UNION":
                required = sum(
                    (
                        b[i, c] * len(self.layout.children[c])
                        for c, typ in enumerate(self.layout.kinds)
                        if typ in {"ALT", "OPT"}
                    ),
                    zero,
                )
                allowed_arity.append((counts[i] - required).square())
        struct.append(_mean(allowed_arity, zero))

        # Walk over a region satisfies its descendants in one operation. An
        # exposed concat can also be proved by enforcing both children at
        # their common private port. ALT/FIX require their own consumer.
        coverage = []
        for j, op in enumerate(self.layout.kinds):
            walk = union_probability(b[self.is_walk, j], 0)
            materializer = union_probability(b[self.is_materializer, j], 0)
            alternative = union_probability(
                b[~(self.is_walk | self.is_materializer), j], 0
            )
            kids = self.layout.children[j]
            if kids:
                body = torch.stack([coverage[c] for c in kids]).prod()
                other = body if op == "CONCAT" else alternative * body
            else:
                other = alternative
            # A complete materialized identical expression can service this
            # occurrence; its descendant occurrence IDs belong to the source.
            coverage.append(1 - (1 - walk) * (1 - other) * (1 - materializer))
        sem = [(1 - coverage[i]).square() for i in self.layout.roots]

        # Soft schema upper bound. Carry supplier ports along ordinary edges.
        # Exact liveness, scoping and paired correlation are checked at decode.
        directed_ports = self.ports.clone()
        for occurrence, args in self.layout.predicates.items():
            if self.layout.kinds[occurrence] == "NODE_LABEL":
                directed_ports[occurrence, args[0]] = 1
        direct = (b @ directed_ports).clamp(max=1)
        # A complete single-fragment result guarantees both of its formal
        # endpoints. Other providers can project dead witnesses; leaving their
        # uncertain columns to the exact decoder is sound on binary plans.
        count = b.sum(1, keepdim=True)
        no_extra_region = (1 - (count - b)).clamp(min=0, max=1)
        no_input = (1 - d).prod(1, keepdim=True)
        complete_pair = self.is_walk[:, None] * b * no_extra_region * no_input
        solo = complete_pair @ directed_ports
        guaranteed = solo.clamp(max=1)
        exposed = direct
        for _ in range(k):
            exposed = torch.maximum(direct, (d @ exposed).clamp(max=1))
        interface = []
        direct_inputs = self.input_role[:, :2].any(1)
        for j, rows in self.join_blocks:
            block = u[rows]
            # Direct label and node restrictions introduce known columns. A
            # comparison can use a constant without binding it in the WCOJ.
            must = torch.maximum(
                (b[j, direct_inputs] @ directed_ports[direct_inputs]).clamp(max=1),
                (d[j] @ guaranteed).clamp(max=1),
            )
            may = exposed[j]
            mass = block.sum(0)
            interface.append(
                (
                    F.relu(must - mass).square()
                    + F.relu(mass - may).square()
                    + F.relu(mass - 1).square()
                ).mean()
            )
            steps = block.sum(1)
            interface.append(F.relu(steps - active[j]).square().mean())
            if len(rows) > 1:
                interface.append(F.relu(steps[1:] - steps[:-1]).square().mean())
            if not self.pilot:
                # P0 derives required binary indexes from JOIN dependencies.
                # Exact input shape is checked separately at native compile time.
                interface.append(F.relu(d[j] - m).square().mean())
        # A WALK entry may be an interior cut of an unconditional concat spine.
        # Endpoints inside an ALT or iteration are private to that branch/call.
        walk_entries = torch.zeros_like(self.ports)
        for j, kids in enumerate(self.layout.children):
            walk_entries[j] = self.ports[j]
            if self.layout.kinds[j] == "CONCAT":
                for c in kids:
                    walk_entries[j] = torch.maximum(walk_entries[j], walk_entries[c])
        allowed = (b @ walk_entries).clamp(max=1)
        if self.walk_rows.any():
            interface.append(
                F.relu(u[self.walk_rows] - allowed[self.owners[self.walk_rows]])
                .square()
                .mean()
            )
        binary = [
            binary_residual(q.flatten()[getattr(self, name + "_index")])
            for q, name in [(b, "cover"), (d, "deps"), (m, "mat"), (u, "order")]
            if getattr(self, name + "_index").numel()
        ]
        return {
            "structure": _mean(struct, zero),
            "semantics": _mean(sem, zero),
            "interface": _mean(interface, zero),
            "binary": _mean(binary, zero),
        }
