/*
 * SPDX-License-Identifier: MIT
 *
 * BME680 adapter: Bosch BME68x SensorAPI (vendor/) on top of the ESP-IDF
 * i2c_master driver.
 *
 * Differences to the reference project's adapter are intentional bug fixes:
 *   - the forced-mode conversion time is awaited before polling (the vendor
 *     bme68x_set_op_mode() only writes the mode registers, it does not block);
 *   - BME68X_W_NO_NEW_DATA is a warning (positive value), not an error, so the
 *     poll loop keeps waiting instead of failing the whole sample;
 *   - the caller's I2C clock is applied to the device handle;
 *   - the heater profile is programmed once at init (persistent registers), so a
 *     sample costs only the measurement, not five extra I2C writes.
 */

#include "bme680.h"

#include <string.h>

#include "bme68x.h"
#include "esp_check.h"
#include "esp_log.h"
#include "esp_rom_sys.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "bme680";

/* bme68x_defs.h defines BME68X_USE_FPU, which turns the data fields into floats.
 * Guard the assumption so a vendor re-drop cannot silently break the unit mapping
 * (the ZCL conversion expects degC / %RH / Pa / Ohm). */
_Static_assert(sizeof(((struct bme68x_data *)0)->temperature) == sizeof(float),
               "BME68x data fields must be float (BME68X_USE_FPU)");

#define BME680_I2C_TIMEOUT_MS   (100)
#define BME680_WRITE_BUF_SIZE   (32)
#define BME680_POLL_INTERVAL_MS (10)
#define BME680_POLL_MAX_TRIES   (100) /* 1 s budget after the expected conversion time */
#define BME680_WAIT_MARGIN_MS   (10)

static i2c_master_bus_handle_t s_bus;
static i2c_master_dev_handle_t s_dev;
static struct bme68x_dev s_sensor;
static struct bme68x_conf s_conf;
static bme680_profile_t s_profile;
static bool s_ready;

/* ------------------------------------------------------------------ */
/* Bosch transport callbacks                                           */
/* ------------------------------------------------------------------ */

static int8_t bme68x_i2c_read(uint8_t reg_addr, uint8_t *reg_data, uint32_t len, void *intf_ptr)
{
    i2c_master_dev_handle_t dev = *(i2c_master_dev_handle_t *)intf_ptr;
    esp_err_t err = i2c_master_transmit_receive(dev, &reg_addr, 1, reg_data, len, BME680_I2C_TIMEOUT_MS);
    return (err == ESP_OK) ? BME68X_OK : BME68X_E_COM_FAIL;
}

static int8_t bme68x_i2c_write(uint8_t reg_addr, const uint8_t *reg_data, uint32_t len, void *intf_ptr)
{
    i2c_master_dev_handle_t dev = *(i2c_master_dev_handle_t *)intf_ptr;

    if (len + 1 > BME680_WRITE_BUF_SIZE) {
        return BME68X_E_COM_FAIL;
    }
    uint8_t buf[BME680_WRITE_BUF_SIZE];
    buf[0] = reg_addr;
    if (len) {
        memcpy(&buf[1], reg_data, len);
    }
    esp_err_t err = i2c_master_transmit(dev, buf, len + 1, BME680_I2C_TIMEOUT_MS);
    return (err == ESP_OK) ? BME68X_OK : BME68X_E_COM_FAIL;
}

static void bme68x_delay_us(uint32_t period_us, void *intf_ptr)
{
    (void)intf_ptr;
    /* Never spin for long periods: the vendor library uses this hook for the
     * 10 ms poll/power-mode delays too, and spinning would keep the CPU out of
     * light sleep for the whole conversion time. */
    if (period_us >= 2000) {
        vTaskDelay(pdMS_TO_TICKS((period_us + 999) / 1000));
    } else {
        esp_rom_delay_us(period_us);
    }
}

/* ------------------------------------------------------------------ */
/* Profile mapping                                                     */
/* ------------------------------------------------------------------ */

