/*
 * SPDX-License-Identifier: MIT
 *
 * Zigbee environment-sensor device model.
 *
 * Model (identical for ZB0 and ZB1 -- the device model is a controlled variable):
 *   endpoint 10, HA Temperature Sensor device id, profile 0x0104
 *     server 0x0000 Basic           (manufacturer/model/date/sw build)
 *     server 0x0003 Identify
 *     server 0x0402 Temperature Measurement  (int16, 0.01 degC)
 *     server 0x0405 Relative Humidity        (uint16, 0.01 %RH)
 *     server 0x0403 Pressure Measurement     (int16, 0.1 kPa)
 *     server 0xFC00 manufacturer specific:
 *       attr 0x0000 gas_ohms  (uint32, Ohm)
 *       attr 0x0001 gas_valid (bool)
 *
 * Origin of the model layout: Temperature_Humidity_HA/components/interface/
 * zigbee_env (MIT). The report path was rewritten: the reference reported on
 * "value changed by more than X" as well as every 60 s, which makes the radio
 * airtime of a run depend on sensor noise. Here every sample produces exactly one
 * report per attribute, with the coordinator addressed explicitly.
 */

#pragma once

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define ZIGBEE_ENV_ENDPOINT_ID       (10)
#define ZIGBEE_ENV_CUSTOM_CLUSTER_ID (0xFC00)
#define ZIGBEE_ENV_ATTR_GAS_OHMS_ID  (0x0000)
#define ZIGBEE_ENV_ATTR_GAS_VALID_ID (0x0001)

/** @brief One sample in ZCL units, as written to the attributes and reported. */
typedef struct {
    int16_t temperature_centi;  /*!< 0.01 degC */
    uint16_t humidity_centi;    /*!< 0.01 %RH */
    int16_t pressure_deci_kpa;  /*!< 0.1 kPa */
    uint32_t gas_ohms;          /*!< Ohm */
    bool gas_valid;             /*!< BME680 GASM_VALID flag */
} zigbee_env_values_t;

/**
 * @brief Create and register the endpoint/cluster model.
 *
 * @note Must be called before esp_zb_start(), or with the Zigbee lock held.
 */
esp_err_t zigbee_env_device_create(void);

/**
 * @brief Write the four measurement attributes and report each of them once.
 *
 * One call per sample, one report command per attribute, no delta/change logic:
 * the report stream therefore has exactly one sample per report set, which is the
 * controlled variable of the experiment.
 *
 * Reports are sent to the coordinator with an explicit address (short 0x0000,
 * destination endpoint 1, ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT) instead of "send
 * to whatever is bound": a sleepy end device can miss the window in which Z2M/ZHA
 * installs its binding entries, and then every bound report would be dropped
 * silently (zero reports during the whole metering run).
 *
 * @note Acquires the Zigbee lock internally; call from a non-stack task.
 * @param[in] values  sample to publish; must not be NULL
 * @return ESP_OK only if all four attribute writes and all four report requests
 *         were accepted (a partial publish is reported as an error).
 */
esp_err_t zigbee_env_publish(const zigbee_env_values_t *values);

#ifdef __cplusplus
}
#endif