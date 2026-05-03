#!/bin/bash

SPARK=~/spark-3.5.1-bin-hadoop3/bin/spark-submit
JAR=target/scala-2.12/graphpathquery-assembly-0.1.jar

datasets=(
# ~/graph-data/datasets/livejournal_graph.txt
# ~/graph-data/datasets/lubm_graph.txt
# ~/graph-data/datasets/patents_graph.txt
~/graph-data/datasets/test.txt
)

queries=(
  Q1
  # Q2
  # Q3
  # Q4
  # Q5
  # Q6
  # Q7
  # Q8
)

mkdir -p logs

for dataset in "${datasets[@]}"
do
  name=$(basename "$dataset")

  mode="labeled"

  for query in "${queries[@]}"
  do

    echo "================================"
    echo "Dataset: $name | Query: $query"
    echo "================================"

    $SPARK \
      --class main.GraphFramesMain \
      --master local[4] \
      --driver-memory 3G \
      --executor-memory 3G \
      --conf spark.executor.memoryOverhead=512M \
      --conf spark.executor.heartbeatInterval=60s \
      --conf spark.network.timeout=600s \
      --conf spark.storage.blockManagerHeartbeatTimeoutMs=600000 \
      --conf spark.ui.showConsoleProgress=false \
      $JAR \
      $dataset $mode $query 10 \
      > logs/${name}_${query}_graphframes.log

  done
done

echo "Done."