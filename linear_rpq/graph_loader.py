# graph_loader.py

from collections import defaultdict


def load_graph(path):

    label_edges = defaultdict(list)
    label_adj = {}
    vertices = set()

    with open(path) as f:
        for line in f:
            s, d, l = line.strip().split()
            s = int(s)
            d = int(d)

            if l not in label_edges:
                label_edges[l] = []
            label_edges[l].append((s, d))

            if l not in label_adj:
                label_adj[l] = {}

            if s not in label_adj[l]:
                label_adj[l][s] = []

            label_adj[l][s].append(d)

            vertices.add(s)
            vertices.add(d)

    n = max(vertices) + 1

    return dict(label_edges), label_adj, n