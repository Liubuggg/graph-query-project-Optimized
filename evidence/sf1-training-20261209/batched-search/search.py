"""Continuous cell optimization and scoped, discrete projection onto executable plans."""
from collections import Counter
from math import isfinite
import random
from time import monotonic

from .representation import (
    HardPlan,
    PREDICATES,
    _boundary,
    _fingerprints,
    _normalize_coverage,
    _walk_route,
    blank_plan,
    canonical_plan,
    validate_plan,
)


def _binding_order(scores, variables):
    """Maximum-weight injective assignment of the active step rows to variables.

    The Hungarian shortest augmenting path algorithm takes O(p^3) time and
    O(p) extra space. Stable variable order breaks exactly tied assignments.
    """
    variables = sorted(variables)
    p = len(variables)
    row_potential = [0.0] * (p + 1)
    col_potential = [0.0] * (p + 1)
    matched_row = [0] * (p + 1)
    for row in range(1, p + 1):
        matched_row[0] = row
        predecessor = [0] * (p + 1)
        distance = [float("inf")] * (p + 1)
        visited = set()
        col = 0
        while matched_row[col]:
            visited.add(col)
            i = matched_row[col]
            delta, dest = float("inf"), 0
            for j in range(1, p + 1):
                if j in visited:
                    continue
                reduced = (
                    -scores[i - 1][variables[j - 1]]
                    - row_potential[i]
                    - col_potential[j]
                )
                if reduced < distance[j]:
                    distance[j] = reduced
                    predecessor[j] = col
                if distance[j] < delta:
                    delta, dest = distance[j], j
            for j in range(p + 1):
                if j in visited:
                    row_potential[matched_row[j]] += delta
                    col_potential[j] -= delta
                else:
                    distance[j] -= delta
            col = dest
        while col:
            previous = predecessor[col]
            matched_row[col] = matched_row[previous]
            col = previous
    order = [None] * p
    for col in range(1, p + 1):
        order[matched_row[col] - 1] = variables[col - 1]
    return order


def _whole_atom_projection(layout, u, *, derive_join_storage=False):
    """Prefer directions and complete binding orders from U in an index-ready WCOJ.

    This second projection permits hard rescoring even when the general
    projection calls an operator unavailable on the selected cuRPQ backend.
    """
    plan = canonical_plan(layout, derive_join_storage=derive_join_storage)
    operators = validate_plan(layout, plan)["operators"]
    rows = {addr: i for i, addr in enumerate(layout.u_rows)}
    for op in operators:
        j = op["id"]
        if op["operator"] == "WALK":
            r = rows[j, 0]
            ends = layout.endpoints[op["components"][0]]
            favored = max(ends, key=lambda v: u[r][v])
            plan.U[r] = [int(v == favored) for v in range(len(layout.ports))]
        elif op["operator"] == "JOIN":
            vs = op["variable_order"]
            rr = [rows[j, t] for t in range(1, len(vs) + 1)]
            for r, v in zip(rr, _binding_order([u[r] for r in rr], vs)):
                plan.U[r] = [int(col == v) for col in range(len(layout.ports))]
    validate_plan(layout, plan)
    return plan


