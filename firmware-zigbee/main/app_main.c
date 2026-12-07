/*
 * SPDX-License-Identifier: MIT
 *
 * Zigbee env-sensor firmware for the Zigbee-vs-ESPHome power comparison
 * (Seeed XIAO ESP32-C5 + Grove BME680).
 *
 * Two build variants, ONE source tree:
 *   ZB0  baseline : CPU 160 MHz, no power management, RxOnWhenIdle=1, radio always
 *                   on, no console, no logs.
 *   ZB1  low power: CONFIG_PM_ENABLE + tickless idle, esp_pm_configure({160,160,true})
 *                   before the stack starts, esp_zb_set_rx_on_when_idle(false) before
 *                   esp_zb_start(), ED keep-alive 5000 ms, no console, no logs.
 *
 * ZB1's PM configuration mirrors the official esp-zigbee-sdk example
 * examples/sleepy_devices/light_sleep_end_device/main/light_sleep_end_device.c:
 *   esp_pm_config_t { max_freq_mhz = cur_cpu_freq_mhz, min_freq_mhz = cur_cpu_freq_mhz,
 *                     light_sleep_enable = true }
 * i.e. the frequency is pinned to the boot CPU frequency (no DFS) and the only
 * power-saving mechanism is automatic light sleep. DFS 160<->40 MHz was a local
 * invention; it kept the CPU clock switching, which is not what the vendor reference
 * measures, so ZB1 no longer scales frequency.
 *
 * Everything else -- BME680 profile, 60 s sample+report cadence, endpoint/cluster/
 * attribute model, device strings -- is shared code and therefore identical in both
 * variants (see README.md "Variant matrix").
 *
 * Structurally borrowed from the reference project's main/app_main.c (MIT), but with
 * the following reference designs deliberately NOT copied:
 *   - runtime mode switching (serial console: mode/interval/gas/zbsleep) -> not a
 *     controlled variable;
 *   - the "5 minutes without joining -> change settings and reboot" watchdog ->
 *     self-bricking, and a reboot inside a 10 min metering window destroys the run;
 *   - the Wi-Fi/MQTT uplink path and its console.
 */

#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h> /* abort() */

#include "esp_err.h"
#include "esp_log.h"
#include "esp_pm.h"
#include "esp_console.h"
#include "esp_zigbee.h"
#include "esp_zigbee_core.h"
#include "zdo/esp_zigbee_zdo_command.h"
#include "driver/gpio.h"
#include "experiment_sensor.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "zigbee_env.h"

static const char *TAG = "app";

/* Onboard USER LED (yellow, silkscreen "L") = GPIO27. Used only as a pairing
 * indicator: blinks while the device is not joined (steering), stays off once
 * joined, then the task deletes itself so it never perturbs metering. */
#define USER_LED_GPIO (GPIO_NUM_27)

/* ------------------------------------------------------------------ */
/* Variant constants (the only intended differences)                   */
/* ------------------------------------------------------------------ */

/* ED keep-alive (poll) interval -- part of the experiment contract and part of the
 * sdkconfig variant matrix; tools/check_parity.py parses these two literals.
 *   ZB0_KEEP_ALIVE_MS : always-on baseline (RxOnWhenIdle=1; the poll is not
 *                       power-relevant there, kept at the stack default order of
 *                       magnitude so the two variants only differ in the listed
 *                       low-power items).
 *   ZB1_KEEP_ALIVE_MS : sleepy ZB1, 5 s poll (the dominant radio cost of a SED).
 */
#define ZB0_KEEP_ALIVE_MS        (3000)
#define ZB1_KEEP_ALIVE_MS        (5000)

#if CONFIG_ZB_VARIANT_LOW_POWER
#define ZB_LOW_POWER             (1)
#define ZB_ED_KEEP_ALIVE_MS      ZB1_KEEP_ALIVE_MS
#else
#define ZB_LOW_POWER             (0)
#define ZB_ED_KEEP_ALIVE_MS      ZB0_KEEP_ALIVE_MS
#endif

