#!/bin/bash

# ===============================
# Spark 路径（你的真实路径）
# ===============================

SPARK=~/spark-3.5.1-bin-hadoop3/bin/spark-submit

# ===============================
# JAR 文件
# ===============================

JAR=target/scala-2.12/graphpathquery-assembly-0.1.jar

# ===============================
# 数据集
# ===============================

datasets=(
~/graph-data/datasets/lubm_graph.txt
~/graph-data/datasets/livejournal.txt
~/graph-data/com-orkut.ungraph.txt
)

# ===============================
# 查询
# ===============================

queries=(Q1 Q2 Q3 Q4 Q5 Q6 Q7 Q8) 

# 创建日志目录
mkdir -p logs

# ===============================
# 实验循环
# ===============================

for dataset in "${datasets[@]}"
do

  name=$(basename "$dataset")

  echo "======================================"
  echo "Dataset: $name"
  echo "======================================"

  # 判断是否有标签
  if [[ "$name" == "lubm_graph.txt" ]]; then
      mode="labeled"
  else
      mode="unlabeled"
  fi

  echo "Mode: $mode"

  for query in "${queries[@]}"
  do

    echo "Running $query ..."

    $SPARK \
      --class main.Main \
      --master local[4] \
      --driver-memory 4G \
      --executor-memory 4G \
      --conf spark.executor.memoryOverhead=1G \
      --conf spark.ui.showConsoleProgress=false \
      $JAR \
      $dataset \
      $mode \
      naive \
      $query \
      > logs/${name}_${query}.log

  done

done

echo "======================================"
echo "All experiments finished"
echo "Logs saved in ./logs/"
echo "======================================"