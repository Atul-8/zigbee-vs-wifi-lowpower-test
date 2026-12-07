#!/bin/sh
# Host test runner (Linux/macOS). Requires a C11 compiler + libm on PATH.
#
#   sh tests/host/run_tests.sh
#
# Exit code 0 = all tests passed.
set -eu

CC="${CC:-gcc}"
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(CDPATH= cd -- "$HERE/../.." && pwd)
OUT="$ROOT/build/host-tests"

mkdir -p "$OUT"
echo "== compiler: $($CC --version | head -n 1)"

CFLAGS="-std=c11 -Wall -Wextra -Werror"

echo
echo "== build zcl_units"
$CC $CFLAGS -I "$ROOT/components/zcl_units/include" \
    "$HERE/test_zcl_units.c" "$ROOT/components/zcl_units/zcl_units.c" \
    -o "$OUT/test_zcl_units" -lm
echo "== run zcl_units"
"$OUT/test_zcl_units"

echo
echo "== build experiment_contract (real main/experiment_sensor.h + stub esp_err.h)"
$CC $CFLAGS -I "$HERE/stub" -I "$ROOT/main" \
    "$HERE/test_experiment_contract.c" \
    -o "$OUT/test_experiment_contract"
echo "== run experiment_contract"
"$OUT/test_experiment_contract"

echo
echo "ALL HOST TESTS PASSED"