/* Both bounds are the boot CPU frequency (CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ_160 in
 * sdkconfig.defaults), exactly like the official light_sleep_end_device example, which
 * passes cur_cpu_freq_mhz for max_freq_mhz AND min_freq_mhz. Keeping min == max means
 * "no DFS": esp_pm_configure only enables automatic light sleep. */
#define ZB_CPU_MAX_MHZ           (160)
#define ZB_CPU_MIN_MHZ_LOW_POWER (160)

#define ZIGBEE_TASK_STACK        (8192)
#define ZIGBEE_TASK_PRIO         (5)

/* Commissioning backoff: 1 s, 2 s, 4 s ... capped at 60 s. Never reboot, never
 * give up: an ED that is asleep most of the time simply needs several attempts. */
#define COMMISSION_RETRY_BASE_MS (1000)
#define COMMISSION_RETRY_MAX_MS  (60000)
#define COMMISSION_RETRY_MAX_SHIFT (6)

static volatile bool s_zigbee_ready; /* stack started: reports may be queued */
static volatile bool s_joined;       /* joined a network (drives the pairing LED) */
static uint8_t s_retry_count;

/* ------------------------------------------------------------------ */
/* Sensor -> Zigbee                                                    */
/* ------------------------------------------------------------------ */

/* Called exactly once per accepted sample by the sensor task. A report cannot be
 * produced twice for one sample: this function has a single call site of
 * zigbee_env_publish() and the publisher has no change/delta logic. */
static void on_sample(const experiment_sample_t *sample)
{
    if (!s_zigbee_ready) {
        /* Boot race: the stack is not up yet, the sample is not reported. This can
         * only happen for the very first sample, which is inside the warm-up window
         * anyway (EXP_WARMUP_SAMPLES = 3). */
        ESP_LOGW(TAG, "sample before stack start, dropped");
        return;
    }

    const zigbee_env_values_t values = {
        .temperature_centi = sample->temperature_centi,
        .humidity_centi = sample->humidity_centi,
        .pressure_deci_kpa = sample->pressure_deci_kpa,
        .gas_ohms = sample->gas_ohms,
        .gas_valid = sample->gas_valid,
    };
    esp_err_t err = zigbee_env_publish(&values);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "publish failed: %s", esp_err_to_name(err));
    }
}

/* ------------------------------------------------------------------ */
/* Zigbee commissioning                                                */
/* ------------------------------------------------------------------ */

static void start_commissioning_cb(uint8_t param)
{
    esp_err_t err = esp_zb_bdb_start_top_level_commissioning((esp_zb_bdb_commissioning_mode_mask_t)param);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "commissioning start (mode 0x%02x) failed: %s", param, esp_err_to_name(err));
    }
}

/* Exponential backoff for commissioning retries (both initialization and steering). */
static uint32_t next_retry_delay_ms(void)
{
    const uint8_t shift = (s_retry_count > COMMISSION_RETRY_MAX_SHIFT) ? COMMISSION_RETRY_MAX_SHIFT : s_retry_count;
    uint32_t delay = (uint32_t)COMMISSION_RETRY_BASE_MS << shift;
    if (delay > COMMISSION_RETRY_MAX_MS) {
        delay = COMMISSION_RETRY_MAX_MS;
    }
    if (s_retry_count <= COMMISSION_RETRY_MAX_SHIFT) {
        s_retry_count++;
    }
    return delay;
}

static void schedule_retry(esp_zb_bdb_commissioning_mode_mask_t mode)
{
    const uint32_t delay_ms = next_retry_delay_ms();
    ESP_LOGW(TAG, "commissioning retry (mode 0x%02x) in %lu ms", (unsigned)mode, (unsigned long)delay_ms);
    esp_zb_scheduler_alarm(start_commissioning_cb, (uint8_t)mode, delay_ms);
}

