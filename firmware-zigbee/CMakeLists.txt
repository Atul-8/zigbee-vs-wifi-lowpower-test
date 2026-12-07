# Zigbee firmware for the Zigbee-vs-ESPHome power comparison (XIAO ESP32-C5 + Grove BME680).
#
# Two build variants (ZB0 baseline / ZB1 low power) share this one source tree; the
# variant only changes sdkconfig fragments (see sdkconfig.defaults.*, build.ps1/build.sh).
# There must be no #ifdef'd sensor/report logic differences between the variants.
cmake_minimum_required(VERSION 3.16)

# Local components: components/bme680 (Bosch vendor + adapter) and components/zcl_units
# (pure C unit conversion). `components/` is on the default search path.
set(EXTRA_COMPONENT_DIRS "${CMAKE_CURRENT_LIST_DIR}/components")

include($ENV{IDF_PATH}/tools/cmake/project.cmake)

project(zb_env_sensor)