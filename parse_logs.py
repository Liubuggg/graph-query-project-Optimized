import os
import re
import csv

LOG_DIR = "/Users/liujiaxuan/graph-query-project/logs"
OUTPUT_FILE = "results.csv"

patterns = {
    "dataset": r"Dataset\s*:\s*(.*)",
    "query": r"Query\s*:\s*(Q\d+)",
    "engine": r"Engine\s*:\s*(\w+)",
    "vertices": r"Vertices:\s*(\d+)",
    "edges": r"Edges:\s*(\d+)",
    "match_vertices": r"Match vertices:\s*(\d+)",
    "active_vertices": r"Active vertices:\s*(\d+)",
    "messages": r"Pregel message updates:\s*(\d+)",
    "time": r"Execution Time\(ms\):\s*(\d+)",
    "iterations": r"Total Iterations:\s*(\d+)"
}


def extract_dataset_name(path):
    """只保留数据集名字"""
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

    with open(OUTPUT_FILE, "w", newline="") as csvfile:

        fieldnames = [
            "file",
            "dataset",
            "engine",
            "query",
            "vertices",
            "edges",
            "match_vertices",
            "active_vertices",
            "messages",
            "iterations",
            "time"
        ]

        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)

        writer.writeheader()

        for row in rows:
            writer.writerow(row)

    print(f"✅ Results saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()