/* experiment_config.h expresses oversampling as a multiplier ("8" = x8), the
 * Bosch API as an enum (BME68X_OS_8X). Map explicitly instead of relying on
 * numeric equality, which only holds by coincidence. */
static bool os_multiplier_to_code(uint8_t multiplier, uint8_t *code)
{
    switch (multiplier) {
    case 1:
        *code = BME68X_OS_1X;
        return true;
    case 2:
        *code = BME68X_OS_2X;
        return true;
    case 4:
        *code = BME68X_OS_4X;
        return true;
    case 8:
        *code = BME68X_OS_8X;
        return true;
    case 16:
        *code = BME68X_OS_16X;
        return true;
    default:
        return false;
    }
}

static bool iir_coefficient_to_code(uint8_t coefficient, uint8_t *code)
{
    switch (coefficient) {
    case 0:
        *code = BME68X_FILTER_OFF;
        return true;
    case 1:
        *code = BME68X_FILTER_SIZE_1;
        return true;
    case 3:
        *code = BME68X_FILTER_SIZE_3;
        return true;
    case 7:
        *code = BME68X_FILTER_SIZE_7;
        return true;
    case 15:
        *code = BME68X_FILTER_SIZE_15;
        return true;
    case 31:
        *code = BME68X_FILTER_SIZE_31;
        return true;
    case 63:
        *code = BME68X_FILTER_SIZE_63;
        return true;
    case 127:
        *code = BME68X_FILTER_SIZE_127;
        return true;
    default:
        return false;
    }
}

esp_err_t bme680_profile_from_values(bme680_profile_t *profile, uint8_t os_temp_x, uint8_t os_pres_x,
                                     uint8_t os_hum_x, uint8_t iir_coeff, uint16_t heater_temp_c,
                                     uint16_t heater_dur_ms)
{
    ESP_RETURN_ON_FALSE(profile != NULL, ESP_ERR_INVALID_ARG, TAG, "profile is NULL");
    if (!os_multiplier_to_code(os_temp_x, &profile->os_temp) ||
        !os_multiplier_to_code(os_pres_x, &profile->os_pres) ||
        !os_multiplier_to_code(os_hum_x, &profile->os_hum) ||
        !iir_coefficient_to_code(iir_coeff, &profile->iir_filter)) {
        return ESP_ERR_INVALID_ARG;
    }
    profile->heater_temp_c = heater_temp_c;
    profile->heater_dur_ms = heater_dur_ms;
    return ESP_OK;
}

/* ------------------------------------------------------------------ */
/* Init / configuration                                                */
/* ------------------------------------------------------------------ */

static esp_err_t bme680_configure(const bme680_profile_t *profile)
{
    ESP_RETURN_ON_FALSE(bme68x_get_conf(&s_conf, &s_sensor) == BME68X_OK, ESP_FAIL, TAG, "get_conf failed");

    s_conf.os_hum = profile->os_hum;
    s_conf.os_temp = profile->os_temp;
    s_conf.os_pres = profile->os_pres;
    s_conf.filter = profile->iir_filter;
    s_conf.odr = BME68X_ODR_NONE; /* mandatory in forced mode */
    ESP_RETURN_ON_FALSE(bme68x_set_conf(&s_conf, &s_sensor) == BME68X_OK, ESP_FAIL, TAG, "set_conf failed");

    /* Heater profile is written once; RES_HEAT0/GAS_WAIT0 stay programmed across
     * forced-mode measurements. Gas is measured on every sample in this
     * experiment, so the heater is always enabled. */
    struct bme68x_heatr_conf heatr = {
        .enable = BME68X_ENABLE,
        .heatr_temp = profile->heater_temp_c,
        .heatr_dur = profile->heater_dur_ms,
    };
    ESP_RETURN_ON_FALSE(bme68x_set_heatr_conf(BME68X_FORCED_MODE, &heatr, &s_sensor) == BME68X_OK, ESP_FAIL, TAG,
                        "set_heatr_conf failed");

    ESP_LOGD(TAG, "profile: os_temp=%u os_pres=%u os_hum=%u iir=%u heater=%uC/%ums", profile->os_temp,
             profile->os_pres, profile->os_hum, profile->iir_filter, profile->heater_temp_c, profile->heater_dur_ms);
    return ESP_OK;
}

