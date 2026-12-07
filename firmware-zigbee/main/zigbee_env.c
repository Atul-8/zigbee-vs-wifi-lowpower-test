/*
 * SPDX-License-Identifier: MIT
 *
 * Zigbee env-sensor device model + one-report-per-sample publisher.
 *
 * Adapted from Temperature_Humidity_HA/components/interface/zigbee_env
 * (MIT, "Copyright (c) 2026 Temperature_Humidity_HA contributors").
 * Kept: endpoint 10 layout, cluster ids, ZCL unit conventions, explicit
 * coordinator addressing (0x0000 / EP1, 16-bit + endpoint-present mode).
 * Changed: no change-triggered reports, no last-value carry-over, no gas>0 guard,
 * no Wi-Fi/MQTT/console hooks.
 */

#include "zigbee_env.h"

#include <string.h>

#include "esp_check.h"
#include "esp_log.h"
#include "esp_zigbee.h"
#include "esp_zigbee_attribute.h"
#include "esp_zigbee_cluster.h"
#include "esp_zigbee_core.h"
#include "esp_zigbee_endpoint.h"
#include "ha/esp_zigbee_ha_standard.h"
#include "freertos/FreeRTOS.h"
#include "zcl/esp_zigbee_zcl_command.h"
#include "zcl/esp_zigbee_zcl_common.h"
#include "zcl/esp_zigbee_zcl_core.h"

static const char *TAG = "zigbee_env";

/* ZCL character strings: first byte is the length. These strings are part of the
 * device model, so they must be byte-identical across ZB0/ZB1 (and must match the
 * ESPHome side, which uses the same manufacturer/model names).
 *   "Seeed Studio" = 12 = 0x0C, "XIAO-C5 ENV" = 11 = 0x0B,
 *   "20261207" = 8 = 0x08, "1.0.0" = 5 = 0x05. */
#define MANUFACTURER_NAME "\x0C" "Seeed Studio"
#define MODEL_IDENTIFIER  "\x0B" "XIAO-C5 ENV"
#define DATE_CODE         "\x08" "20261207"
#define SW_BUILD_ID       "\x05" "1.0.0"

/* Coordinator addressing used for every report. */
#define COORDINATOR_SHORT_ADDR (0x0000)
#define COORDINATOR_ENDPOINT   (1)

static esp_err_t add_basic_clusters(esp_zb_cluster_list_t *clusters)
{
    esp_zb_basic_cluster_cfg_t basic_cfg = {
        .zcl_version = ESP_ZB_ZCL_BASIC_ZCL_VERSION_DEFAULT_VALUE,
        .power_source = ESP_ZB_ZCL_BASIC_POWER_SOURCE_MAINS_SINGLE_PHASE,
    };
    esp_zb_attribute_list_t *basic = esp_zb_basic_cluster_create(&basic_cfg);
    ESP_RETURN_ON_FALSE(basic, ESP_ERR_NO_MEM, TAG, "basic cluster create failed");

    static const uint8_t app_version = 1;
    static const uint8_t stack_version = 2;
    static const uint8_t hw_version = 1;
    ESP_RETURN_ON_ERROR(esp_zb_basic_cluster_add_attr(basic, ESP_ZB_ZCL_ATTR_BASIC_APPLICATION_VERSION_ID,
                                                      (void *)&app_version),
                        TAG, "application version");
    ESP_RETURN_ON_ERROR(esp_zb_basic_cluster_add_attr(basic, ESP_ZB_ZCL_ATTR_BASIC_STACK_VERSION_ID,
                                                      (void *)&stack_version),
                        TAG, "stack version");
    ESP_RETURN_ON_ERROR(esp_zb_basic_cluster_add_attr(basic, ESP_ZB_ZCL_ATTR_BASIC_HW_VERSION_ID, (void *)&hw_version),
                        TAG, "hw version");
    ESP_RETURN_ON_ERROR(esp_zb_basic_cluster_add_attr(basic, ESP_ZB_ZCL_ATTR_BASIC_MANUFACTURER_NAME_ID,
                                                      (void *)MANUFACTURER_NAME),
                        TAG, "manufacturer name");
    ESP_RETURN_ON_ERROR(
        esp_zb_basic_cluster_add_attr(basic, ESP_ZB_ZCL_ATTR_BASIC_MODEL_IDENTIFIER_ID, (void *)MODEL_IDENTIFIER), TAG,
        "model id");
    ESP_RETURN_ON_ERROR(esp_zb_basic_cluster_add_attr(basic, ESP_ZB_ZCL_ATTR_BASIC_DATE_CODE_ID, (void *)DATE_CODE), TAG,
                        "date code");
    ESP_RETURN_ON_ERROR(esp_zb_basic_cluster_add_attr(basic, ESP_ZB_ZCL_ATTR_BASIC_SW_BUILD_ID, (void *)SW_BUILD_ID), TAG,
                        "sw build id");
    ESP_RETURN_ON_ERROR(esp_zb_cluster_list_add_basic_cluster(clusters, basic, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE), TAG,
                        "add basic");

    esp_zb_identify_cluster_cfg_t identify_cfg = {.identify_time = 0};
    esp_zb_attribute_list_t *identify = esp_zb_identify_cluster_create(&identify_cfg);
    ESP_RETURN_ON_FALSE(identify, ESP_ERR_NO_MEM, TAG, "identify cluster create failed");
    ESP_RETURN_ON_ERROR(esp_zb_cluster_list_add_identify_cluster(clusters, identify, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE),
                        TAG, "add identify");
    return ESP_OK;
}

