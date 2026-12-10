"""Derive P0 preparation and consumption from a validated three-matrix program."""
from dataclasses import dataclass

from .interfaces import pilot_interfaces, required_join_materializations

READ_ROLES = (
    "wcoj_index",
    "binding_rows",
    "verify_rows",
    "cache_index",
    "union_rows",
    "alias",
    "frontier",
    "closure_index",
)
PREPARATION_ROLES = ("required_index", "explicit_index", "closure_body_index")


@dataclass(frozen=True)
class Preparation:
    producer: int
    owner: int
    role: str


@dataclass(frozen=True)
class Read:
    producer: int
    consumer: int
    role: str
    port_mapping: tuple = ()
    direction: str | None = None
    input_slot: int | None = None
    columns: tuple[int, ...] = ()
    keys: tuple[int, ...] = ()


@dataclass(frozen=True)
class ExecutionDataflow:
    preparations: tuple[Preparation, ...]
    reads: tuple[Read, ...]
    direct_labels: tuple[tuple[int, int], ...]


def derive_execution_dataflow(layout, program):
    """Describe planned work, without reading runtime counters or changing the plan."""
    operators = {op["id"]: op for op in program["operators"]}
    required = required_join_materializations(operators.values())
    contract = pilot_interfaces(layout, program)
    external = {ref["consumer"]: ref for ref in contract.get("fix_reads", ())}
    private = {
        loop["body_slot"]: loop
        for loop in program["interfaces"]["closures"]
        if loop["owner"] not in external
    }

    def owner(slot):
        while (
            operators[slot]["operator"] == "MAT"
            and operators[slot]["access"] == "reuse"
        ):
            (slot,) = operators[slot]["inputs"]
        return slot

    preparations = []
    for slot, op in operators.items():
        if slot in private:
            loop = private[slot]
            if loop["mode"] == "precomputed_body":
                preparations.append(
                    Preparation(slot, loop["owner"], "closure_body_index")
                )
        elif op["operator"] != "MAT" and (slot in required or op["materialize"]):
            role = "required_index" if slot in required else "explicit_index"
            preparations.append(Preparation(slot, slot, role))

    reads = []
    roles = {
        "extend": "binding_rows",
        "verify_pair": "verify_rows",
        "closed_loop": "binding_rows",
        "branch": "union_rows",
        "read_complete_cache": "alias",
        "frontier_call": "frontier",
    }
    for edge in program["interfaces"]["edges"]:
        source, target, role = edge["source"], edge["target"], edge["role"]
        mapping = tuple(tuple(pair) for pair in edge["remap"])
        direction = None
        input_slot = source
        if role == "cached_transition":
            continue  # The contract carries the owning slot and the ordered ports.
        if role == "complete_body_relation":
            ref = external.get(target)
            if ref:
                source = owner(ref["producer"])
                mapping = tuple(tuple(pair) for pair in ref["port_mapping"])
                direction = ref["direction"]
            role = "closure_index"
        elif operators[target]["operator"] == "JOIN":
            source = owner(source)
            role = "wcoj_index"
        elif role in roles:
            if role == "branch":
                source = owner(source)
            role = roles[role]
        else:
            continue
        reads.append(
            Read(
                source,
                target,
                role,
                mapping,
                direction,
                input_slot,
                tuple(edge["columns"]),
                tuple(edge["keys"]),
            )
        )
    for ref in contract["cache_reads"]:
        reads.append(
            Read(
                ref["producer"],
                ref["consumer"],
                "cache_index",
                tuple(tuple(pair) for pair in ref["port_mapping"]),
                ref["direction"],
            )
        )
    direct_labels = tuple(
        (slot, node)
        for slot, op in operators.items()
        if op["operator"] == "JOIN"
        for node in op["components"]
        if layout.kinds[node] == "LABEL"
    )
    return ExecutionDataflow(tuple(preparations), tuple(reads), direct_labels)
