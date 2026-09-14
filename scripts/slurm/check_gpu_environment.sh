#!/bin/bash

# 只检查环境，不运行毕业设计代码。请通过 srun/sbatch 在计算节点执行，
# 不要直接在管理节点运行。
set -euo pipefail

echo "===== Host ====="
hostname

echo "===== Slurm allocation ====="
echo "SLURM_JOB_ID=${SLURM_JOB_ID:-not-set}"
echo "CUDA_VISIBLE_DEVICES=${CUDA_VISIBLE_DEVICES:-not-set}"

echo "===== NVIDIA GPU ====="
nvidia-smi

echo "===== CUDA compiler ====="
if command -v nvcc >/dev/null 2>&1; then
  nvcc --version
else
  echo "nvcc not found; this is acceptable only if the runtime/container provides CUDA libraries."
fi

echo "===== Java ====="
java -version

echo "===== Spark ====="
if [[ -n "${SPARK_HOME:-}" && -x "${SPARK_HOME}/bin/spark-submit" ]]; then
  "${SPARK_HOME}/bin/spark-submit" --version
elif command -v spark-submit >/dev/null 2>&1; then
  spark-submit --version
else
  echo "spark-submit not found; set SPARK_HOME before running the project."
fi

echo "===== RAPIDS plugin ====="
if [[ -n "${RAPIDS_PLUGIN_JAR:-}" && -f "${RAPIDS_PLUGIN_JAR}" ]]; then
  echo "RAPIDS_PLUGIN_JAR=${RAPIDS_PLUGIN_JAR}"
else
  echo "RAPIDS_PLUGIN_JAR is not set or the file does not exist."
fi
