#!/bin/bash

export KMP_DUPLICATE_LIB_OK=TRUE
export OMP_NUM_THREADS=1

# DATASETS=("patents" "lubm" "livejournal")
DATASETS=("test")
# QUERIES=("Q1" "Q2" "Q3" "Q4" "Q5" "Q6" "Q7" "Q8")
QUERIES=("Q1")

mkdir -p ../logs

for d in "${DATASETS[@]}"
do
  for q in "${QUERIES[@]}"
  do

    echo "Running $d $q"

    python run_query.py $d $q \
    > ../logs/linear_${d}_${q}.log

  done
done

echo "Done."