static void log_joined(void)
{
    s_retry_count = 0;
    s_joined = true;
    esp_zb_ieee_addr_t ieee_addr;
    esp_zb_get_long_address(ieee_addr);
    ESP_LOGI(TAG, "joined: PAN 0x%04hx ch %d short 0x%04hx ieee %02x:%02x:%02x:%02x:%02x:%02x:%02x:%02x",
             esp_zb_get_pan_id(), esp_zb_get_current_channel(), esp_zb_get_short_address(), ieee_addr[7], ieee_addr[6],
             ieee_addr[5], ieee_addr[4], ieee_addr[3], ieee_addr[2], ieee_addr[1], ieee_addr[0]);
}

void esp_zb_app_signal_handler(esp_zb_app_signal_t *signal_s)
{
    uint32_t *p_sg_p = signal_s->p_app_signal;
    const esp_err_t err_status = signal_s->esp_err_status;
    const esp_zb_app_signal_type_t sig_type = (esp_zb_app_signal_type_t)*p_sg_p;

    switch (sig_type) {
    case ESP_ZB_ZDO_SIGNAL_SKIP_STARTUP:
        ESP_LOGI(TAG, "stack initialised, starting BDB initialization");
        esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_INITIALIZATION);
        break;

    case ESP_ZB_BDB_SIGNAL_DEVICE_FIRST_START:
    case ESP_ZB_BDB_SIGNAL_DEVICE_REBOOT: {
        const ezb_bdb_comm_status_t status = *(ezb_bdb_comm_status_t *)esp_zb_app_signal_get_params(p_sg_p);
        if (err_status == ESP_OK && status == EZB_BDB_STATUS_SUCCESS) {
            if (esp_zb_bdb_is_factory_new()) {
                /* Factory-new: steer into the network that has permit-join open. */
                ESP_LOGI(TAG, "factory-new device, starting network steering");
                esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_NETWORK_STEERING);
            } else {
                /* Stored network: the stack already rejoined during startup. Do NOT
                 * steer again -- re-steering an already joined device produces an
                 * announce storm and extra radio traffic during a metering run. */
                ESP_LOGI(TAG, "rejoined stored network, no steering");
                log_joined();
            }
        } else {
            schedule_retry(ESP_ZB_BDB_MODE_INITIALIZATION);
        }
        break;
    }

    case ESP_ZB_BDB_SIGNAL_STEERING: {
        const ezb_bdb_comm_status_t status = *(ezb_bdb_comm_status_t *)esp_zb_app_signal_get_params(p_sg_p);
        if (status == EZB_BDB_STATUS_SUCCESS) {
            log_joined();
        } else if (esp_zb_bdb_dev_joined()) {
            /* Already on the network (e.g. DEV_ANNCE_SEND_FAILURE): re-steering here
             * is what causes the 3.6 s announce loop, so treat it as joined. */
            ESP_LOGW(TAG, "steering status 0x%02x but device is joined -> no re-steer", status);
            log_joined();
        } else {
            schedule_retry(ESP_ZB_BDB_MODE_NETWORK_STEERING);
        }
        break;
    }

    case ESP_ZB_ZDO_SIGNAL_LEAVE: {
        const esp_zb_zdo_signal_leave_params_t *params =
            (esp_zb_zdo_signal_leave_params_t *)esp_zb_app_signal_get_params(p_sg_p);
        ESP_LOGW(TAG, "left the network (type 0x%02x), re-joining", params ? params->leave_type : 0);
        s_retry_count = 0;
        esp_zb_scheduler_alarm(start_commissioning_cb, ESP_ZB_BDB_MODE_NETWORK_STEERING, COMMISSION_RETRY_BASE_MS);
        break;
    }

    case ESP_ZB_NWK_SIGNAL_PERMIT_JOIN_STATUS: {
        const uint8_t duration = *(uint8_t *)esp_zb_app_signal_get_params(p_sg_p);
        ESP_LOGI(TAG, "permit-join window open for %d s", duration);
        break;
    }

    default:
        ESP_LOGD(TAG, "signal: %s", esp_zb_zdo_signal_to_string(sig_type));
        break;
    }
}

/* Pairing LED: blink while not joined, solid off once joined, then self-delete so
 * it contributes nothing to a joined metering run (ZB1 light sleep must not be
 * woken by a leftover LED task). */
