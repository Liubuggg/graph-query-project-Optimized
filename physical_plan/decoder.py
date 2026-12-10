"""Recover a self-contained operator graph from the logical input and (M, Pi)."""
from copy import deepcopy
from graphlib import CycleError, TopologicalSorter

from query_representation import compile_query, encode_matrices
from query_representation.encoding import NODE

from .attributes import attributes
from .matrix import require, skeleton
from .query_input import validate_query
from .validation import validate_interfaces


def decode_plan(query, matrix, pi, catalog, *, capabilities=None):
    """query is source text or a trusted X_Q emitted by query_representation."""
    if isinstance(query, str):
        query = compile_query(query, numeric=True)
    else:
        require(isinstance(query, dict), "query must be text or an X_Q object")
        if "schema_version" not in query:
            try:
                query = encode_matrices(query)
            except (KeyError, IndexError, TypeError, AttributeError) as exc:
                raise ValueError("invalid symbolic X_Q") from exc
    validate_query(query)
    features = query["node_features"]
    slots, links = skeleton(matrix, len(features))
    edges = attributes(catalog, pi, slots, links)
    require(all(int(key) < len(matrix) - len(features) for key in catalog["slots"]),
            "attribute slot exceeds budget")
    roots = [j for j, s in slots.items() if any(features[i][0] == NODE["OUT"]
                                                for i in s["components"])]
    require(len(roots) == 1, "OUT needs exactly one owner")
    root = roots[0]
    dependencies = {j: set() for j in slots}
    for provider, consumer in sorted(links):
        dependencies[consumer].add(provider)
    try:
        order = list(TopologicalSorter(dependencies).static_order())
    except CycleError as exc:
        raise ValueError("cyclic provider dependencies; encode iteration inside FIX") from exc
    reachable = {root}
    for j in reversed(order):
        if j in reachable:
            reachable.update(dependencies[j])
    require(reachable == set(slots), "active slots disconnected from OUT")
    validate_interfaces(query, slots, edges, capabilities, order)
    return {"format": "rpq-physical-plan-v1", "query_input": deepcopy(query),
            "slot_budget": len(matrix) - len(features), "root": root,
            "dependency_order": order, "operators": list(slots.values()), "channels": edges,
            "projection": list(query["output_order"]), "distinct": query["distinct"]}
