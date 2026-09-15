#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 || $# -gt 4 ]]; then
  echo "Usage: $0 <dataset> <engine> <query> [mode]"
  exit 1
fi

dataset=$1
engine=$2
query=$3
mode=${4:-labeled}

case "$engine" in
  naive|labelindex|delta|frontier|hybrid|optimized) ;;
  *)
    echo "Unknown engine: $engine"
    echo "Available: naive labelindex delta frontier hybrid optimized"
    exit 2
    ;;
esac

project_dir=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
spark_submit=${SPARK_SUBMIT:-"${SPARK_HOME:-$HOME/spark-3.5.1-bin-hadoop3}/bin/spark-submit"}
assembly_jar=${ASSEMBLY_JAR:-"$project_dir/target/scala-2.12/GraphPathQuery-assembly-0.1.jar"}
spark_master=${SPARK_MASTER:-local[4]}

if [[ ! -x "$spark_submit" ]]; then
  echo "spark-submit not found: $spark_submit"
  exit 3
fi

if [[ ! -f "$assembly_jar" ]]; then
  echo "Assembly JAR not found: $assembly_jar"
  echo "Run 'sbt assembly' first."
  exit 4
fi

cd "$project_dir"
"$spark_submit" \
  --class main.Main \
  --master "$spark_master" \
  --conf spark.ui.showConsoleProgress=false \
  "$assembly_jar" \
  "$dataset" "$mode" "$engine" "$query"
