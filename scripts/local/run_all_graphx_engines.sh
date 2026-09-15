#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 2 || $# -gt 3 ]]; then
  echo "Usage: $0 <dataset> <query> [mode]"
  exit 1
fi

dataset=$1
query=$2
mode=${3:-labeled}
script_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
project_dir=$(cd "$script_dir/../.." && pwd)

mkdir -p "$project_dir/logs/local"

for engine in naive labelindex delta frontier hybrid optimized; do
  echo "===== $engine ====="
  "$script_dir/run_graphx.sh" "$dataset" "$engine" "$query" "$mode" \
    | tee "$project_dir/logs/local/${engine}.log"
done
