#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Spike S1 (WP-S1): every measure of the report. Resumable: a run whose result file exists is
# skipped. The driver waits for the CI runner to be idle before each run and repeats a run during
# which a CI job started. Needs python 3.14 and about 9 GB of free disk.
#   ./run.sh generate   generate the reference dataset (seed 1)
#   ./run.sh sizes | cache | variations | memory | all
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || { uv venv .venv --python 3.14 && uv pip install --python .venv/bin/python -r requirements.txt; }
py=.venv/bin/python
ROWS=${S1_ROWS:-100000000}
data=data/ref
mkdir -p results
min_free_mb=4300

guard() { # never let the disk fall below 4 GB (here with a margin)
  free=$(df -m --output=avail . | tail -1)
  [ "$free" -gt "$min_free_mb" ] || { echo "disk: only ${free} MB free" >&2; exit 1; }
}

# go NAME driver-args...: one measured run, result in results/NAME.json
go() {
  name=$1; shift
  [ -s "results/$name.json" ] && return 0
  guard
  find "${data%/}/tmp" -type f -delete 2>/dev/null || true   # killed workers leave spill files behind
  nice -n 5 $py driver.py run --data "$data" "$@" > "results/$name.tmp" 2> "results/$name.log"
  mv "results/$name.tmp" "results/$name.json"
  echo "done $name"
}

generate() { [ -d "$data" ] || nice -n 19 $py generate.py "$data" "$ROWS" 1; }

sizes() {
  for files in 20 8 4 2; do
    for s in aggregation dashboard window_offset window_id sort_filter sort_filter_narrow sort_scroll; do
      go "size-${files}x5M-$s" --files "$files" --scenario "$s" --duration 60
    done
  done
  for s in aggregation dashboard sort_filter_narrow window_id; do
    go "single-user-$s" --files 12 --scenario "$s" --users 1 --duration 30 --warmup 5
  done
  go "mix-20-users" --files 12 --scenario mix --duration 120
  go "mix-50-users-think-3s" --files 12 --scenario mix --duration 120 --users 50 --think 3
}

cache() {
  for s in aggregation dashboard sort_filter_narrow window_offset; do
    go "nocache-$s" --files 12 --scenario "$s" --duration 60
    go "cache-$s" --files 12 --scenario "$s" --duration 60 --cache
  done
}

variations() {
  # processes versus threads, the total memory budget (6 GB) and the 24 hardware threads fixed
  go "procs-1x24" --files 12 --scenario mix --procs 1 --threads 24 --slots 24 --memory 6000MB --duration 90
  go "procs-4x6" --files 12 --scenario mix --procs 4 --threads 6 --slots 6 --memory 1500MB --duration 90
  go "procs-8x3" --files 12 --scenario mix --procs 8 --threads 3 --slots 3 --memory 750MB --duration 90
  go "procs-24x1" --files 12 --scenario mix --procs 24 --threads 1 --slots 1 --memory 250MB --duration 90
  # memory limit per query (operator_memory_limit), 4 processes of 1500 MB
  for m in 128MB 512MB; do
    go "opmem-$m" --files 12 --scenario mix --operator-memory "$m" --duration 90
  done
  # row-group size and sort order, on 5 million rows (one file)
  for v in rg128k-unsorted rg1M-unsorted rg1M-by-date rg128k-by-date; do
    if [ ! -s "results/variant-$v-sort_filter_narrow.json" ]; then
      guard
      rm -rf data/var; mkdir -p data/var
      nice -n 10 $py variants.py "$data" data/var "$v" 1
      for s in aggregation window_id sort_filter_narrow; do
        data=data/var/$v go "variant-$v-$s" --files 0 --scenario "$s" --duration 45 --warmup 8
      done
      du -sb "data/var/$v" | cut -f1 > "results/variant-$v-bytes.txt"
      rm -rf data/var
    fi
  done
}

memory() {
  [ -s results/memory-budget.json ] && return 0
  nice -n 5 $py driver.py memory --data "$data" --files 12 --limits 256MB 1GB --temp-caps 400MB 0MB \
    > results/memory-budget.tmp 2> results/memory-budget.log
  mv results/memory-budget.tmp results/memory-budget.json
}