def project(layout, M, U, *, derive_join_storage=False, explicit_plus=False):
    """Read local choices from weighted cells, then derive live schemas and binding steps.

    A subtree is either consumed as a WALK or expanded at its immediate operator.
    Conjunctive fragments can be fused across their original atom boundaries.
    """
    n = len(layout.kinds)
    rows = {addr: i for i, addr in enumerate(layout.u_rows)}
    plus_roots = [i for i, kind in enumerate(layout.kinds) if kind == "PLUS"]
    if derive_join_storage and not explicit_plus and plus_roots:
        # Older P0 releases implement explicit STAR only. Keep a PLUS available
        # as an entire WALK, including when a caller supplies unmasked scores.
        M = [list(row) for row in M]
        for slot, op in enumerate(layout.slots):
            if op == "FIX":
                for occurrence in plus_roots:
                    M[n + slot][occurrence] = 0
    rounded = HardPlan(
        [[int(x >= 0.5) for x in row] for row in M],
        [[int(x >= 0.5) for x in row] for row in U],
    )
    try:
        validate_plan(layout, rounded)
    except ValueError:
        if derive_join_storage:

            def choose_order(slot, columns):
                scores = [U[rows[slot, step]] for step in range(1, len(columns) + 1)]
                return _binding_order(scores, columns)

            try:
                repaired = validate_plan(
                    layout, rounded, choose_join_order=choose_order
                )
            except ValueError:
                pass
            else:
                for index, (slot, _) in enumerate(layout.u_rows):
                    if layout.slots[slot] == "JOIN":
                        rounded.U[index] = [0] * len(layout.ports)
                for op in repaired["operators"]:
                    for step, port in enumerate(op["variable_order"], 1):
                        rounded.U[rows[op["id"], step]][port] = 1
                validate_plan(layout, rounded)
                return rounded
    else:
        return rounded
    plan = blank_plan(layout)
    available = set(range(len(layout.slots)))
    schemas, proved = {}, {}

    def options(kind):
        return sorted(j for j in available if layout.slots[j] == kind)

    def choose(kind, parts=(), deps=()):
        def score(j):
            vals = [M[n + j][i] for i in parts] + [M[n + j][n + d] for d in deps]
            return sum(vals) / max(len(vals), 1)

        slots = options(kind)
        if not slots:
            raise ValueError("slot budget exhausted: " + kind)
        j = max(slots, key=score)
        return j, score(j)

    def emit(j, parts, deps, covered, exposed, entry=None, store=False):
        available.remove(j)
        for i in parts:
            plan.M[n + j][i] = 1
        for d in deps:
            plan.M[n + j][n + d] = 1
        plan.M[n + j][-1] = int(store)
        if entry is not None:
            plan.U[rows[j, 0]][entry] = 1
        if layout.slots[j] == "JOIN":
            rr = [rows[j, step] for step in range(1, len(exposed) + 1)]
            for r, v in zip(rr, _binding_order([U[r] for r in rr], exposed)):
                plan.U[r][v] = 1
        proved[j] = _normalize_coverage(layout, covered)
        needed = _boundary(layout, proved[j])
        if len(proved[j]) == 1:
            needed.update(layout.endpoints[next(iter(proved[j]))] or ())
        schemas[j] = set(exposed) & needed
        return j

    cache = {}
    classes = _fingerprints(
        layout.kinds, layout.labels, layout.inverse, layout.children
    )

    def walk(parts, deps=()):
        j, _ = choose("WALK", parts, deps)
        bound = set().union(*(schemas[d] for d in deps))
        cov = set(parts).union(*(proved[d] for d in deps))
        need = _boundary(layout, _normalize_coverage(layout, cov))
        ports = set(v for i in parts for v in layout.endpoints[i])
        if len(parts) == 1:
            pending = list(parts)
            while pending:
                i = pending.pop()
                if layout.kinds[i] == "CONCAT":
                    children = layout.children[i]
                    ports.add(layout.endpoints[children[0]][1])
                    pending.extend(children)
        choices = sorted(
            ports & bound if deps else ports, key=lambda v: (-U[rows[j, 0]][v], v)
        )
        for entry in choices:
            try:
                _, pair, retained = _walk_route(layout, parts, entry, need, bound)
            except ValueError:
                continue
            if deps and entry not in pair:
                continue
            if len(parts) == 1 and not deps and options("MAT"):
                i = parts[0]
                src = cache.get(classes[i])
                target, strength = choose("MAT", [i], [] if src is None else [src])
                if src is not None and strength > M[n + j][i]:
                    plan.M[n + src][-1] = 1
                    return emit(
                        target, [i], [src], {i}, layout.endpoints[i], store=True
                    )
            slot = emit(j, parts, deps, cov, bound.union(pair, retained), entry)
            if (
                len(parts) == 1
                and not deps
                and pair[0] != pair[1]
                and all(
                    layout.ports[v]["kind"] in ("variable", "private") for v in pair
                )
            ):
                cache.setdefault(classes[parts[0]], slot)
            return slot
        raise ValueError("WALK lacks a scope-safe route/seed")

    def combine(direct, deps):
        if not direct and len(deps) == 1:
            return deps[0]
        j, _ = choose("JOIN", direct, deps)
        cols = set().union(*(schemas[d] for d in deps))
        for i in direct:
            if layout.kinds[i] == "LABEL":
                cols.update(layout.endpoints[i])
            elif layout.kinds[i] == "NODE_LABEL":
                cols.update(layout.predicates[i])
        for d in deps:
            if (
                not derive_join_storage
                or len(schemas[d]) != 2
                or layout.slots[d] == "JOIN"
            ):
                plan.M[n + d][-1] = 1
        return emit(
            j, direct, deps, set(direct).union(*(proved[d] for d in deps)), cols
        )

    def expand(i):
        kind = layout.kinds[i]
        w, whole = choose("WALK", [i])
        split_op = {
            "CONCAT": "JOIN",
            "ALT": "UNION",
            "OPT": "UNION",
            "STAR": "FIX",
            "PLUS": "FIX",
        }.get(kind)
        if derive_join_storage and not explicit_plus and kind == "PLUS":
            split_op = None
        if (
            split_op is None
            or not options(split_op)
            or choose(split_op, [i])[1] <= whole
        ):
            if derive_join_storage and layout.children[i]:
                for child in sorted(
                    layout.children[i], key=lambda node: -M[n + w][node]
                ):
                    source = cache.get(classes[child])
                    if source is None or not plan.M[n + source][-1]:
                        continue
                    dependency = source
                    if proved[source] != {child}:
                        if not options("MAT"):
                            continue
                        dependency, affinity = choose("MAT", [child], [source])
                        if affinity <= 0.5:
                            continue
                    if M[n + w][n + dependency] <= 0.5:
                        continue
                    if dependency != source:
                        emit(
                            dependency,
                            [child],
                            [source],
                            {child},
                            layout.endpoints[child],
                            store=True,
                        )
                    pair = layout.endpoints[i]
                    entry = max(pair, key=lambda v: U[rows[w, 0]][v])
                    return emit(w, [i], [dependency], {i}, pair, entry)
            if layout.children[i] and len(options("WALK")) >= 2:
                # An independently stored subexpression may replace a transition
                # within the surrounding automaton. The stored relation has two
                # complete endpoint columns, including under a closure.
                candidates = [
                    (M[n + w][n + d] * M[n + d][child] * M[n + d][-1], d, child)
                    for child in layout.children[i]
                    for d in options("WALK")
                    if d != w
                ]
                weight, d, child = max(candidates)
                if weight > 0.26:
                    ends = layout.endpoints[child]
                    entry = max(ends, key=lambda v: U[rows[d, 0]][v])
                    emit(d, [child], [], {child}, ends, entry, store=True)
                    if derive_join_storage:
                        cache[classes[child]] = d
                    pair = layout.endpoints[i]
                    chosen = max(pair, key=lambda v: U[rows[w, 0]][v])
                    return emit(w, [i], [d], {i}, pair, chosen)
            return walk([i])
        kids = layout.children[i]
        if kind == "CONCAT":
            return conjunction(kids)
        deps = [expand(c) for c in kids]
        j, _ = choose(split_op, [i], deps)
        if split_op == "FIX":
            plan.M[n + deps[0]][-1] = int(M[n + deps[0]][-1] >= 0.5)
        return emit(j, [i], deps, {i}, layout.endpoints[i])

    def conjunction(members):
        parts, direct, deps = [], [], []

        def expose(i):
            if layout.kinds[i] in PREDICATES:
                direct.append(i)
            elif (
                layout.kinds[i] == "CONCAT"
                and options("JOIN")
                and choose("JOIN", [i])[1] > choose("WALK", [i])[1]
            ):
                for c in layout.children[i]:
                    expose(c)
            else:
                parts.append(i)

        for i in members:
            expose(i)
        # Choose the next producer from dependency preferences. Using the
        # parser's first conjunct here would permanently exclude reverse
        # driving across top-level atoms, irrespective of the learned logits.
        while parts:
            walk_slots = options("WALK")
            if not walk_slots:
                if all(layout.kinds[i] == "LABEL" for i in parts):
                    direct.extend(parts)
                    break
                raise ValueError("slot budget exhausted: WALK")
            preferred = {i: choose("WALK", [i])[0] for i in parts}

            def priority(i):
                dst = preferred[i]
                endpoints = set(layout.endpoints[i])
                supply = max(
                    (M[n + dst][n + d] for d in deps if endpoints & schemas[d]),
                    default=0.0,
                )
                downstream = max(
                    (
                        M[n + preferred[f]][n + dst]
                        for f in parts
                        if f != i
                        and preferred[f] != dst
                        and endpoints.intersection(layout.endpoints[f])
                    ),
                    default=0.0,
                )
                return (supply if supply > 0.5 else 0.0, downstream, M[n + dst][i], -i)

            first = max(parts, key=priority)
            parts.remove(first)
            group = [first]
            w, affinity = choose("WALK", group)
            # Local search for a legal change of automaton boundary.
            for other in parts[:]:
                if M[n + w][other] < 0.5:
                    continue
                trial = group + [other]
                boundary = _boundary(layout, _normalize_coverage(layout, trial))
                entries = {v for item in trial for v in layout.endpoints[item]}
                for v in sorted(entries):
                    try:
                        _walk_route(layout, trial, v, boundary, set())
                    except ValueError:
                        continue
                    group = trial
                    parts.remove(other)
                    break
            if (
                len(group) == 1
                and layout.kinds[first] == "LABEL"
                and options("JOIN")
                and (direct or deps or parts)
                and choose("JOIN", [first])[1] >= affinity
            ):
                direct.append(first)
                continue
            # Bind whole pairs or a single endpoint from one actual producer.
            driver = next(
                (
                    d
                    for d in sorted(deps, key=lambda d: -M[n + w][n + d])
                    if M[n + w][n + d] > 0.5
                    and any(v in schemas[d] for i in group for v in layout.endpoints[i])
                ),
                None,
            )
            if driver is not None:
                try:
                    slot = walk(group, [driver])
                except ValueError:
                    pass
                else:
                    plan.M[n + driver][-1] = int(M[n + driver][-1] >= 0.5)
                    deps.remove(driver)
                    deps.append(slot)
                    continue
            deps.append(
                expand(first)
                if len(group) == 1
                and (derive_join_storage or layout.kinds[first] != "CONCAT")
                else walk(group)
            )
        while len(deps) > 2 and len(options("JOIN")) >= 2:
            j, _ = choose("JOIN", [], deps)
            ranked = sorted(deps, key=lambda d: -M[n + j][n + d])
            if M[n + j][n + ranked[1]] <= 0.5 or M[n + j][n + ranked[-1]] >= 0.5:
                break
            subgroup = [d for d in ranked if M[n + j][n + d] > 0.5]
            local = combine([], subgroup)
            deps = [d for d in deps if d not in subgroup] + [local]
        return combine(direct, deps)

    if len(layout.roots) == 1 and layout.endpoints[layout.roots[0]]:
        expand(layout.roots[0])
    else:
        conjunction(layout.roots)
    validate_plan(layout, plan)
    return plan


