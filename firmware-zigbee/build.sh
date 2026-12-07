#!/bin/sh
# Build one variant of the Zigbee env-sensor firmware (Linux/macOS build host).
#
#   ./build.sh zb0                  # ZB0 always-on baseline
#   ./build.sh zb1                  # ZB1 sleepy low-power
#   ./build.sh zb1 --debug          # ZB1 + console+logs (join debugging only)
#   ./build.sh zb0 --clean --vendor-deps
#
# The variant is expressed ONLY through the sdkconfig fragment list passed to
# idf.py (-D SDKCONFIG_DEFAULTS="sdkconfig.defaults;<variant>[;debug]"); the source
# tree is shared, so the two images cannot drift in sensor/report behaviour.
#
# Requires ESP-IDF v6.1 (IDF_PATH set and export.sh sourced, or set IDF_PATH here).
set -eu

usage() {
    echo "usage: $0 {zb0|zb1} [--debug] [--clean] [--vendor-deps]" >&2
    exit 2
}

VARIANT=""
DEBUG=0
CLEAN=0
VENDOR=0
for arg in "$@"; do
    case "$arg" in
        zb0|zb1) VARIANT="$arg" ;;
        --debug) DEBUG=1 ;;
        --clean) CLEAN=1 ;;
        --vendor-deps) VENDOR=1 ;;
        -h|--help) usage ;;
        *) echo "unknown argument: $arg" >&2; usage ;;
    esac
done
[ -n "$VARIANT" ] || usage

REPO=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
IDF_PATH="${IDF_PATH:-}"
if [ -z "$IDF_PATH" ] || [ ! -f "$IDF_PATH/tools/idf.py" ]; then
    echo "ESP-IDF not found: set IDF_PATH (and source \$IDF_PATH/export.sh)" >&2
    exit 1
fi
PY="${PYTHON:-python3}"

NAME="$VARIANT"
FRAGMENTS="sdkconfig.defaults;sdkconfig.defaults.$VARIANT"
if [ "$DEBUG" -eq 1 ]; then
    NAME="$VARIANT-debug"
    FRAGMENTS="$FRAGMENTS;sdkconfig.defaults.debug"
    echo "== DEBUG overlay: console + INFO logs enabled -- power numbers are INVALID"
fi

BUILD_ROOT="${BUILD_ROOT:-$REPO/build}"
BUILD_DIR="$BUILD_ROOT/$NAME"
SDKCONFIG="$BUILD_DIR/sdkconfig"

if [ "$VENDOR" -eq 1 ]; then
    echo "== vendoring managed_components (offline build)"
    # shellcheck disable=SC2016
    REFERENCE_ROOT="${REFERENCE_ROOT:-/mnt/e/_00AE_PROJECR/esp32c5_project/zigbee_application/Temperature_Humidity_HA}"
    "$REPO/scripts/vendor_deps.sh" "$REFERENCE_ROOT" "${DESTINATION:-$REPO/managed_components}"
fi

if [ "$CLEAN" -eq 1 ] && [ -d "$BUILD_DIR" ]; then
    echo "== clean $BUILD_DIR"
    rm -rf "$BUILD_DIR"
fi

echo
echo "== idf.py command"
echo "   $PY $IDF_PATH/tools/idf.py -B $BUILD_DIR -D IDF_TARGET=esp32c5 -D SDKCONFIG=$SDKCONFIG -D SDKCONFIG_DEFAULTS=$FRAGMENTS build"
echo "   cwd: $REPO"
echo

cd "$REPO"
"$PY" "$IDF_PATH/tools/idf.py" \
    -B "$BUILD_DIR" \
    -D IDF_TARGET=esp32c5 \
    -D "SDKCONFIG=$SDKCONFIG" \
    -D "SDKCONFIG_DEFAULTS=$FRAGMENTS" \
    build

APP_BIN=$(find "$BUILD_DIR" -maxdepth 1 -name 'zb_env_sensor.bin' -print 2>/dev/null | head -n 1 || true)
echo
echo "== build OK: $NAME"
if [ -n "$APP_BIN" ]; then
    echo "   app image : $APP_BIN ($(wc -c < "$APP_BIN") bytes)"
fi
echo "   sdkconfig : $SDKCONFIG"
echo
echo "Flash (USB-Serial/JTAG):"
echo "   $PY $IDF_PATH/tools/idf.py -B $BUILD_DIR -p /dev/ttyACM0 flash"