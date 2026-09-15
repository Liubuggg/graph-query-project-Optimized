import os
import re
import csv

LOG_DIR = "/Users/liujiaxuan/graph-query-project/logs"
OUTPUT_FILE = "results.csv"


patterns = {
    "dataset": r"Dataset\s*:\s*(.*)",
    "query": r"Query\s*:\s*(Q\d+)",
    "mode": r"Mode\s*:\s*(\w+)",
    "engine": r"Engine\s*:\s*(\w+)",

    "vertices": r"Vertices:\s*(\d+)",
    "edges": r"Edges:\s*(\d+)",
    "match_vertices": r"Match vertices:\s*(\d+)",

    "iterations": r"Iterations:\s*(\d+)",
    "messages": r"Messages:\s*(\d+)",
    "time": r"Execution Time\(ms\):\s*(\d+)",

    "max_depth": r"Max depth:\s*([\d\.]+)",
    "avg_depth": r"Avg depth:\s*([\d\.]+)",

    "total_states": r"Total states:\s*([\d\.]+)",
    "avg_states_per_vertex": r"Avg states per vertex:\s*([\d\.]+)",
    "max_states_per_vertex": r"Max states per vertex:\s*([\d\.]+)",

    "selectivity": r"Traversal selectivity:\s*([\d\.]+)",
    "throughput": r"Throughput\(edges/s\):\s*([\d\.]+)",
    "memory": r"Memory Usage\(MB\):\s*([\d\.]+)",

    "path_count": r"Path count:\s*(\d+)",
    "longest_path": r"Longest path:\s*(\d+)",
    "avg_path_length": r"Average path length:\s*([\d\.]+)"
}


def extract_dataset_name(path):
    """
    提取数据集名字
    /xxx/xxx/test.txt -> test
    """
    name = os.path.basename(path)
    return name.replace("_graph.txt", "").replace(".txt", "")


def parse_file(filepath):

    result = {
        "file": os.path.basename(filepath)
    }

    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

        for key, pat in patterns.items():

            match = re.search(pat, content)

            if match:

                value = match.group(1)

                if key == "dataset":
                    value = extract_dataset_name(value)

                result[key] = value

            else:
                result[key] = "NA"

    return result


def main():

    rows = []

    for file in os.listdir(LOG_DIR):

        if file.endswith(".log"):

            path = os.path.join(LOG_DIR, file)

            rows.append(parse_file(path))

    fieldnames = [
        "file",
        "dataset",
        "engine",
        "mode",
        "query",

        "vertices",
        "edges",
        "match_vertices",

        "iterations",
        "messages",
        "time",

        "max_depth",
        "avg_depth",

        "total_states",
        "avg_states_per_vertex",
        "max_states_per_vertex",

        "selectivity",
        "throughput",
        "memory",

        "path_count",
        "longest_path",
        "avg_path_length"
    ]

    with open(OUTPUT_FILE, "w", newline="") as csvfile:

        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)

        writer.writeheader()

        for row in rows:
            writer.writerow(row)

    print(f"✅ Results saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()