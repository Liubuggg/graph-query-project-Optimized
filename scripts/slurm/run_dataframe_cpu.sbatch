#!/bin/bash
#SBATCH --job-name=rpq-cpu-check
#SBATCH --partition=cpu
#SBATCH --nodes=1
#SBATCH --cpus-per-task=8
#SBATCH --mem=32G
#SBATCH --time=00:30:00
#SBATCH --output=logs/cluster_cpu/%x-%j.log

# 同一套标准 all-pairs DataFrame RPQ 代码的 CPU 对照实验。
# 它与 GPU 版共用 GpuRPQEngine，用于核对不同硬件的结果一致性。
set -euo pipefail

PROJECT_DIR=${PROJECT_DIR:-"$HOME/graph-query-project"}
SPARK_SUBMIT=${SPARK_SUBMIT:-"${SPARK_HOME:-$HOME/spark-3.5.1-bin-hadoop3}/bin/spark-submit"}
JAR=${JAR:-"$PROJECT_DIR/target/scala-2.12/GraphPathQuery-assembly-0.1.jar"}
DATASET=${DATASET:-"$HOME/graph-data/datasets/test.txt"}
MODE=${MODE:-labeled}
ENGINE=${ENGINE:-optimized}
QUERY=${QUERY:-c+}
MAX_ITERATIONS=${MAX_ITERATIONS:-7}

mkdir -p "$PROJECT_DIR/logs/cluster_cpu"
cd "$PROJECT_DIR"

"$SPARK_SUBMIT" \
  --class main.GpuMain \
  --master "local[${SLURM_CPUS_PER_TASK:-8}]" \
  --driver-memory 24G \
  --conf spark.sql.shuffle.partitions="${SLURM_CPUS_PER_TASK:-8}" \
  --conf spark.ui.showConsoleProgress=false \
  "$JAR" \
  "$DATASET" "$MODE" "$ENGINE" "$QUERY" "$MAX_ITERATIONS" cpu
