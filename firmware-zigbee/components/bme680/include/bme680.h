/*
 * SPDX-License-Identifier: MIT
 *
 * BME680 front-end: Bosch BME68x SensorAPI (vendor/, BSD-3-Clause) wired to the
 * ESP-IDF i2c_master driver.
 *
 * The adaptation layer stays deliberately configuration-driven: the oversampling
 * profile, IIR filter and gas-heater profile are passed in by the caller
 * (main/experiment_sensor.c, which reads them from the generated
 * experiment_config.h). Nothing in this component hard-codes experiment numbers,
 * so the measured profile can be audited in exactly one place.
 *
 * Two deliberate differences to the reference project's adapter
 * (Temperature_Humidity_HA/components/core/bme680/bme680.c), both of them bug
 * fixes; see README.md "Reference-project audit":
 *   1. the forced-mode conversion is awaited (the vendor API does not block), and
 *      BME68X_W_NO_NEW_DATA is treated as "keep polling" instead of a failure;
 *   2. the I2C bus speed from the caller (EXP_I2C_HZ) is actually applied.
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "driver/i2c_master.h"
#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/** @brief I2C wiring for the sensor. */
typedef struct {
    i2c_port_num_t port;      /*!< I2C master port (0) */
    gpio_num_t sda_gpio;      /*!< SDA pin */
    gpio_num_t scl_gpio;      /*!< SCL pin */
    uint32_t scl_speed_hz;    /*!< I2C clock, applied to the device handle */
    uint8_t address;          /*!< 7-bit address (0x76 for the Grove BME680) */
} bme680_bus_config_t;

/** @brief Measurement profile. Bosch BME68X_* enum values, not multipliers. */
typedef struct {
    uint8_t os_temp;     /*!< BME68X_OS_* temperature oversampling */
    uint8_t os_pres;     /*!< BME68X_OS_* pressure oversampling */
    uint8_t os_hum;      /*!< BME68X_OS_* humidity oversampling */
    uint8_t iir_filter;  /*!< BME68X_FILTER_SIZE_* */
    uint16_t heater_temp_c; /*!< gas heater target temperature, degC */
    uint16_t heater_dur_ms; /*!< gas heater duration, ms */
} bme680_profile_t;

/**
 * @brief Fill @p profile from human-readable experiment values.
 *
 * Keeps the Bosch enums inside this component: the application layer passes
 * `8, 4, 4, 3, 320, 150` straight from the generated experiment_config.h and gets
 * ESP_ERR_INVALID_ARG if a value has no Bosch equivalent.
 *
 * @param[out] profile     target, must not be NULL
 * @param[in]  os_temp_x   temperature oversampling multiplier (1/2/4/8/16)
 * @param[in]  os_pres_x   pressure oversampling multiplier (1/2/4/8/16)
 * @param[in]  os_hum_x    humidity oversampling multiplier (1/2/4/8/16)
 * @param[in]  iir_coeff   IIR filter coefficient (0/1/3/7/15/31/63/127)
 * @param[in]  heater_temp_c gas heater target temperature, degC
 * @param[in]  heater_dur_ms gas heater duration, ms
 */
esp_err_t bme680_profile_from_values(bme680_profile_t *profile, uint8_t os_temp_x, uint8_t os_pres_x,
                                     uint8_t os_hum_x, uint8_t iir_coeff, uint16_t heater_temp_c,
                                     uint16_t heater_dur_ms);

/** @brief One compensated forced-mode sample (BME68X_USE_FPU => floats). */
typedef struct {
    float temperature_c;      /*!< degC */
    float humidity_pct;       /*!< %RH */
    float pressure_pa;        /*!< Pa */
    float gas_resistance_ohm; /*!< Ohm, 0 when the heater was not stable/invalid */
    bool gas_valid;           /*!< BME68X_GASM_VALID_MSK of the data status byte */
} bme680_sample_t;

/**
 * @brief Create the I2C bus, probe and initialise the sensor, apply @p profile.
 *
 * If @p profile leaves the oversampling at BME68X_OS_NONE the sensor is still
 * configured (calibration is read either way), but the caller's profile is what
 * ends up in the chip. Idempotent: returns ESP_OK immediately when already up.
 *
 * @param[in] bus      wiring/address; must not be NULL
 * @param[in] profile  oversampling/filter/heater profile; must not be NULL
 * @param[out] error   on failure the bus and device handles are released, so a
 *                     later retry starts from a clean state
 */
esp_err_t bme680_init(const bme680_bus_config_t *bus, const bme680_profile_t *profile);

/** @brief True once bme680_init() succeeded and the sensor is still usable. */
bool bme680_is_ready(void);

/**
 * @brief Run one forced-mode T/P/H + gas measurement and wait for the result.
 *
 * The gas heater always fires (this experiment measures gas on every sample).
 * Blocks for the computed conversion time plus heater duration (~0.2 s at the
 * experiment profile), then polls until the new-data bit is set.
 *
 * @param[out] sample  filled on success; must not be NULL
 * @return ESP_OK, ESP_ERR_INVALID_STATE (not initialised), ESP_ERR_TIMEOUT (no new
 *         data within the poll budget), ESP_FAIL (I2C/compensation error).
 */
esp_err_t bme680_read_forced(bme680_sample_t *sample);

/**
 * @brief One-shot diagnostic dump of the raw data registers and key calibration
 *        coefficients (debug builds only; ignores CONFIG_LOG_* so it can be used
 *        from a debug overlay).
 */
esp_err_t bme680_debug_dump(void);

#ifdef __cplusplus
}
#endif