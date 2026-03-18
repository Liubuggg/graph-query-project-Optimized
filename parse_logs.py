import os
import re
import csv

LOG_DIR = "/Users/liujiaxuan/graph-query-project/logs"
OUTPUT_FILE = "results.csv"

pattern = {
    "dataset": r"Dataset\s*:\s*(.*)",
    "query": r"Query\s*:\s*(Q\d+)",
    "vertices": r"Vertices:\s*(\d+)",
    "edges": r"Edges:\s*(\d+)",
    "match_vertices": r"Match vertices:\s*(\d+)",
    "messages": r"Pregel message updates:\s*(\d+)",
    "time": r"Execution Time\(ms\):\s*(\d+)"
}

def parse_file(filepath):
    result = {
        "file": os.path.basename(filepath)
    }

    with open(filepath, 'r', encoding='utf-8') as f:
        content = f.read()

        for key, pat in pattern.items():
            match = re.search(pat, content)
            result[key] = match.group(1) if match else "NA"

    return result


def main():
    rows = []

    for file in os.listdir(LOG_DIR):
        if file.endswith(".log"):
            path = os.path.join(LOG_DIR, file)
            rows.append(parse_file(path))

    # 写CSV
    with open(OUTPUT_FILE, "w", newline="") as csvfile:
        fieldnames = [
            "file",
            "dataset",
            "query",
            "vertices",
            "edges",
            "match_vertices",
            "messages",
            "time"
        ]

        writer = csv.DictWriter(csvfile, fieldnames=fieldnames)
        writer.writeheader()

        for row in rows:
            writer.writerow(row)

    print(f"✅ Results saved to {OUTPUT_FILE}")


if __name__ == "__main__":
    main()