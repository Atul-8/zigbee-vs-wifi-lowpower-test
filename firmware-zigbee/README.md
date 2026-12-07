# firmware-zigbee - Zigbee environment sensor (XIAO ESP32-C5 + Grove BME680)

Firmware for the **Zigbee** side of the Zigbee-vs-ESPHome power comparison. Two build
variants from one source tree:

| Variant | Purpose | Power-relevant settings |
| --- | --- | --- |
| **ZB0** | always-powered baseline | CPU 160 MHz, `CONFIG_PM_ENABLE` **off**, no tickless idle, `RxOnWhenIdle = 1` (stack default), radio always on, ED poll `ZB0_KEEP_ALIVE_MS = 3000`, no console, no logs |
| **ZB1** | sleepy end device (low power) | `CONFIG_PM_ENABLE=y` + `CONFIG_FREERTOS_USE_TICKLESS_IDLE=y`, `esp_pm_configure({max 160 MHz, min 40 MHz, light_sleep_enable = true})` **before** the stack starts, `esp_zb_set_rx_on_when_idle(false)` **before** `esp_zb_start()`, ED poll `ZB1_KEEP_ALIVE_MS = 5000`, no console, no logs |

Both variants are metering builds: **`CONFIG_ESP_CONSOLE_NONE=y` and
`CONFIG_LOG_DEFAULT_LEVEL_NONE=y`**. Join/interview debugging uses an overlay
fragment (`sdkconfig.defaults.debug`); see [Debug overlay](#7-debug-overlay-join--interview-troubleshooting-only).

The variant difference is strictly limited to the low-power items: **PM/tickless-idle
(+ 802.15.4 power-down during light sleep), `esp_pm_configure()`, `RxOnWhenIdle`, ED
keep-alive**. There is **no Wi-Fi, no MQTT, no console, no LED, no runtime mode
switching** in either variant: this firmware exists only to produce a fair, same-cadence
comparison.

Target: **ESP-IDF v6.1**, `target esp32c5`, **espressif/esp-zigbee-lib 2.1.0**
(`esp_zb_*` / SDK-1.x-compatible API).

---

## 1. Controlled variables (identical in ZB0 and ZB1)

Everything below lives in shared sources, not in `sdkconfig`, so the two images cannot
drift:

| Item | Value | Where |
| --- | --- | --- |
| Sampling cadence | 60000 ms, forced mode | `main/experiment_config.h` (`EXPERIMENT_SAMPLE_INTERVAL_MS`) |
| Gas measurement | **every** sample (no 5-min gas interval), heater 320 degC / 150 ms | `EXPERIMENT_GAS_INTERVAL_MS`, `EXPERIMENT_HEATER_*` |
| Oversampling | T x8, P x4, H x4, IIR 3 | `EXPERIMENT_OS_*`, `EXPERIMENT_IIR_FILTER` |
| Warm-up | first 3 samples discarded, never reported | `EXPERIMENT_WARMUP_SAMPLES` |
| Report rate | exactly **one report set per sample** (4 ZCL report commands), no change-triggered extras | `main/zigbee_env.c` |
| I2C | SDA 10, SCL 9, 100 kHz, address 0x76 | `EXPERIMENT_I2C_*` |
| Device model | endpoint 10, clusters/attributes/strings below | `main/zigbee_env.c` |
| Report addressing | explicit coordinator `0x0000` / EP 1, `ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT` | `main/zigbee_env.c` |

The values come from the umbrella's `experiment.yaml` through `tools/gen_configs.py`,
which regenerates `main/experiment_config.h` (`EXPERIMENT_*` macros).
`main/experiment_sensor.h` maps them to `EXP_*` names, substitutes Kconfig fallbacks if
a macro is missing, and **fails the build** (`#error`) if the experiment contract drifts
(e.g. sampling period != 60 s, gas interval > sample interval, heater != 320 degC/150 ms).
`tests/host/test_experiment_contract.c` re-checks the same contract from the consumer side.

> `main/experiment_config.h` is generated - do not edit it by hand.

### Variant matrix (the only intended differences)

| Knob | ZB0 | ZB1 | File |
| --- | --- | --- | --- |
| `CONFIG_PM_ENABLE` | off | **on** | `sdkconfig.defaults.zb0` / `.zb1` |
| `CONFIG_FREERTOS_USE_TICKLESS_IDLE` | off | **on** | same |
| `CONFIG_IEEE802154_SLEEP_ENABLE` | n/a (needs PM) | **on** | `sdkconfig.defaults.zb1` |
| CPU frequency | 160 MHz fixed | DFS 160 <-> 40 MHz + automatic light sleep | `sdkconfig.defaults` + `main/app_main.c` |
| `esp_pm_configure()` | not called | `{160, 40, light_sleep_enable=true}` before stack start | `main/app_main.c` |
| `RxOnWhenIdle` | 1 (default) | **0**, set before `esp_zb_start()` | `main/app_main.c` |
| ED poll (keep-alive) | `ZB0_KEEP_ALIVE_MS` = 3000 | `ZB1_KEEP_ALIVE_MS` = 5000 | `main/app_main.c` |
| Console / log level | none / none | none / none | both fragments |

`CONFIG_IEEE802154_SLEEP_ENABLE=y` is not an extra experiment variable but the
**precondition for ZB1 being a low-power variant at all**: the IDF Kconfig help says the
option "allows the IEEE802.15.4 module to be powered down during automatic light sleep",
and without it PM + `RxOnWhenIdle=0` only sleep the CPU while the radio power domain
stays powered - the sleepy measurement would be void. (The ESP-IDF `ot_sleepy_device`
example sets it for the same reason.) ZB0 must not set it: the symbol `depends on
PM_ENABLE`, and ZB0 runs with PM off.

Both fragments explicitly set console-off and log-off, so a metering image never
depends on defaults. "Console-off" means **both channels**: `CONFIG_ESP_CONSOLE_NONE=y`
(primary) **and** `CONFIG_ESP_CONSOLE_SECONDARY_NONE=y` - the ESP32-C5 secondary console
defaults to USB-Serial/JTAG, which would keep the USJ driver (and its light-sleep
interaction) in a "console-less" image. No other sdkconfig knob is set by a variant
fragment; the rest of the ZB1/ZB0 difference is in `main/app_main.c`.

## 2. Device model (Zigbee side)

Endpoint **10**, HA profile `0x0104`, device id `0x0302` (Temperature Sensor).

| Cluster | Attr | Type | Unit |
| --- | --- | --- | --- |
| `0x0000` Basic | manufacturer / model / date / sw build | ZCL string | `"Seeed Studio"`, `"XIAO-C5 ENV"`, `"20261207"`, `"1.0.0"` |
| `0x0003` Identify | `identify_time` | uint16 | - |
| `0x0402` Temperature | `MeasuredValue` (0x0000) | int16 | 0.01 degC |
| `0x0405` Rel. Humidity | `MeasuredValue` (0x0000) | uint16 | 0.01 %RH |
| `0x0403` Pressure | `MeasuredValue` (0x0000) | int16 | 0.1 kPa (= 1 hPa) |
| `0xFC00` *(manufacturer specific)* | `0x0000` gas_ohms | uint32 | Ohm |
| `0xFC00` | `0x0001` gas_valid | bool | - |

Every sample writes all four quantities and issues **one report command per attribute**
(4 reports/sample = 240 reports/hour), addressed explicitly to `0x0000`/EP1. The
attribute write uses `check=false`, so writing an attribute does not *trigger an
additional* report; the only reports are the four explicit ones.

## 3. Build

### 3.1 Prerequisites

* ESP-IDF **v6.1** with the `esp32c5` target (`idf.py --version` -> `ESP-IDF v6.1`).
  `IDF_PATH` must point at it (or pass `-IdfPath`).
* `espressif/esp-zigbee-lib` **2.1.0**. Offline hosts: vendor it from a machine that
  already has it (see 3.3), otherwise the IDF component manager downloads it.
  `dependencies.lock` (committed) pins `esp-zigbee-lib 2.1.0` + `idf 6.1.0`, `target esp32c5`.

The build requires `IDF_PATH` set (or `-IdfPath` passed to `build.ps1`). Both build
scripts call `python $IDF_PATH/tools/idf.py` explicitly, so a stale `idf.py` shim on
`PATH` is never used.

### 3.2 Build commands

Windows (PowerShell):

```powershell
cd firmware-zigbee
.\build.ps1 -Variant zb0                 # -> build/zb0  (ZB0 baseline)
.\build.ps1 -Variant zb1                 # -> build/zb1  (ZB1 sleepy)
.\build.ps1 -Variant zb1 -DebugOverlay   # -> build/zb1-debug (console + logs)
.\build.ps1 -Variant zb0 -Clean -VendorDeps

# local Windows toolchain, SYNTAX DIAGNOSTIC ONLY (never acceptance evidence):
.\build.ps1 -Variant zb0 -IdfPath <IDF_PATH> -AllowLocalIdf
```

Linux / macOS, with `export.sh` sourced:

```sh
cd firmware-zigbee
./build.sh zb0
./build.sh zb1
./build.sh zb1 --debug
```

Both scripts print the exact `idf.py` invocation before running it, and they only
differ in the fragment list:

```text
python $IDF_PATH/tools/idf.py -B build/zb1 -D IDF_TARGET=esp32c5 \
  -D SDKCONFIG=build/zb1/sdkconfig \
  -D "SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.defaults.zb1" build
```

Equivalent by hand (any shell):

```sh
idf.py -B build/zb1 -D IDF_TARGET=esp32c5 \
  -D SDKCONFIG=$PWD/build/zb1/sdkconfig \
  -D "SDKCONFIG_DEFAULTS=sdkconfig.defaults;sdkconfig.defaults.zb1" build
```

Each variant keeps its own `sdkconfig` under `build/<variant>/`, so building ZB1 does
not silently reconfigure ZB0.

`-DebugOverlay` (not `-Debug`: PowerShell reserves that name as a common parameter).

### 3.3 Offline dependency vendoring

```powershell
.\scripts\vendor_deps.ps1 -ReferenceRoot D:\path\to\Temperature_Humidity_HA
```
```sh
./scripts/vendor_deps.sh /path/to/Temperature_Humidity_HA
```

Copies `espressif__esp-zigbee-lib` (2.1.0, `.component_hash`
`a77267ebb510b80f568d96ec8d00082dd7a0937c3dd5b094555071d7ce8f51c5`) into
`managed_components/`, which is git-ignored. The script verifies the hash before and
after the copy.

## 4. Flash / join / verify

```powershell
# Windows (USB-Serial/JTAG)
python $IDF_PATH/tools/idf.py -B build/zb1 -p <PORT> flash
```
```sh
# Linux build host
idf.py -B build/zb1 -p /dev/ttyACM0 flash
```

Joining:

1. Open the coordinator's permit-join window (ZHA: *Add device*; Z2M: *Permit join*).
2. Power the board. A factory-new device starts BDB network steering automatically,
   retrying with exponential backoff (1 s -> 60 s cap) - **it never reboots itself** and
   never gives up.
3. Already-joined devices rejoin from NVS and do **not** re-steer
   (`esp_zb_bdb_dev_joined()` guard).
4. After a `LEAVE` the device re-steers again.

Expected runtime behaviour (only visible in a debug image):

* first sample **immediately** after boot (t ~ 0), then every 60 s on absolute
  deadlines (no drift with conversion time);
* samples 1-3 are discarded (warm-up) at ~0 s / 60 s / 120 s, so the **first report
  arrives ~180 s after boot**, which is what the analysis settle window assumes;
* 4 report commands per sample (T, RH, P, gas), one each, addressed to 0x0000/EP1;
* a sample that is accepted while the Zigbee stack is not up yet (boot race) is
  **dropped, not buffered**: in practice this can only hit the t~0 warm-up sample, but
  in the worst case the first report slips by one interval (60 s). Nothing is ever
  reported twice to compensate.

Report-count check on the coordinator side (Z2M example, one hour = 240 reports):

```sh
# zigbee2mqtt log, debug level, count report frames from the device IEEE address
grep -c '"cluster":"msTemperatureMeasurement"' zigbee2mqtt.log
```

Power measurement must be done with the **metering** images (no console, no logs).

## 5. Host tests (no hardware, no ESP-IDF)

```powershell
powershell -NoProfile -File tests\host\run_tests.ps1
```
```sh
sh tests/host/run_tests.sh
```

* `tests/host/test_zcl_units.c` - ZCL unit conversion + clamping + `exceeds_delta`
  (`components/zcl_units`, MIT, shared with the ESPHome side).
* `tests/host/test_experiment_contract.c` - compiles the **real**
  `main/experiment_sensor.h` against a stub `esp_err.h` and asserts every
  `EXPERIMENT_*` -> `EXP_*` value (60000 ms, 3 warm-up samples, x8/x4/x4, IIR 3,
  320 degC/150 ms, 0x76, 100 kHz, 10-min window). A generator rename or a value drift
  fails the test instead of silently invalidating a metering run.

## 6. Static parity checks

Run from `firmware-zigbee/`:

```sh
# ZB0 must have no power management, ZB1 must have it
grep -c '^CONFIG_PM_ENABLE=y' sdkconfig.defaults.zb0                     # expect 0
grep -c '^CONFIG_PM_ENABLE=y' sdkconfig.defaults.zb1                     # expect 1
grep -c '^CONFIG_FREERTOS_USE_TICKLESS_IDLE=y' sdkconfig.defaults.zb1    # expect 1
# ZB1 must power down the 802.15.4 module during light sleep (ZB0: must not set it)
grep -c '^CONFIG_IEEE802154_SLEEP_ENABLE=y' sdkconfig.defaults.zb1       # expect 1
grep -c '^CONFIG_IEEE802154_SLEEP_ENABLE=y' sdkconfig.defaults.zb0       # expect 0

# both metering variants: no console, no logs
grep -c '^CONFIG_ESP_CONSOLE_NONE=y' sdkconfig.defaults.zb0 sdkconfig.defaults.zb1        # 1 each
grep -c '^CONFIG_LOG_DEFAULT_LEVEL_NONE=y' sdkconfig.defaults.zb0 sdkconfig.defaults.zb1  # 1 each

# no Wi-Fi / MQTT / console code in the firmware sources
grep -rniE 'mqtt|wifi|esp_console|uart_driver_install' main components || echo "none"

# BME680 profile only comes from experiment_config.h
grep -n 'EXP_OS_TEMP\|EXP_OS_PRES\|EXP_OS_HUM\|EXP_IIR\|EXP_HEATER' main/experiment_sensor.c

# exactly one publish call per sample
grep -n 's_on_sample(' main/experiment_sensor.c        # one call site
grep -n 'zigbee_env_publish(' main/*.c                 # one call site (app_main.c)
grep -c 'report_attr(' main/zigbee_env.c               # 1 definition, called once per item in the 4-item loop
```

## 7. Debug overlay (join / interview troubleshooting only)

`sdkconfig.defaults.debug` re-enables the USB-Serial/JTAG console and INFO logs:

```powershell
.\build.ps1 -Variant zb1 -DebugOverlay   # build/zb1-debug
python $IDF_PATH/tools/idf.py -B build/zb1-debug -p <PORT> monitor
```

Never meter a debug build: console traffic and the log machinery keep the CPU awake.
The overlay is applied **after** the variant fragment, so it overrides the
console-off/log-off settings.

## 8. Reference-project audit (what was deliberately NOT copied)

Source: `Temperature_Humidity_HA` (MIT). Reused: device-model layout
(`components/interface/zigbee_env`), `components/shared/zcl_units` (verbatim, MIT),
Bosch `BME68x SensorAPI` vendor drop (`components/core/bme680/vendor`, BSD-3),
partition-table shape, Zigbee init skeleton. Fixed/rejected:

1. **Forced-mode reads could never succeed** (`components/core/bme680/bme680.c`,
   reference): `bme68x_set_op_mode()` only writes the mode register, and the poll loop
   treated `BME68X_W_NO_NEW_DATA` (= 2, a *warning*) as a hard failure, returning
   `ESP_FAIL` on the first poll while the conversion (~0.2 s with a 150 ms heater) was
   still running. Here the conversion time is awaited (`bme68x_get_meas_dur()` + heater
   duration) and warnings are retried.
2. **I2C clock from Kconfig was ignored** (same file, reference):
   `dev_cfg.scl_speed_hz = BME680_DEFAULT_I2C_HZ` instead of the caller's
   `bus_cfg->scl_speed_hz`. Fixed - `EXP_I2C_HZ` reaches the bus.
3. **Gas sampled every 5 min** with the last value carried over to intermediate reports
   (reference `main/app_main.c`, `GAS_INTERVAL_MS`). This experiment measures gas on
   every sample; a carried-over value would also make the gas attribute look
   "unchanged" between samples.
4. **Change-triggered reports** on top of the periodic ones (reference
   `zigbee_env.c`: `force || changed` with per-quantity deltas). That makes airtime
   depend on sensor noise and can emit two reports per sample. Removed: one report set
   per sample, no delta logic, no last-value state.
5. **Self-bricking watchdog** (reference `main/app_main.c`, `sleepy_watchdog_task`):
   "not joined in 5 min -> change the stored mode and reboot", plus a 25 min
   "time-box" reboot. A reboot inside a 10-minute metering window ruins the run, and a
   device that reconfigures itself is unmanageable. Replaced by exponential-backoff
   steering retries with no reboot.
6. **Invalid PM frequency** (reference `main/app_main.c`):
   `esp_pm_configure({max_freq_mhz = 240, min_freq_mhz = 240})` was copied from an
   ESP32-C6 example; the ESP32-C5 tops out at 160 MHz. ZB1 uses `{160, 40}`.
7. **Runtime mode switching** (`zbsleep off|pm|sleepy` from a serial console) and the
   Wi-Fi/MQTT uplink: neither is a controlled variable, both inflate and destabilise the
   measurement. Dropped, so the variant is fixed at build time.
8. **Console/log defaults**: the reference ships with a console and `INFO` logs in the
   same image it measures with. Here metering images are console-less and log-less, and
   debugging uses a separate overlay.

## 9. Licenses / acknowledgements

Project code in this repository is **MIT** - see [`LICENSE`](LICENSE)
(Copyright (c) 2026 zigbee_vs_esphome contributors).

| Component | License | Notes |
| --- | --- | --- |
| `components/bme680/vendor/*` | **BSD-3-Clause**, (c) Bosch Sensortec GmbH | Bosch BME68x SensorAPI, copied verbatim, `LICENSE` retained, provenance in `vendor/README.md`. Not MIT, not modified. |
| `components/bme680/bme680.c`, `include/bme680.h` | MIT (this repo) | ESP-IDF I2C adapter, own implementation |
| `components/zcl_units/*` | **MIT**, (c) 2026 Temperature_Humidity_HA contributors | adapted from the reference project (verbatim), provenance header + `LICENSE` kept |
| `main/zigbee_env.*` | MIT (this repo) | adapted from the reference project's `zigbee_env` (MIT), report path rewritten |
| `main/app_main.c` init skeleton | MIT | adapted from the reference project (MIT) |
| `espressif/esp-zigbee-lib` | Apache-2.0 (Espressif) | pulled from the component registry, not vendored into git |

No GPL/LGPL code is used.

## 10. Verification status

* Host tests pass (`zcl_units` + experiment contract, `tests/host/run_tests.ps1`).
* **Both variants build successfully** with ESP-IDF v6.1 (`build.sh zb0` / `build.sh zb1`),
  producing `build/zb0/` and `build/zb1/` images.
* **Both variants were flashed and measured on hardware** (600 s each); results are in the
  umbrella [`docs/RESULTS-ALL.en.md`](../docs/RESULTS-ALL.en.md) (ZB0 57.7 mA, ZB1 0.79 mA).

## 11. Known risks

1. **Sleepy join/interview (ZB1)**: with `RxOnWhenIdle=0` the parent buffers frames and
   the device polls every 5 s. A ZHA interview can be slow or need a retry; Z2M handles
   it better. If the interview fails, re-check with a **debug** image first
   (`-DebugOverlay`) before touching the power settings.
2. **ZHA Configure Reporting residue**: ZHA/Z2M may send *Configure Reporting* for these
   attributes. The stack then also emits a report when an attribute changes and at the
   configured maximum interval (typically hourly), i.e. up to ~4 extra ZCL reports per
   hour on top of the 240 sample-driven ones. Sampling cadence is unaffected; if strict
   report-count parity matters, either accept the documented residue or stop the
   coordinator from configuring reporting. (Our own writes use `check=false`, so they do
   not add a second report per sample.)
3. **Light sleep + I2C (ZB1)**: the ESP-IDF I2C master driver takes a PM lock during
   transfers, so the 40 MHz DFS minimum is only reached between events. Not yet
   validated on hardware.
4. **DFS minimum 40 MHz on ESP32-C5**: `esp_pm_configure({min_freq_mhz = 40})` is fatal
   (`ESP_ERROR_CHECK`) if the target/PM configuration does not support it - deliberately
   loud, because a silent fallback would turn ZB1 into a no-sleep image and mislabel the
   measurement.
5. **No OTA**: single `factory` partition; updating means flashing over USB.
6. **Gas value of 0**: when the BME680 reports the gas measurement as invalid,
   `0 Ohm` and `gas_valid = false` are reported (the attribute is still written and
   reported once, so the report cadence does not depend on sensor health). Filter on
   `gas_valid` / `> 0` in analysis.
7. **Wi-Fi library is linked but inert**: `CONFIG_ESP_WIFI_ENABLED` is a hidden symbol
   (`default y if SOC_WIFI_SUPPORTED`) on this target and cannot be turned off from
   `sdkconfig.defaults`. The firmware contains no `esp_wifi_*`/`esp_netif` call, Wi-Fi is
   never initialised, and the 802.15.4 radio is the only active radio - but the Wi-Fi
   code is part of the image, so it is not claimed as "no Wi-Fi in the firmware".
8. **PM defaults in ZB1**: enabling `CONFIG_PM_ENABLE` also enables IDF's own defaults
   `CONFIG_PM_SLP_DISABLE_GPIO=y` and `CONFIG_PM_POWER_DOWN_CPU_IN_LIGHT_SLEEP=y`
   (they do not exist in the ZB0 image because PM is off there). They are not set by the
   variant fragment; they are the standard light-sleep behaviour. The I2C master driver
   takes a PM lock during a transfer, so GPIO/I2C activity only happens while awake -
   but this needs hardware confirmation, see risk 3.
9. **802.15.4 power-down is mandatory for ZB1 (was a P0 in review)**: with
   `CONFIG_PM_ENABLE=y` but `CONFIG_IEEE802154_SLEEP_ENABLE` unset, the 802.15.4
   radio/modem power domain stays powered through light sleep - the CPU sleeps, the
   radio does not, and the ZB1 number would not be a sleepy-end-device measurement.
   ZB1 now sets `CONFIG_IEEE802154_SLEEP_ENABLE=y`; verify it in the generated
   `sdkconfig` before every metering run (see section 6). This also means the ZB1 image
   resumes the radio from power-down on every wake-up: if reports stop arriving after a
   long idle period, check this symbol and the keep-alive before touching the sensor
   path.
