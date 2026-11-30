#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Spike S1 (WP-S1): every measure of the report. Resumable: a run whose result file exists is
# skipped. The driver waits for the CI runner to be idle before each run and repeats a run during
# which a CI job started. Needs python 3.14 and about 3 GB of free disk.
#   ./run.sh generate   generate the reference dataset (seed 1)
#   ./run.sh sizes | cache | variations | memory | all
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || { uv venv .venv --python 3.14 && uv pip install --python .venv/bin/python -r requirements.txt; }
py=.venv/bin/python
ROWS=${S1_ROWS:-30000000}
data=data/ref
mkdir -p results
min_free_mb=2300

guard() { # never let the disk fall below 2 GB (here with a margin)
  free=$(df -m --output=avail . | tail -1)
  [ "$free" -gt "$min_free_mb" ] || { echo "disk: only ${free} MB free" >&2; exit 1; }
}

# go NAME driver-args...: one measured run, result in results/NAME.json
go() {
  name=$1; shift
  [ -s "results/$name.json" ] && return 0
  guard
  nice -n 5 $py driver.py run --data "$data" "$@" > "results/$name.tmp" 2> "results/$name.log"
  mv "results/$name.tmp" "results/$name.json"
  echo "done $name"
}

generate() { [ -d "$data" ] || nice -n 19 $py generate.py "$data" "$ROWS" 1; }

sizes() {
  for files in 6 4 3 2 1; do
    for s in aggregation dashboard window_offset window_id sort_filter sort_filter_narrow sort_scroll; do
      go "size-${files}x5M-$s" --files "$files" --scenario "$s" --duration 60
    done
  done
  for s in aggregation dashboard sort_filter_narrow window_id; do
    go "single-user-$s" --files 6 --scenario "$s" --users 1 --duration 30 --warmup 5
  done
  go "rls-aggregation" --files 6 --scenario aggregation_rls --duration 60
  go "mix-20-users" --files 6 --scenario mix --duration 120
  go "mix-50-users-think-3s" --files 6 --scenario mix --duration 120 --users 50 --think 3
}

cache() {
  for s in aggregation dashboard sort_filter_narrow window_offset; do
    go "cache-$s" --files 6 --scenario "$s" --duration 60 --cache
  done
}

variations() {
  # processes versus threads, the total memory budget (6 GB) and the 24 hardware threads fixed
  go "procs-1x24" --files 6 --scenario mix --procs 1 --threads 24 --slots 24 --memory 6000MB --duration 90
  go "procs-2x12" --files 6 --scenario mix --procs 2 --threads 12 --slots 12 --memory 3000MB --duration 90
  go "procs-4x6" --files 6 --scenario mix --procs 4 --threads 6 --slots 6 --memory 1500MB --duration 90
  go "procs-8x3" --files 6 --scenario mix --procs 8 --threads 3 --slots 3 --memory 750MB --duration 90
  go "procs-24x1" --files 6 --scenario mix --procs 24 --threads 1 --slots 1 --memory 250MB --duration 90
  go "procs-4x6-slots2" --files 6 --scenario mix --procs 4 --threads 6 --slots 2 --memory 1500MB --duration 90
  # memory limit per query (operator_memory_limit), 4 processes of 1500 MB
  for m in 64MB 128MB 256MB; do
    go "opmem-$m" --files 6 --scenario mix --operator-memory "$m" --duration 90
  done
  # row-group size and sort order, on 5 million rows (one file)
  for v in rg128k-unsorted rg1M-unsorted rg4M-unsorted rg1M-by-date rg128k-by-date rg1M-by-country-date; do
    if [ ! -s "results/variant-$v-sort_filter_narrow.json" ]; then
      guard
      rm -rf data/var; mkdir -p data/var
      nice -n 10 $py variants.py "$data" data/var "$v" 1
      for s in aggregation window_id sort_filter_narrow dashboard; do
        data=data/var/$v go "variant-$v-$s" --files 0 --scenario "$s" --duration 45 --warmup 8
      done
      du -sb "data/var/$v" | cut -f1 > "results/variant-$v-bytes.txt"
      rm -rf data/var
    fi
  done
}

memory() {
  [ -s results/memory-budget.json ] && return 0
  nice -n 5 $py driver.py memory --data "$data" --files 6 --limits 64MB 256MB 1GB 3GB --temp-caps 300MB 0MB \
    > results/memory-budget.tmp 2> results/memory-budget.log
  mv results/memory-budget.tmp results/memory-budget.json
}

case "${1:-all}" in
  generate) generate ;;
  sizes) sizes ;;
  cache) cache ;;
  variations) variations ;;
  memory) memory ;;
  all) generate; sizes; cache; memory; variations ;;
esac
