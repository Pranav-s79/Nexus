#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.."

python -m unittest discover -s tests -v
bash sim/reference.sh
for target in tiles lab; do
    make -C sim TARGET="$target" lint
    make -C sim TARGET="$target"
done
for mode in 2 3 4 5 6 7 8 9; do
    make -C sim TARGET=mac MODE="$mode" lint
    make -C sim TARGET=mac MODE="$mode"
done
make -C sim TARGET=mac CONTEXTS=8 lint
make -C sim TARGET=mac CONTEXTS=8
verilator --lint-only -Wall --top-module alu_slice rtl/execution/alu_slice.sv
for width in 1 4 8 16 32 65; do
    make -C sim lint WIDTH="$width"
    make -C sim WIDTH="$width"
done

make -C sim lint TARGET=lane SLICE_WIDTH=1 SLICES=2
make -C sim TARGET=lane SLICE_WIDTH=1 SLICES=2
make -C sim lint TARGET=lane
make -C sim TARGET=lane

for target in imem dmem; do
    for words in 2 1024 4096; do
        make -C sim TARGET="$target" WORDS="$words" lint sim
    done
done

# The board image uses CPU MODE=2.
for mode in 0 2; do
    make -C sim TARGET=cpu MODE="$mode" lint sim
done
make -C sim TARGET=cpu_lab lint sim

run_backend() {
    make -C sim lint TARGET=backend "$@"
    make -C sim TARGET=backend "$@"
}

run_backend MODE=0
run_backend MODE=1
run_backend MODE=2
for fixed_slices in 1 2 3; do
    run_backend MODE=3 FIXED_SLICES="$fixed_slices"
done
run_backend LANES=1 SLICE_WIDTH=16 THREADS=3 INPUT_PORTS=3 OUTPUT_PORTS=1 \
    ISSUE_DEPTH=2 RESULT_DEPTH=2 TAG_WIDTH=5
run_backend LANES=1 SLICE_WIDTH=32 THREADS=1 INPUT_PORTS=1 OUTPUT_PORTS=1 \
    ISSUE_DEPTH=1 RESULT_DEPTH=1
run_backend INPUT_PORTS=4 OUTPUT_PORTS=4
run_backend LANES=3 SLICE_WIDTH=4 THREADS=7 ISSUE_DEPTH=5 RESULT_DEPTH=2 \
    INPUT_PORTS=4 OUTPUT_PORTS=1 TAG_WIDTH=6

make -C bringup/basys3-bringup/sim