static void bme680_release(void)
{
    if (s_dev) {
        i2c_master_bus_rm_device(s_dev);
        s_dev = NULL;
    }
    if (s_bus) {
        i2c_del_master_bus(s_bus);
        s_bus = NULL;
    }
    s_ready = false;
}

static esp_err_t bme680_add_device(const bme680_bus_config_t *bus, uint8_t address)
{
    i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = address,
        .scl_speed_hz = bus->scl_speed_hz,
    };
    ESP_RETURN_ON_ERROR(i2c_master_bus_add_device(s_bus, &dev_cfg, &s_dev), TAG, "add device 0x%02x failed", address);

    memset(&s_sensor, 0, sizeof(s_sensor));
    s_sensor.intf = BME68X_I2C_INTF;
    s_sensor.intf_ptr = &s_dev;
    s_sensor.read = bme68x_i2c_read;
    s_sensor.write = bme68x_i2c_write;
    s_sensor.delay_us = bme68x_delay_us;
    s_sensor.amb_temp = 25; /* only used for the gas resistance compensation */

    if (bme68x_init(&s_sensor) != BME68X_OK) {
        ESP_LOGE(TAG, "bme68x_init failed at 0x%02x", address);
        return ESP_ERR_NOT_FOUND;
    }
    ESP_LOGD(TAG, "chip id 0x%02x at 0x%02x (variant %lu)", s_sensor.chip_id, address,
             (unsigned long)s_sensor.variant_id);
    return ESP_OK;
}

esp_err_t bme680_init(const bme680_bus_config_t *bus, const bme680_profile_t *profile)
{
    if (s_ready) {
        return ESP_OK;
    }
    ESP_RETURN_ON_FALSE(bus != NULL && profile != NULL, ESP_ERR_INVALID_ARG, TAG, "bus/profile is NULL");

    /* A previous failed attempt must not leak the bus: i2c_new_master_bus() refuses
     * to re-create an existing port. */
    bme680_release();

    i2c_master_bus_config_t cfg = {
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .i2c_port = bus->port,
        .sda_io_num = bus->sda_gpio,
        .scl_io_num = bus->scl_gpio,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    ESP_RETURN_ON_ERROR(i2c_new_master_bus(&cfg, &s_bus), TAG, "i2c bus init failed");

    esp_err_t err = ESP_ERR_NOT_FOUND;
    /* The Grove module ships at 0x76; 0x77 is the alternate strap. The configured
     * address is probed first so a board wired for 0x77 still works, but the
     * experiment profile stays authoritative when both respond. */
    const uint8_t addresses[] = {bus->address, (uint8_t)(bus->address == 0x76 ? 0x77 : 0x76)};
    for (size_t i = 0; i < sizeof(addresses); i++) {
        if (i2c_master_probe(s_bus, addresses[i], BME680_I2C_TIMEOUT_MS) != ESP_OK) {
            continue;
        }
        err = bme680_add_device(bus, addresses[i]);
        if (err == ESP_OK) {
            break;
        }
    }
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "BME680 not found on I2C (SDA=%d SCL=%d)", bus->sda_gpio, bus->scl_gpio);
        bme680_release();
        return err;
    }

    if (bme680_configure(profile) != ESP_OK) {
        bme680_release();
        return ESP_FAIL;
    }

    s_profile = *profile;
    s_ready = true;
    return ESP_OK;
}

bool bme680_is_ready(void)
{
    return s_ready;
}

/* ------------------------------------------------------------------ */
/* Measurement                                                         */
/* ------------------------------------------------------------------ */