def propose(layout, seed, *, derive_join_storage=False, explicit_plus=False):
    """One reproducible offline proposal, independent of any measured time."""
    rng = random.Random(seed)
    base = blank_plan(layout)
    M = [[rng.random() for _ in row] for row in base.M]
    U = [[rng.random() for _ in row] for row in base.U]
    return project(
        layout,
        M,
        U,
        derive_join_storage=derive_join_storage,
        explicit_plus=explicit_plus,
    )


def optimize(
    model,
    layout,
    environment=None,
    *,
    time_limit_s=900.0,
    steps=200,
    restarts=4,
    decode_every=10,
    seed=0,
    accept=None,
    planning_budget_s=None,
    learning_rate=0.03,
    completion_weight=0.0,
    derive_join_storage=False,
    explicit_plus=False,
    start_seeds=None,
    batch_starts=False,
    trace_hard=False,
):
    """Optimize independent starts, optionally batching their differentiable work."""
    import torch
    from torch.nn import functional as F
    from .backend import fingerprint
    from .search_constraints import SoftSpace

    if (
        any(type(t) is not int for t in (steps, restarts, decode_every))
        or min(steps, restarts, decode_every) < 1
        or not isfinite(learning_rate)
        or learning_rate <= 0
        or planning_budget_s is not None
        and (not isfinite(planning_budget_s) or planning_budget_s <= 0)
    ):
        raise ValueError("invalid search budget")
    if completion_weight < 0 or not isfinite(completion_weight):
        raise ValueError("completion_weight must be finite and nonnegative")
    if completion_weight and "finish_logit" not in model.supervised_heads:
        raise ValueError("completion penalty requires supervised finish head")
    seeds = tuple(range(seed, seed + restarts)) if start_seeds is None else tuple(start_seeds)
    if not seeds or any(type(value) is not int for value in seeds):
        raise ValueError("expected integer search starts")
    if batch_starts and planning_budget_s is not None:
        raise ValueError("use a fixed step budget for batched search")
    start = monotonic()
    device = next(model.parameters()).device
    static = model.prepare(layout)
    seen, seen_physical, rejects, trace = set(), set(), Counter(), []
    best = None
    best_signature = None
    hard_events = []
    current_start = current_step = None

    def score(pred):
        return pred["log_time"] + completion_weight * F.softplus(-pred["finish_logit"])

    def consider(plan, origin):
        nonlocal best, best_signature
        admission = None
        key = fingerprint(plan.to_dict())
        if key in seen:
            return
        seen.add(key)
        try:
            program = validate_plan(layout, plan)
            if accept is not None:
                admission = accept(layout, plan)
                if admission is False:
                    raise ValueError("backend rejected")
                if isinstance(admission, str):
                    if admission in seen_physical:
                        return
                    seen_physical.add(admission)
        except ValueError as exc:
            rejects[str(exc)] += 1
            if trace_hard:
                hard_events.append(dict(start=current_start, step=current_step, origin=origin,
                                        status="rejected", reason=str(exc)))
            return
        with torch.no_grad():
            pred = model(static, plan.M, plan.U, environment, time_limit_s)
            value = score(pred).item()
        if not isfinite(value):
            raise ValueError("nonfinite hard-plan score")
        signature = admission if isinstance(admission, str) else key
        if trace_hard:
            operators = program["operators"]
            hard_events.append(dict(
                start=current_start, step=current_step, origin=origin, status="accepted",
                signature=signature, score=value,
                cache_reads=sum(len(op.get("cached_roots", ())) for op in operators),
                fragment_assignments=[(op["operator"], op["components"]) for op in operators],
            ))
        if best is None or value < best[0]:
            best_signature = signature
            best = (
                value,
                plan,
                {
                    k: t.item()
                    for k, t in pred.items()
                    if k
                    in getattr(model, "supervised_heads", {"log_time", "finish_logit"})
                },
                origin,
            )

    mode = model.training
    grads = [p.requires_grad for p in model.parameters()]
    model.eval().requires_grad_(False)
    iterations = 0
    try:
        try:
            consider(
                canonical_plan(layout, derive_join_storage=derive_join_storage),
                "fallback",
            )
        except ValueError as exc:
            rejects[str(exc)] += 1
        groups = (seeds,) if batch_starts else ((value,) for value in seeds)
        for group in groups:
            spaces = [SoftSpace(layout, value, pilot=derive_join_storage,
                                explicit_plus=explicit_plus).to(device) for value in group]
            parameters = [list(space.parameters()) for space in spaces]
            optimizers = [torch.optim.Adam(params, lr=learning_rate) for params in parameters]

            def objective(M, U, fraction):
                residuals = spaces[0].residuals(M, U)
                estimate = score(model(static, M, U, environment, time_limit_s, relaxed=True))
                loss = (
                    estimate + (0.1 + 9.9 * fraction**2)
                    * sum(residuals[k] for k in ("structure", "semantics", "interface"))
                    + 0.1 * fraction**2 * residuals["binary"]
                )
                return loss, residuals

            for step in range(steps):
                if planning_budget_s is not None and monotonic() - start >= planning_budget_s:
                    break
                fraction = step / max(steps - 1, 1)
                temperature = 1.0 - 0.9 * fraction
                matrices = [space.relaxation(temperature) for space in spaces]
                if batch_starts:
                    M, U = (torch.stack(block) for block in zip(*matrices))
                    losses, residuals = torch.vmap(lambda m, u: objective(m, u, fraction))(M, U)
                else:
                    loss, values = objective(*matrices[0], fraction)
                    losses = loss[None]
                    residuals = {key: value[None] for key, value in values.items()}
                if not torch.isfinite(losses).all():
                    raise ValueError("nonfinite soft-plan objective")
                for optimizer in optimizers:
                    optimizer.zero_grad()
                losses.sum().backward()
                for params, optimizer in zip(parameters, optimizers):
                    torch.nn.utils.clip_grad_norm_(params, 5, error_if_nonfinite=True)
                    optimizer.step()
                iterations += len(group)
                if step % decode_every != 0 and step != steps - 1:
                    continue
                with torch.no_grad():
                    updated = [space.relaxation(temperature) for space in spaces]
                    if batch_starts:
                        matrices_host = zip(*(torch.stack(block).tolist() for block in zip(*updated)))
                    else:
                        matrices_host = ((updated[0][0].tolist(), updated[0][1].tolist()),)
                    step_losses = losses.tolist()
                    step_residuals = {key: value.tolist() for key, value in residuals.items()}
                for i, (M, U) in enumerate(matrices_host):
                    current_start, current_step = group[i], step
                    for origin, decode in (
                        ("matrix", lambda: project(layout, M, U, derive_join_storage=derive_join_storage,
                                                   explicit_plus=explicit_plus)),
                        ("matrix-atom", lambda: _whole_atom_projection(layout, U,
                                                                       derive_join_storage=derive_join_storage)),
                    ):
                        if origin == "matrix-atom" and accept is None:
                            continue
                        try:
                            consider(decode(), origin)
                        except ValueError as exc:
                            rejects[str(exc)] += 1
                            if trace_hard:
                                hard_events.append(dict(start=current_start, step=step, origin=origin,
                                                        status="projection_rejected", reason=str(exc)))
                    trace.append(dict(
                        restart=seeds.index(group[i]), step=step, objective=step_losses[i],
                        residuals={key: value[i] for key, value in step_residuals.items()},
                        **(dict(start=group[i], best_signature=best_signature,
                                best_score=best[0] if best else None,
                                elapsed_s=monotonic() - start) if trace_hard else {}),
                    ))
            if planning_budget_s is not None and monotonic() - start >= planning_budget_s:
                break
    finally:
        model.train(mode)
        for par, flag in zip(model.parameters(), grads):
            par.requires_grad_(flag)
    if best is None:
        raise ValueError(f"no admissible hard plan in search budget: {dict(rejects)}")
    return dict(
        plan=best[1].to_dict(),
        prediction=best[2],
        score=best[0],
        origin=best[3],
        planning_s=monotonic() - start,
        iterations=iterations,
        examined=len(seen),
        rejected=dict(rejects),
        trace=trace,
        **(dict(hard_events=hard_events, best_signature=best_signature) if trace_hard else {}),
    )
