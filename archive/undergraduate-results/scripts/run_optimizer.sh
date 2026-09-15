#!/bin/bash

SPARK=~/spark-3.5.1-bin-hadoop3/bin/spark-submit
JAR=target/scala-2.12/GraphPathQuery-assembly-0.1.jar

datasets=(
~/graph-data/datasets/livejournal_graph.txt
# ~/graph-data/datasets/lubm_graph.txt
# ~/graph-data/datasets/patents_graph.txt
# ~/graph-data/datasets/test.txt
)

queries=(
  Q1 
  Q2 
  Q3 
  Q4 
  Q5 
  Q6 
  Q7 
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
    


    # echo "================================"
    # echo "frontier begin"
    # echo "================================"
    # $SPARK \
    #   --class main.Main \
    #   --master local[4] \
    #   --driver-memory 3G \
    #   --executor-memory 3G \
    #   --conf spark.executor.memoryOverhead=512M \
    #   --conf spark.executor.heartbeatInterval=60s\
    #   --conf spark.network.timeout=600s\
    #   --conf spark.storage.blockManagerHeartbeatTimeoutMs=600000\
    #   --conf spark.ui.showConsoleProgress=false \
    #   $JAR \
    #   $dataset $mode frontier $query true true true \
    #   > logs/${name}_${query}_frontier.log


    # echo "================================"
    # echo "optimized begin"
    # echo "================================"
    # $SPARK \
    #   --class main.Main \
    #   --master local[4] \
    #   --driver-memory 3G \
    #   --executor-memory 3G \
    #   --conf spark.executor.memoryOverhead=512M \
    #   --conf spark.executor.heartbeatInterval=60s\
    #   --conf spark.network.timeout=600s\
    #   --conf spark.storage.blockManagerHeartbeatTimeoutMs=600000\
    #   --conf spark.ui.showConsoleProgress=false \
    #   $JAR \
    #   $dataset $mode optimized $query true true true \
    #   > logs/${name}_${query}_opt.log


    # echo "================================"
    # echo "delta begin"
    # echo "================================"

    # $SPARK \
    #   --class main.Main \
    #   --master local[4] \
    #   --driver-memory 3G \
    #   --executor-memory 3G \
    #   --conf spark.executor.memoryOverhead=512M \
    #   --conf spark.executor.heartbeatInterval=60s \
    #   --conf spark.network.timeout=600s \
    #   --conf spark.storage.blockManagerHeartbeatTimeoutMs=600000 \
    #   --conf spark.ui.showConsoleProgress=false \
    #   $JAR \
    #   $dataset $mode delta $query true true true \
    #   > logs/${name}_${query}_delta.log

    echo "================================"
    echo "labelIndex begin"
    echo "================================"
    $SPARK \
      --class main.Main \
      --master local[4] \
      --driver-memory 3G \
      --executor-memory 3G \
      --conf spark.executor.memoryOverhead=512M \
      --conf spark.executor.heartbeatInterval=60s\
      --conf spark.network.timeout=600s\
      --conf spark.storage.blockManagerHeartbeatTimeoutMs=600000\
      --conf spark.ui.showConsoleProgress=false \
      $JAR \
      $dataset $mode labelindex $query true true true \
      > logs/${name}_${query}_rlabelindex.log

    # echo "================================"
    # echo "naive begin"
    # echo "================================"
    # $SPARK \
    #   --class main.Main \
    #   --master local[4] \
    #   --driver-memory 3G \
    #   --executor-memory 3G \
    #   --conf spark.executor.memoryOverhead=512M \
    #   --conf spark.ui.showConsoleProgress=false \
    #   --conf spark.executor.heartbeatInterval=60s \
    #   --conf spark.network.timeout=300s \
    #   --conf spark.default.parallelism=8 \
    #   --conf spark.sql.shuffle.partitions=8 \
    #   $JAR \
    #   $dataset $mode naive $query false false false \
    #   > logs/${name}_${query}_rnaive.log


    # echo "================================"
    # echo "hybrid begin"
    # echo "================================"
    # $SPARK \
    #   --class main.Main \
    #   --master local[4] \
    #   --driver-memory 3G \
    #   --executor-memory 3G \
    #   --conf spark.executor.memoryOverhead=512M \
    #   --conf spark.executor.heartbeatInterval=60s\
    #   --conf spark.network.timeout=600s\
    #   --conf spark.storage.blockManagerHeartbeatTimeoutMs=600000\
    #   --conf spark.ui.showConsoleProgress=false \
    #   $JAR \
    #   $dataset $mode hybrid $query true true true \
    #   > logs/${name}_${query}_hybrid.log

    # echo "================================"
    # echo "async begin"
    # echo "================================"
    # $SPARK \
    #   --class main.Main \
    #   --master local[4] \
    #   --driver-memory 3g \
    #   --conf spark.executor.memory=3g \
    #   $JAR \
    #   $dataset $mode async $query true true true \
    #   > logs/${name}_${query}_async.log

  done
done

echo "Done."
