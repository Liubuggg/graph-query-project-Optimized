#!/bin/bash

SPARK=~/spark-3.5.1-bin-hadoop3/bin/spark-submit

JAR=target/scala-2.12/GraphPathQuery-assembly-0.1.jar

datasets=(
~/graph-data/datasets/lubm_graph.txt
)
queries=(Q1 Q2 Q3 Q4 Q5 Q6 Q7 Q8) 

# 创建日志目录
mkdir -p logs

for dataset in "${datasets[@]}"
do

  name=$(basename "$dataset")

  echo "======================================"
  echo "Dataset: $name"
  echo "======================================"

  # 查询引擎只接受已经预处理好的三列 labeled 数据。
  mode="labeled"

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
