/*
 * SPDX-License-Identifier: MIT
 *
 * Sensor pipeline: BME680 forced-mode sampling + ZCL unit conversion.
 *
 * Controlled variables enforced here (and checked at compile time, so a drifted
 * experiment.yaml breaks the build instead of silently invalidating the
 * comparison):
 *   - forced mode, os_temp x8 / os_pres x4 / os_hum x4, IIR 3
 *   - gas heater 320 degC / 150 ms fired on EVERY sample (no 5 min gas interval)
 *   - one sample per EXP_SAMPLE_INTERVAL_MS, one report per sample, no
 *     change-triggered extras
 *   - first EXP_WARMUP_SAMPLES samples discarded
 */

#include "experiment_sensor.h"

#include <stddef.h>

#include "bme680.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "zcl_units.h"

/* Configuration (EXPERIMENT_* -> EXP_* alias layer, Kconfig fallbacks and the
 * compile-time experiment contract) lives in experiment_sensor.h, so every
 * translation unit sees the same values and the same #error checks. */

static const char *TAG = "exp_sensor";

/* ------------------------------------------------------------------ */
/* Task                                                                */
/* ------------------------------------------------------------------ */

#define EXP_INTERVAL_US ((int64_t)EXP_SAMPLE_INTERVAL_MS * 1000)
#define SENSOR_TASK_STACK (4096)
#define SENSOR_TASK_PRIO  (4)

static experiment_sample_cb_t s_on_sample;

static void convert_sample(const bme680_sample_t *raw, experiment_sample_t *out)
{
    /* No calibration offsets on purpose: the two firmwares must report the same
     * raw sensor values, offsets would turn into a per-firmware variable. */
    out->temperature_centi = zcl_units_temp_centi(raw->temperature_c);
    out->humidity_centi = zcl_units_humidity_centi(raw->humidity_pct);
    out->pressure_deci_kpa = zcl_units_pressure_deci_kpa(raw->pressure_pa);
    out->gas_ohms = zcl_units_gas_ohms(raw->gas_resistance_ohm);
    out->gas_valid = raw->gas_valid;
}

static void sensor_task(void *arg)
{
    (void)arg;

    bme680_bus_config_t bus = {
        .port = (i2c_port_num_t)0,
        .sda_gpio = (gpio_num_t)EXP_I2C_SDA_GPIO,
        .scl_gpio = (gpio_num_t)EXP_I2C_SCL_GPIO,
        .scl_speed_hz = (uint32_t)EXP_I2C_HZ,
        .address = (uint8_t)EXP_I2C_ADDR,
    };
    bme680_profile_t profile = {0};
    /* The experiment profile comes straight from experiment_config.h; the mapping
     * to Bosch oversampling/filter codes happens inside the bme680 component. */
    if (bme680_profile_from_values(&profile, EXP_OS_TEMP, EXP_OS_PRES, EXP_OS_HUM, EXP_IIR, EXP_HEATER_TEMP_C,
                                   EXP_HEATER_DUR_MS) != ESP_OK) {
        ESP_LOGE(TAG, "unsupported BME680 profile in experiment_config.h");
        vTaskDelete(NULL);
        return;
    }

    int warmup_left = EXP_WARMUP_SAMPLES;
    /* First sample IMMEDIATELY (t ~ 0 after init), then one sample per interval on
     * absolute deadlines. With EXP_WARMUP_SAMPLES = 3 the warm-up samples land at
     * 0 s / 60 s / 120 s and the first report is ~180 s after boot, which is what
     * the experiment docs and the analysis settle window assume. */
    int64_t next_us = esp_timer_get_time();

    for (;;) {
        if (!bme680_is_ready()) {
            esp_err_t err = bme680_init(&bus, &profile);
            if (err != ESP_OK) {
                /* Not fatal: retry on the next slot. Nothing is published while
                 * the sensor is missing (no substituted values). */
                ESP_LOGW(TAG, "BME680 init failed (%s), retrying next interval", esp_err_to_name(err));
            } else {
                /* The sensor restarted: the settling samples must be discarded
                 * again, otherwise the first published value is a cold one. */
                warmup_left = EXP_WARMUP_SAMPLES;
            }
        }

        if (bme680_is_ready()) {
            bme680_sample_t raw;
            if (bme680_read_forced(&raw) == ESP_OK) {
                experiment_sample_t sample;
                convert_sample(&raw, &sample);

                if (warmup_left > 0) {
                    warmup_left--;
                    ESP_LOGD(TAG, "warm-up sample discarded (%d left): %.2f C %.2f %%RH", warmup_left,
                             raw.temperature_c, raw.humidity_pct);
                } else {
                    /* Exactly one publish call per accepted sample. There is no
                     * "changed by more than X" shortcut in the report path, so a
                     * sample cannot produce a second report. */
                    s_on_sample(&sample);
                    ESP_LOGD(TAG, "published: T=%d (0.01C) RH=%u (0.01%%) P=%d (0.1kPa) G=%lu ohm valid=%d",
                             sample.temperature_centi, sample.humidity_centi, sample.pressure_deci_kpa,
                             (unsigned long)sample.gas_ohms, (int)sample.gas_valid);
                }
            } else {
                /* A dropped sample stays dropped: no retry, no last-value reuse,
                 * so the report series has exactly one gap per failed sample. */
                ESP_LOGW(TAG, "sample dropped (read failed)");
            }
        }

        /* Absolute pacing: the next wake-up is scheduled from the deadline, not
         * from "now", so the 60 s cadence does not drift with conversion time. */
        next_us += EXP_INTERVAL_US;
        const int64_t now_us = esp_timer_get_time();
        if (next_us <= now_us) {
            /* Fell behind (sensor init retry, slow I2C): re-anchor to the next slot
             * instead of bursting through the missed samples. */
            next_us = now_us + EXP_INTERVAL_US;
        }
        vTaskDelay(pdMS_TO_TICKS((next_us - now_us + 999) / 1000));
    }
}

esp_err_t experiment_sensor_start(experiment_sample_cb_t on_sample)
{
    if (on_sample == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    s_on_sample = on_sample;
    if (xTaskCreate(sensor_task, "exp_sensor", SENSOR_TASK_STACK, NULL, SENSOR_TASK_PRIO, NULL) != pdPASS) {
        return ESP_ERR_NO_MEM;
    }
    return ESP_OK;
}

uint32_t experiment_sensor_warmup_samples(void)
{
    return (uint32_t)EXP_WARMUP_SAMPLES;
}

uint32_t experiment_sensor_interval_ms(void)
{
    return (uint32_t)EXP_SAMPLE_INTERVAL_MS;
}