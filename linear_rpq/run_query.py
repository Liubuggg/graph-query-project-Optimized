import sys

from graph_loader import load_graph
from regex_to_nfa import regex_to_automaton
from linear_rpq_engine import run_rpq
from queries import queries


def main():

    dataset = sys.argv[1]
    query_name = sys.argv[2]

    regex = queries[query_name]

    print("dataset:", dataset)
    print("query:", regex)

    graph_file = f"datasets/{dataset}.txt"

    label_edges, label_adj, n = load_graph(graph_file)

    transitions, start, finals, q_states = regex_to_automaton(regex)

    _, metrics = run_rpq(
        label_edges,
        label_adj,
        n,
        transitions,
        start,
        finals,
        q_states
    )

    print("paths:", metrics.path_count)
    print("longest:", metrics.longest)
    print("avg:", metrics.avg)
    print("time(ms):", metrics.total_time)
    print("depth_hist:", metrics.depth_hist)


if __name__ == "__main__":
    main()