esp_err_t bme680_read_forced(bme680_sample_t *sample)
{
    ESP_RETURN_ON_FALSE(sample != NULL, ESP_ERR_INVALID_ARG, TAG, "sample is NULL");
    ESP_RETURN_ON_FALSE(s_ready, ESP_ERR_INVALID_STATE, TAG, "sensor not initialised");

    memset(sample, 0, sizeof(*sample));

    if (bme68x_set_op_mode(BME68X_FORCED_MODE, &s_sensor) != BME68X_OK) {
        ESP_LOGW(TAG, "forced-mode trigger failed");
        return ESP_FAIL;
    }

    /* bme68x_set_op_mode() only writes the mode register; the conversion itself
     * takes meas_dur (TPH + gas) plus the gas heater duration. Wait for it before
     * polling so the poll loop is not just burning I2C transactions. */
    const uint32_t meas_us = bme68x_get_meas_dur(BME68X_FORCED_MODE, &s_conf, &s_sensor);
    const uint32_t wait_ms = (meas_us + 999U) / 1000U + s_profile.heater_dur_ms + BME680_WAIT_MARGIN_MS;
    vTaskDelay(pdMS_TO_TICKS(wait_ms));

    struct bme68x_data data;
    uint8_t n_data = 0;
    for (int i = 0; i < BME680_POLL_MAX_TRIES; i++) {
        memset(&data, 0, sizeof(data));
        n_data = 0;
        int8_t rslt = bme68x_get_data(BME68X_FORCED_MODE, &data, &n_data, &s_sensor);
        if (rslt == BME68X_W_NO_NEW_DATA) {
            vTaskDelay(pdMS_TO_TICKS(BME680_POLL_INTERVAL_MS));
            continue;
        }
        if (rslt != BME68X_OK) {
            ESP_LOGW(TAG, "get_data failed (%d)", rslt);
            return ESP_FAIL;
        }
        break;
    }
    if (n_data == 0) {
        ESP_LOGW(TAG, "no measurement data after %d polls", BME680_POLL_MAX_TRIES);
        return ESP_ERR_TIMEOUT;
    }

    /* BME68X_USE_FPU: temperature degC, pressure Pa, humidity %RH, gas Ohm. */
    sample->temperature_c = data.temperature;
    sample->humidity_pct = data.humidity;
    sample->pressure_pa = data.pressure;
    sample->gas_resistance_ohm = data.gas_resistance;
    sample->gas_valid = (data.status & BME68X_GASM_VALID_MSK) != 0;

    ESP_LOGD(TAG, "T=%.2fC RH=%.2f%% P=%.1fPa G=%.0fohm gas_valid=%d", sample->temperature_c,
             sample->humidity_pct, sample->pressure_pa, sample->gas_resistance_ohm, (int)sample->gas_valid);
    return ESP_OK;
}

esp_err_t bme680_debug_dump(void)
{
    ESP_RETURN_ON_FALSE(s_ready, ESP_ERR_INVALID_STATE, TAG, "sensor not initialised");
    uint8_t raw[15] = {0};
    ESP_RETURN_ON_ERROR(bme68x_get_regs(0x1D, raw, sizeof(raw), &s_sensor) == BME68X_OK ? ESP_OK : ESP_FAIL, TAG,
                        "raw read failed");
    ESP_LOGI(TAG, "raw 1D..2B: %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x %02x", raw[0],
             raw[1], raw[2], raw[3], raw[4], raw[5], raw[6], raw[7], raw[8], raw[9], raw[10], raw[11], raw[12],
             raw[13], raw[14]);
    ESP_LOGI(TAG, "calib t1=%u t2=%d t3=%d p1=%u p2=%d p3=%d h1=%u h2=%u h6=%u", s_sensor.calib.par_t1,
             s_sensor.calib.par_t2, s_sensor.calib.par_t3, s_sensor.calib.par_p1, s_sensor.calib.par_p2,
             s_sensor.calib.par_p3, s_sensor.calib.par_h1, s_sensor.calib.par_h2, s_sensor.calib.par_h6);
    return ESP_OK;
}