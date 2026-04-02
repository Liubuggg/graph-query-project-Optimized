def build_kron_structure(label_edges, transitions):

    # label -> [(q_from, q_to)]
    trans_map = {}

    for (s, label, t) in transitions:
        if label not in trans_map:
            trans_map[label] = []
        trans_map[label].append((s, t))

    return trans_map