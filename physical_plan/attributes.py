"""Interpret binary attribute heads against their ordered, query-local vocabulary."""
from copy import deepcopy

from .matrix import bits, require


def attributes(catalog, pi, slots, links):
    for obj in (catalog, pi):
        require(isinstance(obj, dict) and set(obj) == {"slots", "edges"},
                "catalog and Pi each require slots and edges")
        require(isinstance(obj["slots"], dict), "slots must be keyed by slot ID")
    require(set(pi["slots"]) == set(catalog["slots"]), "Pi slot heads differ from catalog")
    for key, heads in catalog["slots"].items():
        require(isinstance(key, str) and key.isascii() and key.isdecimal()
                and str(int(key)) == key, "invalid slot ID")
        j = int(key)
        require(isinstance(heads, dict) and isinstance(pi["slots"][key], dict)
                and set(heads) == set(pi["slots"][key]), f"slot {j}: inconsistent head names")
        config = {}
        for field, options in heads.items():
            require(isinstance(options, list) and options, f"{key}.{field}: empty vocabulary")
            selected = bits(pi["slots"][key][field], len(options), f"{key}.{field}")
            require(len(selected) == (1 if j in slots else 0), f"{key}.{field}: invalid selection")
            if selected:
                config[field] = deepcopy(options[selected[0]])
        if j in slots:
            slots[j]["attributes"] = config
    require(all("attributes" in s for s in slots.values()), "missing active slot attributes")
    options = catalog["edges"]
    require(isinstance(options, list), "edge vocabulary must be a list")
    edges = [deepcopy(options[i]) for i in bits(pi["edges"], len(options), "Pi.edges")]
    for edge in edges:
        require(isinstance(edge, dict) and all(type(edge.get(f)) is int for f in ("from","to")),
                "invalid edge endpoints")
    require({(e["from"], e["to"]) for e in edges} == links, "Pi channels disagree with A")
    return edges
