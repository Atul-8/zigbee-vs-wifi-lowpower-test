/*
 * Minimal ESP-IDF esp_err.h stand-in for host-only tests.
 *
 * tests/host/test_experiment_contract.c compiles the REAL
 * main/experiment_sensor.h (which only needs esp_err_t for its API
 * declarations). Keep this stub as small as possible: every symbol added here is
 * a symbol the host test no longer proves is available from ESP-IDF.
 */

#pragma once

typedef int esp_err_t;

#define ESP_OK 0
#define ESP_FAIL -1
#define ESP_ERR_INVALID_ARG 0x102
#define ESP_ERR_INVALID_STATE 0x103
#define ESP_ERR_TIMEOUT 0x107
#define ESP_ERR_NO_MEM 0x101