#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "$0")"
root=$PWD
runs=/home/liujx26/curpq-runs
base=$runs/sf1-training-20261209.bOFyRX
prior=$runs/sf1-d-variants.8NVHUB/gpu-evaluation
[[ $(hostname -s) == sg-liujx26-261207-e2ddd-default0-0 ]]
exec 9>queue.lock
flock -n 9
(cd "$base/source-final" && sha256sum --quiet -c "$base/source-files.sha256")
export PYTHONPATH="$base/source-final" PROTOCOL_BUFFERS_PYTHON_IMPLEMENTATION=python
export OMP_NUM_THREADS=1 MKL_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
protector=$(cat "$prior/protection.pid")
expected="bash $prior/protect-isolated.sh"
paused=0
restore() {
  if [[ "$paused" == 1 && $(ps -p "$protector" -o args= || true) == "$expected" ]]; then
    kill -CONT "$protector"
    paused=0
    printf 'Protection resumed\n'
  fi
}
trap restore EXIT
trap 'exit 143' TERM
trap 'exit 130' INT
if [[ $(ps -p "$protector" -o args= || true) == "$expected" && $(ps -p "$protector" -o stat=) != T* ]]; then
  kill -STOP "$protector"
  paused=1
fi
for ((check=0; check<48; check++)); do
  [[ -n $(nvidia-smi --query-compute-apps=pid --format=csv,noheader,nounits) ]] || break
  sleep 3
done
test -z "$(nvidia-smi --query-compute-apps=pid --format=csv,noheader,nounits)"
timeout -k 15s 25m python3 -u experiment.py paired > paired.log 2>&1
touch PAIRED_DONE
restore
timeout -k 15s 120m python3 -u experiment.py budgets > budgets.log 2>&1
touch QUEUE_DONE