static esp_err_t add_measurement_clusters(esp_zb_cluster_list_t *clusters)
{
    esp_zb_temperature_meas_cluster_cfg_t temp_cfg = {
        .measured_value = (int16_t)0x8000, /* 0x8000 = invalid in 0x0402 */
        .min_value = -2000, /* -20.00 degC */
        .max_value = 6000,  /*  60.00 degC */
    };
    esp_zb_attribute_list_t *temp = esp_zb_temperature_meas_cluster_create(&temp_cfg);
    ESP_RETURN_ON_FALSE(temp, ESP_ERR_NO_MEM, TAG, "temperature cluster create failed");
    ESP_RETURN_ON_ERROR(esp_zb_cluster_list_add_temperature_meas_cluster(clusters, temp, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE),
                        TAG, "add temperature");

    esp_zb_humidity_meas_cluster_cfg_t hum_cfg = {
        .measured_value = 0xFFFF, /* 0xFFFF = invalid in 0x0405 */
        .min_value = 0,
        .max_value = 10000,
    };
    esp_zb_attribute_list_t *hum = esp_zb_humidity_meas_cluster_create(&hum_cfg);
    ESP_RETURN_ON_FALSE(hum, ESP_ERR_NO_MEM, TAG, "humidity cluster create failed");
    ESP_RETURN_ON_ERROR(esp_zb_cluster_list_add_humidity_meas_cluster(clusters, hum, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE),
                        TAG, "add humidity");

    /* ZCL pressure unit = 0.1 kPa (= 1 hPa); 300..1100 covers 300..1100 hPa. */
    esp_zb_pressure_meas_cluster_cfg_t pres_cfg = {
        .measured_value = 0x8000, /* 0x8000 = invalid in 0x0403 */
        .min_measured_value = 300,
        .max_measured_value = 1100,
    };
    esp_zb_attribute_list_t *pres = esp_zb_pressure_meas_cluster_create(&pres_cfg);
    ESP_RETURN_ON_FALSE(pres, ESP_ERR_NO_MEM, TAG, "pressure cluster create failed");
    ESP_RETURN_ON_ERROR(esp_zb_cluster_list_add_pressure_meas_cluster(clusters, pres, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE),
                        TAG, "add pressure");
    return ESP_OK;
}

esp_err_t zigbee_env_device_create(void)
{
    esp_zb_ep_list_t *ep_list = esp_zb_ep_list_create();
    esp_zb_cluster_list_t *clusters = esp_zb_zcl_cluster_list_create();
    ESP_RETURN_ON_FALSE(ep_list && clusters, ESP_ERR_NO_MEM, TAG, "endpoint/cluster list create failed");

    ESP_RETURN_ON_ERROR(add_basic_clusters(clusters), TAG, "basic clusters");
    ESP_RETURN_ON_ERROR(add_measurement_clusters(clusters), TAG, "measurement clusters");

    esp_zb_endpoint_config_t ep_cfg = {
        .endpoint = ZIGBEE_ENV_ENDPOINT_ID,
        .app_profile_id = ESP_ZB_AF_HA_PROFILE_ID,
        .app_device_id = ESP_ZB_HA_TEMPERATURE_SENSOR_DEVICE_ID,
        .app_device_version = 0,
    };
    ESP_RETURN_ON_ERROR(esp_zb_ep_list_add_ep(ep_list, clusters, ep_cfg), TAG, "add endpoint");
    ESP_RETURN_ON_ERROR(esp_zb_device_register(ep_list), TAG, "register device");
    ESP_LOGD(TAG, "device model registered on endpoint %d", ZIGBEE_ENV_ENDPOINT_ID);
    return ESP_OK;
}

