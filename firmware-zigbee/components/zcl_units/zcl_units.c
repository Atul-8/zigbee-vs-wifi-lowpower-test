/*
 * SPDX-License-Identifier: MIT
 *
 * Origin: Temperature_Humidity_HA/components/shared/zcl_units/zcl_units.c
 * (MIT, "Copyright (c) 2026 Temperature_Humidity_HA contributors", see LICENSE).
 * Reused unchanged in this repository -- the ZCL unit definitions are the same
 * for both firmwares and must stay identical for the comparison.
 */

#include "zcl_units.h"

#include <math.h>

static long clamp_long(long v, long lo, long hi)
{
    if (v < lo) {
        return lo;
    }
    if (v > hi) {
        return hi;
    }
    return v;
}

int16_t zcl_units_temp_centi(float celsius)
{
    if (isnan(celsius)) {
        return ZCL_UNITS_TEMP_UNKNOWN;
    }
    const long centi = lroundf(celsius * 100.0f);
    return (int16_t)clamp_long(centi, INT16_MIN, INT16_MAX);
}

uint16_t zcl_units_humidity_centi(float rh_percent)
{
    if (isnan(rh_percent)) {
        return ZCL_UNITS_RH_UNKNOWN;
    }
    const long centi = lroundf(rh_percent * 100.0f);
    return (uint16_t)clamp_long(centi, 0, 10000);
}

int16_t zcl_units_pressure_deci_kpa(float pascals)
{
    if (isnan(pascals) || pascals < 0.0f) {
        return ZCL_UNITS_PRESSURE_UNKNOWN;
    }
    /* 1 ZCL unit = 0.1 kPa = 100 Pa */
    const long deci_kpa = lroundf(pascals / 100.0f);
    return (int16_t)clamp_long(deci_kpa, 0, INT16_MAX);
}

uint32_t zcl_units_gas_ohms(float ohms)
{
    if (isnan(ohms) || ohms <= 0.0f) {
        return 0;
    }
    if (ohms >= 4294967295.0f) {
        return UINT32_MAX;
    }
    return (uint32_t)lroundf(ohms);
}

bool zcl_units_exceeds_delta(int32_t value, int32_t reference, uint32_t delta)
{
    const int64_t diff = (int64_t)value - (int64_t)reference;
    const uint64_t magnitude = (uint64_t)(diff < 0 ? -diff : diff);
    return magnitude >= (uint64_t)delta;
}