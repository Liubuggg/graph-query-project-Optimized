"""Binding obligations derived from query syntax, independently of predicted schemas."""
from query_representation.encoding import NODE
from .matrix import require


def endpoints(query, row):
    roles = query["port_matrix"][row]
    return (next(i for i, r in enumerate(roles) if r in (1,6)),
            next(i for i, r in enumerate(roles) if r in (2,6)))


def check_walk(query, components):
    # A path constructor ties its owned children together, including a closure
    # whose iteration body uses private ports. AND by itself is not a traversal.
    parts = {i for i in components if query["node_features"][i][0] not in
             (NODE["AND"], NODE["OUT"], NODE["="], NODE["≠"])}
    if not parts:
        return
    bindings = {i: {v for v, role in enumerate(query["port_matrix"][i]) if role}
                for i in parts}
    reached = set()
    stack = [next(iter(parts))]
    while stack:
        i = stack.pop()
        if i not in reached:
            reached.add(i)
            stack.extend(j for j in parts - reached if bindings[i] & bindings[j]
                         or query["structure_matrix"][i][j] or query["structure_matrix"][j][i])
    require(reached == parts, "WALK cannot traverse disconnected query components")


def check_union(query, components, inputs, ancestry):
    for i in components:
        if query["node_features"][i][0] != NODE["|"]:
            continue
        branches = {j for j, role in enumerate(query["structure_matrix"][i]) if role == 3}
        for child in branches:
            start, end = endpoints(query, child)
            matching = [edge for edge, _ in inputs if child in ancestry[edge["from"]]]
            require(matching, "UNION missing a query branch")
            require(all([start,start] in e["mapping"] and [end,end] in e["mapping"] for e in matching),
                    "UNION must preserve branch endpoint roles")


def check_iteration(query, closure, edge, ancestry, direction):
    body = query["structure_matrix"][closure].index(4)
    require(body in ancestry[edge["from"]], "FIX provider does not implement the query body")
    u, v = endpoints(query, body)
    x, y = endpoints(query, closure)
    if direction == "reverse":
        u, v, x, y = v, u, y, x
    require(edge["body_key"] == u and x in edge["carry"] and v in edge["response"]
            and [u,u] in edge["mapping"] and [v,v] in edge["mapping"],
            "FIX must preserve origin and return the next frontier endpoint")