static void led_blink_task(void *argv)
{
    (void)argv;
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << USER_LED_GPIO,
        .mode = GPIO_MODE_OUTPUT,
        .intr_type = GPIO_INTR_DISABLE,
    };
    gpio_config(&io);

    bool on = true;
    while (!s_joined) {
        gpio_set_level(USER_LED_GPIO, on ? 1 : 0);
        on = !on;
        vTaskDelay(pdMS_TO_TICKS(250));
    }
    gpio_set_level(USER_LED_GPIO, 0);
    vTaskDelete(NULL);
}

/* ------------------------------------------------------------------ */
/* Pairing CLI (mirrors round_display_switch_HA zb_if.h feature set)   */
/*   scan    -> active-scan 11..26, print every network + permit flag  */
/*   pair    -> restart steering now (reset backoff)                    */
/*   status  -> joined / short addr / PAN / channel                     */
/* ------------------------------------------------------------------ */

static void scan_complete_cb(esp_zb_zdp_status_t zdo_status, uint8_t count, esp_zb_network_descriptor_t *nwk)
{
    if (count == 0 || !nwk) {
        printf("SCAN done: no network found\n");
        return;
    }
    for (uint8_t i = 0; i < count; i++) {
        printf("SCAN ch=%u pan=0x%04x extpan=%02x:%02x:%02x:%02x:%02x:%02x:%02x:%02x permit=%d ed_cap=%d router_cap=%d\n",
               (unsigned)nwk[i].logic_channel, (unsigned)nwk[i].short_pan_id,
               nwk[i].extended_pan_id[7], nwk[i].extended_pan_id[6], nwk[i].extended_pan_id[5], nwk[i].extended_pan_id[4],
               nwk[i].extended_pan_id[3], nwk[i].extended_pan_id[2], nwk[i].extended_pan_id[1], nwk[i].extended_pan_id[0],
               (int)nwk[i].permit_joining, (int)nwk[i].end_device_capacity, (int)nwk[i].router_capacity);
    }
}

static int cmd_scan(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    printf("SCAN start (11..26)\n");
    esp_zb_zdo_active_scan_request(0x07FFF800u, 4, scan_complete_cb);
    return 0;
}

static int cmd_pair(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    s_retry_count = 0;
    esp_zb_bdb_start_top_level_commissioning(ESP_ZB_BDB_MODE_NETWORK_STEERING);
    printf("PAIR steering restarted\n");
    return 0;
}

static int cmd_status(int argc, char **argv)
{
    (void)argc;
    (void)argv;
    printf("STATUS joined=%d short=0x%04x pan=0x%04x ch=%d\n",
           (int)s_joined, (unsigned)esp_zb_get_short_address(), (unsigned)esp_zb_get_pan_id(),
           (unsigned)esp_zb_get_current_channel());
    return 0;
}

#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
static void pairing_console_init(void)
{
    esp_console_repl_t *repl = NULL;
    esp_console_repl_config_t repl_cfg = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
    repl_cfg.prompt = "zb>";

    const esp_console_cmd_t scan_cmd = {.command = "scan", .help = "active-scan surrounding networks", .hint = NULL, .func = &cmd_scan};
    const esp_console_cmd_t pair_cmd = {.command = "pair", .help = "restart steering now", .hint = NULL, .func = &cmd_pair};
    const esp_console_cmd_t status_cmd = {.command = "status", .help = "print join status", .hint = NULL, .func = &cmd_status};

    ESP_ERROR_CHECK(esp_console_new_repl_stdio(&repl_cfg, &repl));
    ESP_ERROR_CHECK(esp_console_cmd_register(&scan_cmd));
    ESP_ERROR_CHECK(esp_console_cmd_register(&pair_cmd));
    ESP_ERROR_CHECK(esp_console_cmd_register(&status_cmd));
    ESP_ERROR_CHECK(esp_console_start_repl(repl));
}
#endif /* CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG */

static void zigbee_task(void *pvParameters)
{
    (void)pvParameters;

    esp_zb_cfg_t zb_cfg = {
        .esp_zb_role = ESP_ZB_DEVICE_TYPE_ED,
        .install_code_policy = false,
        .nwk_cfg.zed_cfg =
            {
                .ed_timeout = ESP_ZB_ED_AGING_TIMEOUT_64MIN,
                .keep_alive = ZB_ED_KEEP_ALIVE_MS,
            },
    };
    esp_zb_init(&zb_cfg);

#if ZB_LOW_POWER
    /* RxOnWhenIdle is the MAC association capability bit that decides whether the
     * parent buffers frames for us. The stack docs are explicit: it must be set
     * BEFORE esp_zb_start(), a later change has no effect on the parent. */
    esp_zb_set_rx_on_when_idle(false);
    ESP_LOGI(TAG, "ZB1: rx_on_when_idle=0, poll %d ms, light sleep enabled", ZB_ED_KEEP_ALIVE_MS);
#else
    ESP_LOGI(TAG, "ZB0: rx_on_when_idle=1 (default), poll %d ms, no power management", ZB_ED_KEEP_ALIVE_MS);
#endif

    ESP_ERROR_CHECK(zigbee_env_device_create());

    /* no-autostart: the device model and the rx_on_when_idle capability are in
     * place before the stack starts commissioning. */
    esp_zb_start(false);
    s_zigbee_ready = true;
    esp_zb_stack_main_loop();
    vTaskDelete(NULL);
}

/* ------------------------------------------------------------------ */
/* Entry point                                                         */
/* ------------------------------------------------------------------ */

void app_main(void)
{
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_LOGW(TAG, "NVS needs to be erased (%s)", esp_err_to_name(err));
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

#if ZB_LOW_POWER
    /* Must run before the 802.15.4 driver is initialised (it registers the light
     * sleep hooks), i.e. before esp_zb_init()/esp_zb_start(). A failure here would
     * silently turn ZB1 into a no-sleep build, so it is fatal on purpose.
     *
     * Values are the official light_sleep_end_device ones: min == max == the CPU
     * frequency the device boots with (160 MHz), light_sleep_enable = true. No DFS. */
    esp_pm_config_t pm_cfg = {
        .max_freq_mhz = ZB_CPU_MAX_MHZ,
        .min_freq_mhz = ZB_CPU_MIN_MHZ_LOW_POWER,
        .light_sleep_enable = true,
    };
    ESP_ERROR_CHECK(esp_pm_configure(&pm_cfg));
#endif

    ESP_LOGI(TAG, "boot: %s / %s / variant %s", CONFIG_IDF_TARGET, esp_zigbee_get_version_string(),
             ZB_LOW_POWER ? "ZB1-low-power" : "ZB0-baseline");

    if (xTaskCreate(zigbee_task, "zigbee", ZIGBEE_TASK_STACK, NULL, ZIGBEE_TASK_PRIO, NULL) != pdPASS) {
        ESP_LOGE(TAG, "zigbee task create failed");
        abort();
    }

    /* Pairing LED blinks until the device joins, then turns off and exits. */
    if (xTaskCreate(led_blink_task, "led", 2048, NULL, 1, NULL) != pdPASS) {
        ESP_LOGW(TAG, "led task create failed");
    }

    /* Sampling starts immediately: the first EXP_WARMUP_SAMPLES samples are
     * discarded, so the first report happens ~3 intervals after boot. */
    ESP_ERROR_CHECK(experiment_sensor_start(on_sample));
    ESP_LOGI(TAG, "sensor: %lu ms period, %lu warm-up samples", (unsigned long)experiment_sensor_interval_ms(),
             (unsigned long)experiment_sensor_warmup_samples());

    /* Interactive pairing CLI on the USB-Serial/JTAG console: scan / pair / status. */
#if CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG
    pairing_console_init();
#else
    (void)scan_complete_cb;
    (void)cmd_scan;
    (void)cmd_pair;
    (void)cmd_status;
#endif
}