# Second pass, after the first pass showed that 6 threads of a process, each decoding a row group of
# 1 million rows, need more than 1.5 GB: the same 20 million rows with row groups of 122,880 rows,
# and the memory test again with a larger spill allowance. Needs the first 4 files only.
confirm() {
  guard
  if [ ! -d data/var-rg128k ]; then
    mkdir -p data/var-rg128k data/vtmp
    nice -n 10 $py variants.py "$data" data/vtmp rg128k-unsorted 4
    mv data/vtmp/rg128k-unsorted data/var-rg128k; rm -rf data/vtmp
  fi
  for s in aggregation dashboard sort_filter_narrow sort_filter window_id; do
    data=data/var-rg128k/rg128k-unsorted go "rg128k-20M-$s" --files 0 --scenario "$s" --duration 60
  done
  go "rls-aggregation-20M" --files 4 --scenario aggregation_rls --duration 60
  if [ ! -s results/memory-budget.json ]; then
    nice -n 5 $py driver.py memory --data "$data" --files 4 --limits 256MB 1GB --temp-caps 1GB 0MB \
      > results/memory-budget.tmp 2> results/memory-budget.log
    mv results/memory-budget.tmp results/memory-budget.json
  fi
}

# Third pass, after the review of the first report: failed requests are counted in the same window
# as the successful ones (driver.py), so every run that had failures is measured again, at the
# sizes the disk allows, and the spill allowance and the memory per process are separated.
round2() { # 100 million rows: the spill allowance is 500 MB per process (4 x 500 MB = 2 GB), the most
  # the 4 GB disk floor allows; at 1 GB per process a dashboard page run was aborted by the guard
  for s in dashboard sort_filter sort_scroll; do
    go "r2-size-20x5M-$s" --files 20 --scenario "$s" --temp-cap 500MB --duration 60
  done
  go "r2-single-user-dashboard" --files 20 --scenario dashboard --users 1 --temp-cap 500MB --duration 30 --warmup 5
  go "r2-single-user-sort_filter" --files 20 --scenario sort_filter --users 1 --temp-cap 500MB --duration 30 --warmup 5
}

round2b() { # 40 million rows and fewer (delete files 8 and above of the dataset first)
  for files in 8 4 2; do
    for s in dashboard sort_filter sort_scroll; do
      go "r2-size-${files}x5M-$s" --files "$files" --scenario "$s" --duration 60
    done
  done
  for s in dashboard aggregation sort_filter_narrow window_offset; do
    go "r2-nocache-$s" --files 8 --scenario "$s" --duration 60
    go "r2-cache-$s" --files 8 --scenario "$s" --duration 60 --cache
  done
  go "r2-mix-20-users" --files 8 --scenario mix --duration 120
  go "r2-mix-50-users-think-3s" --files 8 --scenario mix --duration 120 --users 50 --think 3
  go "r2-procs-1x24" --files 8 --scenario mix --procs 1 --threads 24 --slots 24 --memory 6000MB --duration 90
  go "r2-procs-4x6" --files 8 --scenario mix --procs 4 --threads 6 --slots 6 --memory 1500MB --duration 90
  go "r2-procs-8x3" --files 8 --scenario mix --procs 8 --threads 3 --slots 3 --memory 750MB --duration 90
  go "r2-procs-24x1" --files 8 --scenario mix --procs 24 --threads 1 --slots 1 --memory 250MB --duration 90
  for m in 128MB 512MB; do
    go "r2-opmem-$m" --files 8 --scenario mix --operator-memory "$m" --duration 90
  done
  # spill allowance (per process) against memory: dashboard at 40M, SELECT * at 20M with 4 x 6
  for cap in 1GB 2GB; do
    go "r2-spill-dashboard-40M-cap$cap" --files 8 --scenario dashboard --temp-cap "$cap" --duration 60
  done
  go "r2-sortall-20M-mem1500-cap1GB" --files 4 --scenario sort_filter --duration 60
  go "r2-sortall-20M-mem1500-cap2GB" --files 4 --scenario sort_filter --temp-cap 2GB --duration 60
  go "r2-sortall-20M-mem2400-cap1GB" --files 4 --scenario sort_filter --memory 2400MB --duration 60
}

case "${1:-all}" in
  round2) round2 ;;
  round2b) round2b ;;
  confirm) confirm ;;
  generate) generate ;;
  sizes) sizes ;;
  cache) cache ;;
  variations) variations ;;
  memory) memory ;;
  all) generate; sizes; cache; memory; variations ;;
esac
