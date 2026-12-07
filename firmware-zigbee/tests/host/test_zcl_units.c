/*
 * SPDX-License-Identifier: MIT
 *
 * Host unit tests for components/zcl_units (pure C, no ESP-IDF).
 *
 * The ZCL unit mapping is a controlled variable of the comparison: it must be the
 * same in the Zigbee firmware, in the ESPHome firmware and in the analysis tooling,
 * otherwise "same sensor value" stops meaning "same reported number".
 */

#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "zcl_units.h"

static int g_failures;

#define CHECK(cond)                                                                    \
    do {                                                                               \
        if (!(cond)) {                                                                 \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #cond);                      \
            g_failures++;                                                              \
        }                                                                              \
    } while (0)

#define CHECK_EQ_INT(actual, expected)                                                 \
    do {                                                                               \
        const long a_ = (long)(actual);                                                \
        const long e_ = (long)(expected);                                              \
        if (a_ != e_) {                                                                \
            printf("FAIL %s:%d: %s == %ld, expected %ld\n", __FILE__, __LINE__, #actual, a_, e_); \
            g_failures++;                                                              \
        }                                                                              \
    } while (0)

static void test_temperature(void)
{
    CHECK_EQ_INT(zcl_units_temp_centi(0.0f), 0);
    CHECK_EQ_INT(zcl_units_temp_centi(23.45f), 2345);
    CHECK_EQ_INT(zcl_units_temp_centi(-12.34f), -1234);
    /* rounding to the 0.01 degC grid (values chosen away from the .005 boundary,
     * which is not representable in binary floating point) */
    CHECK_EQ_INT(zcl_units_temp_centi(21.006f), 2101);
    CHECK_EQ_INT(zcl_units_temp_centi(21.004f), 2100);
    /* clamping keeps the int16 attribute range valid */
    CHECK_EQ_INT(zcl_units_temp_centi(1000.0f), INT16_MAX);
    CHECK_EQ_INT(zcl_units_temp_centi(-1000.0f), INT16_MIN);
    /* unknown sentinel */
    CHECK_EQ_INT(zcl_units_temp_centi(NAN), ZCL_UNITS_TEMP_UNKNOWN);
}

static void test_humidity(void)
{
    CHECK_EQ_INT(zcl_units_humidity_centi(0.0f), 0);
    CHECK_EQ_INT(zcl_units_humidity_centi(45.67f), 4567);
    CHECK_EQ_INT(zcl_units_humidity_centi(100.0f), 10000);
    /* 0x0405 MeasuredValue is a uint16 clamped to 0..10000 (0..100 %RH) */
    CHECK_EQ_INT(zcl_units_humidity_centi(-1.0f), 0);
    CHECK_EQ_INT(zcl_units_humidity_centi(120.0f), 10000);
    CHECK_EQ_INT(zcl_units_humidity_centi(NAN), ZCL_UNITS_RH_UNKNOWN);
}

static void test_pressure(void)
{
    /* ZCL pressure unit is 0.1 kPa = 100 Pa = 1 hPa */
    CHECK_EQ_INT(zcl_units_pressure_deci_kpa(101325.0f), 1013); /* 1013.25 hPa -> 1013 */
    CHECK_EQ_INT(zcl_units_pressure_deci_kpa(100000.0f), 1000);
    CHECK_EQ_INT(zcl_units_pressure_deci_kpa(0.0f), 0);
    CHECK_EQ_INT(zcl_units_pressure_deci_kpa(-5.0f), ZCL_UNITS_PRESSURE_UNKNOWN);
    CHECK_EQ_INT(zcl_units_pressure_deci_kpa(NAN), ZCL_UNITS_PRESSURE_UNKNOWN);
    CHECK_EQ_INT(zcl_units_pressure_deci_kpa(5.0e6f), INT16_MAX);
}

static void test_gas(void)
{
    CHECK_EQ_INT(zcl_units_gas_ohms(123456.7f), 123457);
    CHECK_EQ_INT(zcl_units_gas_ohms(0.4f), 0); /* rounds to 0: treated as "no gas value" */
    CHECK_EQ_INT(zcl_units_gas_ohms(-10.0f), 0);
    CHECK_EQ_INT(zcl_units_gas_ohms(NAN), 0);
    /* UINT32_MAX does not fit into a 32-bit long on Windows, compare as uint32_t */
    CHECK(zcl_units_gas_ohms(1.0e12f) == UINT32_MAX);
}

static void test_exceeds_delta(void)
{
    CHECK(zcl_units_exceeds_delta(100, 0, 100));
    CHECK(!zcl_units_exceeds_delta(99, 0, 100));
    CHECK(zcl_units_exceeds_delta(-100, 0, 100));
    CHECK(!zcl_units_exceeds_delta(-99, 0, 100));
    CHECK(zcl_units_exceeds_delta(0, 0, 0)); /* delta 0: every value "exceeds" */
    CHECK(zcl_units_exceeds_delta(INT32_MIN, INT32_MAX, 1)); /* no int64 overflow */
}

int main(void)
{
    test_temperature();
    test_humidity();
    test_pressure();
    test_gas();
    test_exceeds_delta();

    if (g_failures != 0) {
        printf("FAILED: %d assertion(s)\n", g_failures);
        return 1;
    }
    printf("PASS: zcl_units host tests\n");
    return 0;
}