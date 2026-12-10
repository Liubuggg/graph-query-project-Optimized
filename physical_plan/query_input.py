"""Validate the serialized logical input before using any of its indices."""
from collections import Counter
from query_representation.encoding import NODE, PORT, STRUCTURE
from .matrix import require
from .semantics import endpoints


def validate_query(q):
    fields = {"query", "distinct", "node_features", "structure_matrix", "port_matrix",
              "port_columns", "output_order", "child_positions", "comparison_order", "codebook"}
    require(isinstance(q, dict) and fields <= q.keys(), "incomplete X_Q")
    require(type(q.get("schema_version")) is int and q["schema_version"] == 1, "unknown X_Q schema")
    require(isinstance(q["query"], str) and q["distinct"] is True, "invalid query metadata")
    book = q["codebook"]
    require(isinstance(book, dict) and book.get("node_type") == NODE and
            book.get("structure_role") == STRUCTURE and book.get("port_role") == PORT,
            "incompatible X_Q codebook")
    labels = book.get("label_ids")
    require(isinstance(labels, dict) and all(isinstance(k,str) and type(v) is int and v >= 0
            for k,v in labels.items()) and len(set(labels.values())) == len(labels), "invalid label IDs")
    nodes, columns = q["node_features"], q["port_columns"]
    require(isinstance(nodes,list) and nodes and isinstance(columns,list), "invalid X_Q dimensions")
    m, n = len(nodes), len(columns)
    column_keys = set()
    for c in columns:
        require(isinstance(c,dict) and c.get("kind") in ("variable","private","integer","string"),
                "invalid port column")
        expected = int if c["kind"] == "integer" else str
        require(type(c.get("value")) is expected, "invalid port column value")
        column_keys.add((c["kind"],c["value"]))
    require(len(column_keys) == n, "duplicate port column")
    for field, width, codes in (("structure_matrix",m,STRUCTURE), ("port_matrix",n,PORT)):
        matrix = q[field]
        require(isinstance(matrix,list) and len(matrix)==m and all(isinstance(row,list) and
                len(row)==width and all(type(v) is int and v in codes.values() for v in row)
                for row in matrix), f"invalid X_Q.{field}")
    projection = q["output_order"]
    require(isinstance(projection,list) and all(type(i) is int and 0 <= i < n and
            columns[i]["kind"]=="variable" for i in projection), "invalid output_order")
    positions = {}
    comparisons = {}
    for field, dest in (("child_positions",positions), ("comparison_order",comparisons)):
        require(isinstance(q[field],list), f"invalid {field}")
        for record in q[field]:
            require(isinstance(record,list) and len(record)==3 and all(type(v) is int for v in record),
                    f"invalid {field} record")
            i,j,k = record
            key = (i,j) if field=="child_positions" else i
            require(key not in dest, f"duplicate {field} record")
            dest[key] = k if field=="child_positions" else (j,k)

    expected_edges = {"/":[1,2], "|":[3,3], "*":[4], "+":[4], "?":[4],
                      "OUT":[6], "reference":[7]}
    kinds = {v:k for k,v in NODE.items()}
    seen_children = set()
    bound_variables = set()
    tested_variables = set()
    for i, row in enumerate(nodes):
        require(isinstance(row,list) and len(row)==2 and all(type(v) is int for v in row)
                and row[0] in kinds, "invalid node_features")
        kind = kinds[row[0]]
        require(row[1] in labels.values() if kind in ("node_label","label") else row[1]==0,
                "invalid node label ID")
        require((i == m-1) == (kind=="OUT"), "invalid OUT root")
        edges = [(j,r) for j,r in enumerate(q["structure_matrix"][i]) if r]
        require(all(j<i for j,_ in edges), "invalid syntax dependency")
        seen_children.update(j for j,_ in edges)
        if kind not in ("AND", "OUT"):
            require(all(kinds[nodes[j][0]] not in ("AND", "OUT", "=", "≠", "node_label")
                        for j, _ in edges), "expected a path child in X_Q")
        roles = sorted(r for _,r in edges)
        if kind=="AND":
            require(len(roles)>=2 and set(roles)=={5}, "invalid AND children")
        else:
            require(roles==expected_edges.get(kind,[]), f"invalid children of {kind}")
        if kind in ("|","AND"):
            require(sorted(positions.pop((i,j),0) for j,_ in edges)==list(range(1,len(edges)+1)),
                    "invalid child positions")
        ports = q["port_matrix"][i]
        occupied = {v for v,r in enumerate(ports) if r}
        variables = {v for v in occupied if columns[v]["kind"] == "variable"}
        if kind in ("=", "≠", "OUT"):
            tested_variables.update(variables)
        else:
            bound_variables.update(variables)
        if kind=="OUT":
            require(occupied==set(projection) and all(ports[v]==4 for v in occupied),
                    "output membership disagrees with output_order")
        elif kind in ("=","≠"):
            pair = comparisons.pop(i, ())
            require(len(pair)==2 and set(pair)==occupied and all(ports[v]==3 for v in occupied),
                    "invalid comparison arguments")
        elif kind=="AND":
            require(not occupied, "AND cannot bind ports")
        elif kind=="node_label":
            require(len(occupied)==1 and 5 in ports, "invalid node-label subject")
        else:
            counts = Counter(ports[v] for v in occupied)
            require(counts in ({1:1,2:1},{6:1}), "invalid path endpoints")
            if kind in ("|", "?"):
                require(all(endpoints(q,child) == endpoints(q,i) for child,_ in edges),
                        "inconsistent branch endpoints in X_Q")
            elif kind == "/":
                left, right = (endpoints(q,child) for child,_ in sorted(edges,key=lambda e:e[1]))
                require(left[1] == right[0] and (left[0],right[1]) == endpoints(q,i)
                        and columns[left[1]]["kind"] == "private", "inconsistent concat endpoints")
            elif kind in ("*", "+", "reference"):
                pair = endpoints(q,edges[0][0])
                require(pair[0] != pair[1] and all(columns[v]["kind"] == "private" for v in pair),
                        "invalid iteration or definition ports")
    require(tested_variables <= bound_variables, "X_Q variable lacks a binding source")
    require(not positions and not comparisons, "orphan X_Q sidecar records")
    require(seen_children==set(range(m-1)), "unreachable X_Q component")
