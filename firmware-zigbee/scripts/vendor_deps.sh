#!/bin/sh
# Vendor the pre-built Zigbee stack into this repository (POSIX variant of
# vendor_deps.ps1), for build hosts without access to components.espressif.com.
#
#   ./scripts/vendor_deps.sh [REFERENCE_ROOT] [DESTINATION]
#
# Defaults:
#   REFERENCE_ROOT=/mnt/e/_00AE_PROJECR/.../Temperature_Humidity_HA
#   DESTINATION=<repo>/managed_components
#
# managed_components/ is git-ignored, so this is a per-build-host cache.
set -eu

COMPONENT="espressif__esp-zigbee-lib"
HERE=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
REPO=$(CDPATH= cd -- "$HERE/.." && pwd)

REFERENCE_ROOT="${1:-${REFERENCE_ROOT:-/mnt/e/_00AE_PROJECR/esp32c5_project/zigbee_application/Temperature_Humidity_HA}}"
DESTINATION="${2:-${DESTINATION:-$REPO/managed_components}}"

SRC="$REFERENCE_ROOT/managed_components/$COMPONENT"
DST="$DESTINATION/$COMPONENT"

echo "== source     : $SRC"
echo "== destination: $DST"

if [ ! -d "$SRC" ]; then
    echo "ERROR: source component not found (run one idf.py build in the reference project first)" >&2
    exit 1
fi
if [ ! -f "$SRC/.component_hash" ]; then
    echo "ERROR: missing .component_hash -- incomplete component checkout" >&2
    exit 1
fi
HASH=$(tr -d ' \r\n' < "$SRC/.component_hash")
echo "== component hash: $HASH"

mkdir -p "$DESTINATION"
rm -rf "$DST"
cp -R "$SRC" "$DST"

if [ ! -f "$DST/.component_hash" ] || [ "$(tr -d ' \r\n' < "$DST/.component_hash")" != "$HASH" ]; then
    echo "ERROR: copy incomplete or hash mismatch" >&2
    exit 1
fi

echo "== copied $(find "$DST" -type f | wc -l) files ($(du -sh "$DST" | cut -f1))"
echo "== done: managed_components is populated, idf.py build can run offline"