"""Decode the three blocks of M in the paper's fixed operator order."""

OPERATORS = ("WALK", "FIX", "JOIN", "UNION", "MAT")


def require(ok, message):
    if not ok:
        raise ValueError(message)


def bits(values, size, where):
    require(isinstance(values, list) and len(values) == size, f"{where}: expected {size} bits")
    require(all(type(x) in (bool, int, float) and x in (0, 1) for x in values),
            f"{where}: expected discrete 0/1 decisions")
    return [i for i, value in enumerate(values) if value]


def skeleton(matrix, m):
    require(isinstance(matrix, list) and len(matrix) > m, "M: missing execution slots")
    k = len(matrix) - m
    for i, row in enumerate(matrix):
        bits(row, k + len(OPERATORS), f"M[{i}]")
    slots = {}
    links = set()
    for j, row in enumerate(matrix[m:]):
        types = bits(row[k:], len(OPERATORS), f"T[{j}]")
        owners = [i for i in range(m) if matrix[i][j]]
        require(len(types) <= 1, f"slot {j}: multiple operators")
        if types:
            slots[j] = dict(id=j, operator=OPERATORS[types[0]], components=owners)
        else:
            require(not owners, f"inactive slot {j} owns components")
        links.update((j, t) for t, bit in enumerate(row[:k]) if bit)
    for i, row in enumerate(matrix[:m]):
        require(any(row[:k]) and not any(row[k:]), f"B[{i}]: uncovered row or reserved bit set")
    require(all(a in slots and b in slots for a, b in links), "A connects an inactive slot")
    return slots, links