static esp_err_t write_attr(uint16_t cluster_id, uint16_t attr_id, const void *value)
{
    return esp_zb_zcl_set_attribute_val(ZIGBEE_ENV_ENDPOINT_ID, cluster_id, ESP_ZB_ZCL_CLUSTER_SERVER_ROLE, attr_id,
                                        (void *)value, false);
}

static esp_err_t report_attr(uint16_t cluster_id, uint16_t attr_id)
{
    esp_zb_zcl_report_attr_cmd_t cmd = {
        .zcl_basic_cmd =
            {
                .dst_addr_u.addr_short = COORDINATOR_SHORT_ADDR,
                .dst_endpoint = COORDINATOR_ENDPOINT,
                .src_endpoint = ZIGBEE_ENV_ENDPOINT_ID,
            },
        .address_mode = ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT,
        .clusterID = cluster_id,
        .direction = ESP_ZB_ZCL_CMD_DIRECTION_TO_CLI,
        .dis_default_resp = 1,
        .manuf_code = ESP_ZB_ZCL_ATTR_NON_MANUFACTURER_SPECIFIC,
        .attributeID = attr_id,
    };
    esp_err_t err = esp_zb_zcl_report_attr_cmd_req(&cmd);
    if (err != ESP_OK) {
        /* A dropped report is what makes the entity go stale on the coordinator,
         * so it must be visible even at the default log level of a debug build. */
        ESP_LOGW(TAG, "report 0x%04x/0x%04x -> 0x0000/EP1 failed: %s", cluster_id, attr_id, esp_err_to_name(err));
    }
    return err;
}

esp_err_t zigbee_env_publish(const zigbee_env_values_t *values)
{
    ESP_RETURN_ON_FALSE(values != NULL, ESP_ERR_INVALID_ARG, TAG, "values is NULL");
    ESP_RETURN_ON_FALSE(esp_zb_lock_acquire(pdMS_TO_TICKS(2000)), ESP_ERR_TIMEOUT, TAG, "zigbee lock timeout");

    esp_err_t ret = ESP_OK;

    /* One attribute + one report per quantity. The order is fixed and every entry
     * is attempted exactly once: a failed report is logged and makes the call
     * return an error, it is NOT retried here (a retry would break the "one report
     * per sample" invariant the metering depends on). */
    const struct {
        uint16_t cluster_id;
        uint16_t attr_id;
        const void *value;
    } items[] = {
        {ESP_ZB_ZCL_CLUSTER_ID_TEMP_MEASUREMENT, ESP_ZB_ZCL_ATTR_TEMP_MEASUREMENT_VALUE_ID, &values->temperature_centi},
        {ESP_ZB_ZCL_CLUSTER_ID_REL_HUMIDITY_MEASUREMENT, ESP_ZB_ZCL_ATTR_REL_HUMIDITY_MEASUREMENT_VALUE_ID,
         &values->humidity_centi},
        {ESP_ZB_ZCL_CLUSTER_ID_PRESSURE_MEASUREMENT, ESP_ZB_ZCL_ATTR_PRESSURE_MEASUREMENT_VALUE_ID,
         &values->pressure_deci_kpa},
    };

    for (size_t i = 0; i < sizeof(items) / sizeof(items[0]); i++) {
        esp_err_t err = write_attr(items[i].cluster_id, items[i].attr_id, items[i].value);
        if (err != ESP_OK) {
            ESP_LOGW(TAG, "set attr 0x%04x/0x%04x failed: %s", items[i].cluster_id, items[i].attr_id,
                     esp_err_to_name(err));
            ret = err;
            continue;
        }
        err = report_attr(items[i].cluster_id, items[i].attr_id);
        if (err != ESP_OK) {
            ret = err;
        }
    }

    esp_zb_lock_release();
    return ret;
}