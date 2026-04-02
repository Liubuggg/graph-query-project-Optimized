# linear_rpq_engine.py

from multiprocessing import Pool, cpu_count
from collections import defaultdict
from metrics import Metrics


MAX_DEPTH = 20


def build_transition_map(transitions):

    trans_map = {}

    for (s, label, t) in transitions:
        if label not in trans_map:
            trans_map[label] = []
        trans_map[label].append((s, t))

    return trans_map


def process_partition(args):

    partition_vertices, label_adj, trans_map, start, finals, q_states = args

    visited = {}  # (v,q) -> max_depth
    frontier = []

    local_path_count = 0
    local_longest = 0
    local_depth_hist = {}

    # initialize all-source
    for v in partition_vertices:
        visited[(v, start)] = 0
        frontier.append((v, start, 0))

    while frontier:

        v, q, depth = frontier.pop()

        if depth >= MAX_DEPTH:
            continue

        for label in trans_map:

            if label not in label_adj:
                continue

            if v not in label_adj[label]:
                continue

            for (qs, qt) in trans_map[label]:

                if qs != q:
                    continue

                for dst in label_adj[label][v]:

                    new_depth = depth + 1

                    key = (dst, qt)
                    prev = visited.get(key, -1)

                    if new_depth > prev:

                        visited[key] = new_depth
                        frontier.append((dst, qt, new_depth))

                        if qt in finals:
                            local_path_count += 1
                            local_longest = max(local_longest, new_depth)

                            if new_depth not in local_depth_hist:
                                local_depth_hist[new_depth] = 0
                            local_depth_hist[new_depth] += 1

    return local_path_count, local_longest, local_depth_hist


def run_rpq(label_edges,
            label_adj,
            n,
            transitions,
            start,
            finals,
            q_states):

    metrics = Metrics()

    trans_map = build_transition_map(transitions)

    num_workers = min(cpu_count(), 4)
    chunk = n // num_workers

    partitions = []
    for i in range(num_workers):
        s = i * chunk
        e = (i + 1) * chunk if i != num_workers - 1 else n
        partitions.append(list(range(s, e)))

    args = [
        (p, label_adj, trans_map, start, finals, q_states)
        for p in partitions
    ]

    with Pool(num_workers) as pool:
        results = pool.map(process_partition, args)

    total_paths = 0
    longest = 0
    depth_hist = {}

    for pc, lg, hist in results:
        total_paths += pc
        longest = max(longest, lg)

        for d in hist:
            if d not in depth_hist:
                depth_hist[d] = 0
            depth_hist[d] += hist[d]

    metrics.path_count = total_paths
    metrics.longest = longest

    if total_paths > 0:
        weighted = sum(d * c for d, c in depth_hist.items())
        metrics.avg = weighted / total_paths

    metrics.depth_hist = depth_hist
    metrics.finish()

    return None, metrics