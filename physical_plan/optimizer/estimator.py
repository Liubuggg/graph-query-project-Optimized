"""Differentiable query/port/slot graph and environment-conditioned estimator."""
import hashlib
import json
import math

import torch
from torch import nn
from torch.nn import functional as F

from .planning import decode

WIDTH = 64
RELATIONS = (
    17  # 7 syntax, 6 variable roles, ownership, service, ordered projection, reverse service
)


def bucket(value):
    key = json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    return int.from_bytes(hashlib.blake2b(key, digest_size=4).digest(), "big") % WIDTH


def context_values(values, names):
    result = torch.tensor([float(values[k]) for k in names], dtype=torch.float32)
    if not torch.isfinite(result).all():
        raise ValueError("nonfinite planning context")
    return result.sign() * torch.log1p(result.abs())


def query_tensor(q, k, stats=None):
    """Query-only features with k empty slot positions; shared by training and search."""
    m, p = len(q["node_features"]), len(q["port_columns"])
    n = m + p + k
    x = torch.zeros(n, WIDTH)
    adj = torch.zeros(RELATIONS, n, n)
    types = torch.zeros(n, 5)
    mask = torch.zeros(n)
    mask[: m + p] = 1
    names = {v: k for k, v in q["codebook"]["label_ids"].items()}
    for i, (kind, label) in enumerate(q["node_features"]):
        x[i, kind] = 1
        if kind in (1, 11):
            name = names[label]
            x[i, bucket(("label", name))] += 1
            key = "label_edges" if kind == 1 else "label_vertices"
            if stats and key in stats:
                count = stats[key].get(name, 0)
                if not math.isfinite(count) or count < 0:
                    raise ValueError("invalid label count")
                x[i, WIDTH - 1] += math.log1p(count)
        for j, v in enumerate(q["structure_matrix"][i]):
            if v:
                adj[v - 1, i, j] = 1
        for j, v in enumerate(q["port_matrix"][i]):
            if v:
                adj[6 + v, i, m + j] = 1
    for j, col in enumerate(q["port_columns"]):
        x[m + j, bucket(("port", col["kind"]))] = 1
        if col["kind"] in ("integer", "string"):
            x[m + j, bucket(col["value"])] += 1
    for i, v in enumerate(q["output_order"]):
        adj[15, m - 1, m + v] += 1 / (i + 1)
    return x, adj, types, mask


def attribute_tokens(field, value, config):
    """Decompose orders into reusable pairwise preferences and membership features."""
    if field == "variable_order":
        return [("precedes", a, b) for i, a in enumerate(value) for b in value[i + 1 :]]
    if field == "segments":
        return [("segment", i) for i in value]
    if field == "reuse":
        return [("reuse", i) for i, selected in zip(config["segments"], value) if selected]
    if field == "start_segment":
        return [("segment_start", config["segments"][value])]
    return [[field, value]]


def graph_tensor(bundle, slots=None, stats=None):
    plan = decode(bundle)
    q = plan["query_input"]
    m = len(q["node_features"])
    k = plan["slot_budget"] if slots is None else slots
    x, adj, types, mask = query_tensor(q, k, stats)
    offset = m + len(q["port_columns"])
    for op in plan["operators"]:
        j = op["id"]
        types[offset + j] = torch.tensor(bundle["M"][m + j][-5:])
        mask[offset + j] = 1
        adj[13, offset + j, op["components"]] = 1
        for field, value in op["attributes"].items():
            for token in attribute_tokens(field, value, op["attributes"]):
                x[offset + j, bucket(token)] += 1
    for e in plan["channels"]:
        a, b = offset + e["from"], offset + e["to"]
        adj[14, b, a] += 1
        adj[16, a, b] += 1
        x[b, bucket({k: v for k, v in e.items() if k not in ("from", "to")})] += 1
    return x, adj, types, mask


class Layer(nn.Module):
    def __init__(self):
        super().__init__()
        self.weights = nn.Parameter(torch.empty(RELATIONS, 128))
        nn.init.normal_(self.weights, std=0.1)
        self.linear = nn.Linear(128, 128)
        self.norm = nn.LayerNorm(128)

    def forward(self, h, adj):
        # Both ends see syntax and ownership; service direction has separate channels.
        a = torch.cat((adj[:14] + adj[:14].transpose(1, 2), adj[14:]))
        msg = torch.einsum("rij,jh,rh->ih", a, h, self.weights)
        msg = msg / a.sum((0, 2)).clamp_min(1).unsqueeze(1)
        return self.norm(h + F.gelu(self.linear(msg)))


class Estimator(nn.Module):
    def __init__(self, stats, environment, film=True):
        super().__init__()
        self.config = dict(stats=stats, environment=environment, film=film)
        self.embed = nn.Linear(WIDTH + 5 + len(stats), 128)
        self.env = nn.Sequential(nn.Linear(len(environment) + 2, 32), nn.GELU(), nn.Linear(32, 32))
        self.op = nn.Linear(5, 32, bias=False)
        self.modulate = nn.Sequential(nn.Linear(64, 64), nn.GELU(), nn.Linear(64, 256))
        self.layers = nn.ModuleList(Layer() for _ in range(3))
        self.attn = nn.Linear(128, 1)
        self.readout = nn.Sequential(nn.Linear(288, 128), nn.GELU(), nn.Linear(128, 64), nn.GELU())
        self.heads = nn.ModuleList(
            nn.Sequential(nn.Linear(d, 32), nn.GELU(), nn.Linear(32, 1)) for d in (64, 64, 65)
        )

    def forward(self, graph, context):
        device = self.embed.weight.device
        x, a, t, mask = [v.to(device) for v in graph]
        s = context_values(context["stats"], self.config["stats"]).to(device)
        env = context_values(context["environment"], self.config["environment"]).to(device)
        deadline = float(context["deadline_s"])
        if not math.isfinite(deadline) or deadline <= 0:
            raise ValueError("deadline_s must be positive")
        budget = context.get("memory_mib")
        if budget is not None and (not math.isfinite(budget) or budget <= 0):
            raise ValueError("memory_mib must be a positive pre-execution budget")
        env = torch.cat((env, env.new_tensor([float(budget is not None), math.log1p(budget or 0)])))
        g = self.env(env)
        h = self.embed(torch.cat((x, t, s.expand(len(x), -1)), 1))
        for i, layer in enumerate(self.layers):
            h = layer(h * mask[:, None], a)
            if i == 0 and self.config["film"]:
                gamma, beta = self.modulate(torch.cat((g.expand(len(t), -1), self.op(t)), 1)).chunk(
                    2, 1
                )
                h = h + t.sum(1, keepdim=True) * (gamma * h + beta)
        weights = torch.softmax(self.attn(h).flatten() + mask.clamp_min(1e-12).log(), 0)
        z = self.readout(torch.cat(((h * mask[:, None]).sum(0), weights @ h, g)))
        z_deadline = torch.cat((z, z.new_tensor([math.log1p(deadline)])))
        return torch.stack(
            (
                F.softplus(self.heads[0](z)[0]),
                F.softplus(self.heads[1](z)[0]),
                self.heads[2](z_deadline)[0],
            )
        )
