#!/bin/sh
# 一键编译 zb0-always-on（Linux 构建机，含 ESP-IDF v6.1，IDF_PATH 已设）
set -eu
ROOT="$(dirname "$(dirname "$0")")"
cd "$ROOT/firmware-zigbee"
./build.sh zb0
