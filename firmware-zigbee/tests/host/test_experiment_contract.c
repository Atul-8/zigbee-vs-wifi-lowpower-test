/*
 * SPDX-License-Identifier: MIT
 *
 * Host-side check of the experiment contract as the FIRMWARE sees it.
 *
 * This compiles main/experiment_sensor.h (the real header, with the real
 * EXPERIMENT_* -> EXP_* alias layer and the real #error block) against a stub
 * esp_err.h, and re-asserts every value from the consumer side. It fails to
 * compile if the generated header stops providing a macro or if a value drifts,
 * which is exactly the failure mode that would silently invalidate a metering run.
 */

#include <stdio.h>

#include "experiment_sensor.h"

/* The generated header must use these names; the alias layer maps them to EXP_*. */
#ifndef EXPERIMENT_SAMPLE_INTERVAL_MS
#error "experiment_config.h is missing EXPERIMENT_SAMPLE_INTERVAL_MS (generator drift)"
#endif
#ifndef EXPERIMENT_OS_TEMP
#error "experiment_config.h is missing EXPERIMENT_OS_TEMP (generator drift)"
#endif
#ifndef EXPERIMENT_IIR_FILTER
#error "experiment_config.h is missing EXPERIMENT_IIR_FILTER (generator drift)"
#endif

/* Consumer-side mirror of the contract in experiment_sensor.h. */
_Static_assert(EXP_SAMPLE_INTERVAL_MS == 60000, "sample interval");
_Static_assert(EXP_REPORT_INTERVAL_MS == 60000, "report interval");
_Static_assert(EXP_GAS_INTERVAL_MS == 60000, "gas interval (every sample)");
_Static_assert(EXP_WARMUP_SAMPLES == 3, "warm-up samples");
_Static_assert(EXP_I2C_SDA_GPIO == 10, "SDA");
_Static_assert(EXP_I2C_SCL_GPIO == 9, "SCL");
_Static_assert(EXP_I2C_HZ == 100000, "I2C clock");
_Static_assert(EXP_I2C_ADDR == 0x76, "I2C address");
_Static_assert(EXP_OS_TEMP == 8, "os_temp");
_Static_assert(EXP_OS_PRES == 4, "os_pres");
_Static_assert(EXP_OS_HUM == 4, "os_hum");
_Static_assert(EXP_IIR == 3, "IIR");
_Static_assert(EXP_HEATER_TEMP_C == 320, "heater temperature");
_Static_assert(EXP_HEATER_DUR_MS == 150, "heater duration");
_Static_assert(EXP_METRICS_WINDOW_MS == 600000, "metering window");

/* The pipeline must produce at most one report per sampling period: the report
 * period is the sample period, and gas is measured on every sample. */
_Static_assert(EXP_REPORT_INTERVAL_MS == EXP_SAMPLE_INTERVAL_MS, "one report per sample");
_Static_assert(EXP_GAS_INTERVAL_MS <= EXP_SAMPLE_INTERVAL_MS, "gas on every sample");

int main(void)
{
    printf("experiment contract (firmware view)\n");
    printf("  sample interval   : %d ms\n", (int)EXP_SAMPLE_INTERVAL_MS);
    printf("  report interval   : %d ms\n", (int)EXP_REPORT_INTERVAL_MS);
    printf("  gas interval      : %d ms (every sample)\n", (int)EXP_GAS_INTERVAL_MS);
    printf("  warm-up samples   : %d\n", (int)EXP_WARMUP_SAMPLES);
    printf("  I2C               : SDA=%d SCL=%d %d Hz addr=0x%02X\n", (int)EXP_I2C_SDA_GPIO, (int)EXP_I2C_SCL_GPIO,
           (int)EXP_I2C_HZ, (unsigned)EXP_I2C_ADDR);
    printf("  BME680            : os_temp=%d os_pres=%d os_hum=%d IIR=%d heater=%d C / %d ms\n", (int)EXP_OS_TEMP,
           (int)EXP_OS_PRES, (int)EXP_OS_HUM, (int)EXP_IIR, (int)EXP_HEATER_TEMP_C, (int)EXP_HEATER_DUR_MS);
    printf("  metering window   : %d ms\n", (int)EXP_METRICS_WINDOW_MS);
    printf("PASS: experiment contract matches the firmware aliases\n");
    return 0;
}