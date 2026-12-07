/*
 * SPDX-License-Identifier: MIT
 *
 * Sensor pipeline for the Zigbee side of the comparison: exactly one forced-mode
 * BME680 sample every EXP_SAMPLE_INTERVAL_MS, converted to ZCL units, delivered to
 * the publish callback exactly once per sample.
 *
 * The pipeline is deliberately identical for ZB0 and ZB1 -- the variants must not
 * differ here in any byte (the only intended differences are the power-management
 * knobs listed in README.md "Variant matrix").
 *
 * Configuration flow:
 *   experiment.yaml --(umbrella tools/gen_configs.py)--> main/experiment_config.h
 *   --> EXP_* alias layer below --> this module.
 * The generated header uses the EXPERIMENT_* names; the firmware code uses EXP_*
 * so that a Kconfig fallback can be substituted when a macro is missing.
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"
#include "experiment_config.h"

#ifdef __cplusplus
extern "C" {
#endif

/* ------------------------------------------------------------------ */
/* Alias layer: generated EXPERIMENT_* -> firmware EXP_*               */
/* ------------------------------------------------------------------ */

#if defined(EXPERIMENT_SAMPLE_INTERVAL_MS)
#define EXP_SAMPLE_INTERVAL_MS EXPERIMENT_SAMPLE_INTERVAL_MS
#endif
#if defined(EXPERIMENT_GAS_INTERVAL_MS)
#define EXP_GAS_INTERVAL_MS EXPERIMENT_GAS_INTERVAL_MS
#endif
#if defined(EXPERIMENT_WARMUP_SAMPLES)
#define EXP_WARMUP_SAMPLES EXPERIMENT_WARMUP_SAMPLES
#endif
#if defined(EXPERIMENT_I2C_SDA)
#define EXP_I2C_SDA_GPIO EXPERIMENT_I2C_SDA
#endif
#if defined(EXPERIMENT_I2C_SCL)
#define EXP_I2C_SCL_GPIO EXPERIMENT_I2C_SCL
#endif
#if defined(EXPERIMENT_I2C_HZ)
#define EXP_I2C_HZ EXPERIMENT_I2C_HZ
#endif
#if defined(EXPERIMENT_I2C_ADDR)
#define EXP_I2C_ADDR EXPERIMENT_I2C_ADDR
#endif
#if defined(EXPERIMENT_OS_TEMP)
#define EXP_OS_TEMP EXPERIMENT_OS_TEMP
#endif
#if defined(EXPERIMENT_OS_PRES)
#define EXP_OS_PRES EXPERIMENT_OS_PRES
#endif
#if defined(EXPERIMENT_OS_HUM)
#define EXP_OS_HUM EXPERIMENT_OS_HUM
#endif
#if defined(EXPERIMENT_IIR_FILTER)
#define EXP_IIR EXPERIMENT_IIR_FILTER
#endif
#if defined(EXPERIMENT_HEATER_TEMP_C)
#define EXP_HEATER_TEMP_C EXPERIMENT_HEATER_TEMP_C
#endif
#if defined(EXPERIMENT_HEATER_DUR_MS)
#define EXP_HEATER_DUR_MS EXPERIMENT_HEATER_DUR_MS
#endif
#if defined(EXPERIMENT_REPORT_INTERVAL_MS)
#define EXP_REPORT_INTERVAL_MS EXPERIMENT_REPORT_INTERVAL_MS
#endif
#if defined(EXPERIMENT_WINDOW_MS)
#define EXP_METRICS_WINDOW_MS EXPERIMENT_WINDOW_MS
#endif

/* ------------------------------------------------------------------ */
/* Fallbacks: only compiled when the generated macro disappears.       */
/* Pins/intervals mirror main/Kconfig.projbuild; the BME680 profile    */
/* has no Kconfig mirror because it is not a build knob -- the         */
/* literals are the experiment values from experiment.yaml.            */
/* ------------------------------------------------------------------ */

