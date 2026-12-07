/*
 * SPDX-License-Identifier: MIT
 *
 * Origin: Temperature_Humidity_HA/components/shared/zcl_units/include/zcl_units.h
 * (MIT, see ../LICENSE). Reused unchanged: the host unit tests in tests/host/ and
 * both firmwares must agree on the ZCL unit mapping.
 *
 * ZCL unit conversions shared by the sensor pipeline and the Zigbee layer.
 * Pure C (stdint + math only), no ESP-IDF dependency -> host-testable.
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ZCL "invalid/unknown" sentinels for measurement clusters. */
#define ZCL_UNITS_TEMP_UNKNOWN     ((int16_t)0x8000)  /* Temperature Measurement MeasuredValue */
#define ZCL_UNITS_RH_UNKNOWN       ((uint16_t)0xFFFF) /* Relative Humidity MeasuredValue */
#define ZCL_UNITS_PRESSURE_UNKNOWN ((int16_t)0x8000)  /* Pressure Measurement MeasuredValue */

/**
 * @brief Celsius -> ZCL temperature (int16, 0.01 degC).
 * @return clamped value, or ZCL_UNITS_TEMP_UNKNOWN for NaN.
 */
int16_t zcl_units_temp_centi(float celsius);

/**
 * @brief Relative humidity (%) -> ZCL (uint16, 0.01 %RH), clamped to 0..10000.
 * @return ZCL_UNITS_RH_UNKNOWN for NaN.
 */
uint16_t zcl_units_humidity_centi(float rh_percent);

/**
 * @brief Pressure in Pa -> ZCL Pressure Measurement value (int16, 0.1 kPa == hPa).
 * @return ZCL_UNITS_PRESSURE_UNKNOWN for NaN or negative input.
 */
int16_t zcl_units_pressure_deci_kpa(float pascals);

/**
 * @brief Gas resistance in Ohm -> uint32 (raw ohms, custom cluster attribute).
 * @return 0 for NaN or negative input.
 */
uint32_t zcl_units_gas_ohms(float ohms);

/**
 * @brief Reportable-change check: |value - reference| >= delta.
 */
bool zcl_units_exceeds_delta(int32_t value, int32_t reference, uint32_t delta);

#ifdef __cplusplus
}
#endif