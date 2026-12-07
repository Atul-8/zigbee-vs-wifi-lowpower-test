# Bosch BME68x SensorAPI (vendor drop) -- DO NOT EDIT.
#
# Source : https://github.com/boschsensortec/BME68x_SensorAPI
# Copied : verbatim from the reference project
#          Temperature_Humidity_HA/components/core/bme680/vendor
# License: BSD-3-Clause, see ./LICENSE
#
# Files:
#   bme68x.c        - driver implementation
#   bme68x.h        - public driver API
#   bme68x_defs.h   - register/enum/struct definitions (defines BME68X_USE_FPU,
#                     which makes struct bme68x_data carry float values)
#   LICENSE         - upstream BSD-3-Clause text
#
# Local modification policy: none. The ESP-IDF glue (I2C master transport, forced
# mode sequencing, heater profile) lives in ../bme680.c, so a future vendor update
# can be re-dropped without conflicts.
#
# SHA-256 of the drop as vendored here (verify before re-dropping):
#   bme68x.c       BAD525EA57FE57A5...
#   bme68x.h       09ED6BABF92955CE...
#   bme68x_defs.h  5F59C0BAFBCC416C...
#   LICENSE        56DF116398E0B72A...
# (full digests: see the "Vendor audit" section of the repository README)