#ifndef EXP_SAMPLE_INTERVAL_MS
#ifdef CONFIG_ENV_FALLBACK_SAMPLE_INTERVAL_MS
#define EXP_SAMPLE_INTERVAL_MS CONFIG_ENV_FALLBACK_SAMPLE_INTERVAL_MS
#else
#define EXP_SAMPLE_INTERVAL_MS 60000
#endif
#endif
#ifndef EXP_REPORT_INTERVAL_MS
#ifdef CONFIG_ENV_FALLBACK_REPORT_INTERVAL_MS
#define EXP_REPORT_INTERVAL_MS CONFIG_ENV_FALLBACK_REPORT_INTERVAL_MS
#else
#define EXP_REPORT_INTERVAL_MS 60000
#endif
#endif
#ifndef EXP_WARMUP_SAMPLES
#ifdef CONFIG_ENV_FALLBACK_WARMUP_SAMPLES
#define EXP_WARMUP_SAMPLES CONFIG_ENV_FALLBACK_WARMUP_SAMPLES
#else
#define EXP_WARMUP_SAMPLES 3
#endif
#endif
#ifndef EXP_I2C_SDA_GPIO
#ifdef CONFIG_ENV_FALLBACK_I2C_SDA
#define EXP_I2C_SDA_GPIO CONFIG_ENV_FALLBACK_I2C_SDA
#else
#define EXP_I2C_SDA_GPIO 10
#endif
#endif
#ifndef EXP_I2C_SCL_GPIO
#ifdef CONFIG_ENV_FALLBACK_I2C_SCL
#define EXP_I2C_SCL_GPIO CONFIG_ENV_FALLBACK_I2C_SCL
#else
#define EXP_I2C_SCL_GPIO 9
#endif
#endif
#ifndef EXP_I2C_HZ
#ifdef CONFIG_ENV_FALLBACK_I2C_HZ
#define EXP_I2C_HZ CONFIG_ENV_FALLBACK_I2C_HZ
#else
#define EXP_I2C_HZ 100000
#endif
#endif
#ifndef EXP_I2C_ADDR
#ifdef CONFIG_ENV_FALLBACK_I2C_ADDR
#define EXP_I2C_ADDR CONFIG_ENV_FALLBACK_I2C_ADDR
#else
#define EXP_I2C_ADDR 0x76
#endif
#endif
#ifndef EXP_GAS_INTERVAL_MS
#define EXP_GAS_INTERVAL_MS EXP_SAMPLE_INTERVAL_MS
#endif
#ifndef EXP_OS_TEMP
#define EXP_OS_TEMP 8
#endif
#ifndef EXP_OS_PRES
#define EXP_OS_PRES 4
#endif
#ifndef EXP_OS_HUM
#define EXP_OS_HUM 4
#endif
#ifndef EXP_IIR
#define EXP_IIR 3
#endif
#ifndef EXP_HEATER_TEMP_C
#define EXP_HEATER_TEMP_C 320
#endif
#ifndef EXP_HEATER_DUR_MS
#define EXP_HEATER_DUR_MS 150
#endif
#ifndef EXP_METRICS_WINDOW_MS
#define EXP_METRICS_WINDOW_MS 600000
#endif

/* ------------------------------------------------------------------ */
/* Compile-time experiment contract                                    */
/* ------------------------------------------------------------------ */
/* Verified by tests/host/test_experiment_contract.c as well, so a drifted
 * experiment.yaml fails the host test suite before it can waste a metering run. */

#if EXP_OS_TEMP != 8 || EXP_OS_PRES != 4 || EXP_OS_HUM != 4
#error "experiment drift: BME680 oversampling must stay x8 / x4 / x4"
#endif
#if EXP_IIR != 3
#error "experiment drift: BME680 IIR filter must stay at coefficient 3"
#endif
#if EXP_HEATER_TEMP_C != 320 || EXP_HEATER_DUR_MS != 150
#error "experiment drift: gas heater profile must stay 320 degC / 150 ms"
#endif
#if EXP_GAS_INTERVAL_MS > EXP_SAMPLE_INTERVAL_MS
#error "gas must be measured on every sample (gas interval must not exceed the sample interval)"
#endif
#if EXP_WARMUP_SAMPLES != 3
#error "experiment drift: exactly 3 warm-up samples must be discarded"
#endif
#if EXP_I2C_ADDR != 0x76
#error "experiment drift: Grove BME680 is strapped to 0x76"
#endif
#if EXP_I2C_HZ != 100000
#error "experiment drift: I2C clock must stay at 100 kHz"
#endif
#if EXP_SAMPLE_INTERVAL_MS != 60000
#error "experiment drift: sampling period must stay 60 s"
#endif
#if EXP_REPORT_INTERVAL_MS != EXP_SAMPLE_INTERVAL_MS
#error "one report per sample: the report period must equal the sample period"
#endif
#if EXP_SAMPLE_INTERVAL_MS < 1000
#error "sample period too short for a forced-mode conversion (~0.2 s with the 320C/150ms heater)"
#endif

/** @brief One sample in ZCL units (same layout as zigbee_env_values_t). */
typedef struct {
    int16_t temperature_centi;    /*!< 0.01 degC   (ZCL 0x0402 MeasuredValue) */
    uint16_t humidity_centi;      /*!< 0.01 %RH    (ZCL 0x0405 MeasuredValue) */
    int16_t pressure_deci_kpa;    /*!< 0.1 kPa     (ZCL 0x0403 MeasuredValue) */
    uint32_t gas_ohms;            /*!< Ohm         (custom cluster 0xFC00 attr 0x0000) */
    bool gas_valid;               /*!< BME680 gas measurement valid flag (0xFC00 attr 0x0001) */
} experiment_sample_t;

/**
 * @brief Called exactly once per accepted sample, from the sensor task.
 * @note  Runs in the sensor task context; it must not block for long (the Zigbee
 *        report path only queues commands, so this is cheap).
 */
typedef void (*experiment_sample_cb_t)(const experiment_sample_t *sample);

/**
 * @brief Create the sensor task.
 *
 * The task initialises the BME680 (retrying every interval if the sensor is not
 * found), discards the first EXP_WARMUP_SAMPLES samples, then samples and calls
 * @p on_sample once per EXP_SAMPLE_INTERVAL_MS, paced on absolute deadlines so the
 * cadence does not drift with conversion time.
 *
 * @param[in] on_sample  publish sink; must not be NULL
 * @return ESP_OK when the task was created
 */
esp_err_t experiment_sensor_start(experiment_sample_cb_t on_sample);

/** @brief Number of samples discarded after power-on (EXP_WARMUP_SAMPLES). */
uint32_t experiment_sensor_warmup_samples(void);

/** @brief Effective sample period in ms (EXP_SAMPLE_INTERVAL_MS). */
uint32_t experiment_sensor_interval_ms(void);

#ifdef __cplusplus
}
#endif