#!/bin/bash
#SBATCH --job-name=rpq-gpu-basic
#SBATCH --nodes=1
#SBATCH --cpus-per-task=8
#SBATCH --gres=gpu:1
#SBATCH --mem=64G
#SBATCH --time=00:30:00
#SBATCH --output=logs/gpu/%x-%j.log

# 标准 all-pairs RPQ 的单 GPU 基础版（不包含 Parquet 等性能优化）。
# RAPIDS_PLUGIN_JAR 必须指向与集群 Spark/Scala/CUDA 版本匹配的插件 JAR。
set -euo pipefail

PROJECT_DIR=${PROJECT_DIR:-"$HOME/graph-query-project"}
SPARK_SUBMIT=${SPARK_SUBMIT:-"${SPARK_HOME:-$HOME/spark-3.5.1-bin-hadoop3}/bin/spark-submit"}
JAR=${JAR:-"$PROJECT_DIR/target/scala-2.12/GraphPathQuery-assembly-0.1.jar"}
DATASET=${DATASET:-"$HOME/graph-data/datasets/test.txt"}
MODE=${MODE:-labeled}
ENGINE=${ENGINE:-optimized}
QUERY=${QUERY:-c+}
MAX_ITERATIONS=${MAX_ITERATIONS:-7}

if [[ -z "${RAPIDS_PLUGIN_JAR:-}" || ! -f "$RAPIDS_PLUGIN_JAR" ]]; then
  echo "RAPIDS_PLUGIN_JAR 未设置或文件不存在。请先根据实际 Spark/CUDA 版本准备插件。"
  exit 2
fi

mkdir -p "$PROJECT_DIR/logs/gpu"
cd "$PROJECT_DIR"

GPU_MONITOR_LOG="$PROJECT_DIR/logs/gpu/gpu-monitor-${SLURM_JOB_ID:-manual}.csv"
nvidia-smi \
  --query-gpu=timestamp,index,name,utilization.gpu,memory.used,memory.total \
  --format=csv \
  --loop=2 > "$GPU_MONITOR_LOG" &
MONITOR_PID=$!
trap 'kill "$MONITOR_PID" 2>/dev/null || true' EXIT

"$SPARK_SUBMIT" \
  --class main.GpuMain \
  --master "local[${SLURM_CPUS_PER_TASK:-8}]" \
  --driver-memory 48G \
  --jars "$RAPIDS_PLUGIN_JAR" \
  --conf spark.plugins=com.nvidia.spark.SQLPlugin \
  --conf spark.rapids.sql.enabled=true \
  --conf spark.rapids.sql.explain=ALL \
  --conf spark.rapids.sql.concurrentGpuTasks=2 \
  --conf spark.sql.shuffle.partitions="${SLURM_CPUS_PER_TASK:-8}" \
  --conf spark.ui.showConsoleProgress=false \
  "$JAR" \
  "$DATASET" "$MODE" "$ENGINE" "$QUERY" "$MAX_ITERATIONS" gpu

echo "GPU 监控日志：$GPU_MONITOR_LOG"
