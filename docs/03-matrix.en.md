# 03 · Experiment Matrix and Build Variants

> **Status**: The variant definitions and the difference tables are a **contract**. `experiment.yaml` + `tools/gen_configs.py` + `tools/check_parity.py` **have landed** (generated artifacts: `firmware-zigbee/main/experiment_config.h`, `firmware-esphome/packages/experiment.generated.yaml`, `generated/parity.json`); the two firmware repos also already have concrete entities: `firmware-esphome/variants/*.yaml` **have passed ESPHome 2026.11.2 `esphome config`**, and `firmware-zigbee/` has source code and `build.ps1` but **has not been compiled yet**. Therefore the sdkconfig snippets below are still **not verified by `idf.py build`**, while the YAML snippets have passed `esphome config` (statically).
> The **contract values** in the tables (the register/behavior effects to be achieved) are immutable; key names follow the ESP-IDF v6.1.x / ESPHome 2026.11 syntax as actually landed.

---

## 1. Five Variants

| Cell | Repo | Variant name | One-line definition | In main table |
| --- | --- | --- | --- | --- |
| **ZB0** | `firmware-zigbee` | `zb0` | Zigbee ED, radio always on, PM off, poll 3000 ms, logging/console off | ✅ |
| **ZB1** | `firmware-zigbee` | `zb1` | Zigbee sleepy ED: `rx_on_when_idle=false` (before `esp_zb_start()`) + PM light sleep, poll 5000 ms | ✅ |
| **ESP0** | `firmware-esphome` | `esp0` | ESPHome, `power_save_mode: none`, no power management | ✅ |
| **ESP1** | `firmware-esphome` | `esp1` | ESPHome, `power_save_mode: light` + `platform: esp32_power_management` (automatic light sleep) | ✅ |
| **ESP1b** | `firmware-esphome` | `esp1b` | ESPHome + `deep_sleep` (`run_duration: 10s` / `sleep_duration: 50s`), **no light sleep on top** | ❌ pilot |

**Variant naming rule**: `<variant>` is used directly as the directory name and the metadata `variant` field, e.g. `runs/2026-12-08-zb1-r1/`.

## 2. Key Configuration Differences

### 2.1 Zigbee side (sdkconfig)

With `firmware-zigbee/sdkconfig.defaults` as the baseline, variant differences go into **`firmware-zigbee/sdkconfig.defaults.zb0` / `sdkconfig.defaults.zb1`** (`tools/check_parity.py` discovers variants by these two filenames); a missing file is reported as `PENDING` rather than silently skipped.

| Config item | ZB0 | ZB1 | Note |
| --- | --- | --- | --- |
| `CONFIG_IDF_TARGET` | `esp32c5` | `esp32c5` | same |
| `CONFIG_ZB_ENABLED` | `y` | `y` | same |
| `CONFIG_ZB_ZED` | `y` | `y` | same (ED role) |
| `CONFIG_ZB_SDK_1xx` | `y` | `y` | same; only affects header search paths, does not change the linked library |
| `CONFIG_PM_ENABLE` | **`n`** | **`y`** | ZB0 explicitly off; this is part of the baseline definition |
| `CONFIG_FREERTOS_USE_TICKLESS_IDLE` | **`n`** | **`y`** | on/off together with PM |
| `CONFIG_LOG_DEFAULT_LEVEL_NONE` | **`y`** | **`y`** | metering build always disables logging (N-10) |
| `CONFIG_ESP_CONSOLE_NONE` | **`y`** | **`y`** | console off (including USJ console) |
| `CONFIG_ESPTOOLPY_FLASHSIZE_8MB` | `y` | `y` | matches the actual module capacity; `partitions.csv` is also laid out for 8 MB (with a comment stating "8 MB flash") |
| Runtime: `rx_on_when_idle` | keep default `true` | `esp_zb_set_rx_on_when_idle(false)`, **must be before `esp_zb_start()`** | changing it after join has no effect ([04-reference-audit.md](04-reference-audit.md) R-08) |
| Runtime: `keep_alive` | 3000 ms | 5000 ms | `esp_zb_cfg_t.nwk_cfg.zed_cfg.keep_alive` |
| Runtime: `esp_pm_configure` | not called (CPU fixed at 160 MHz: `CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160`) | `{max_freq_mhz=160, min_freq_mhz=40, light_sleep_enable=true}`, before `esp_zb_start()` | 802.15.4 registers a light-sleep hook during driver init; DFS + light sleep belong to the same policy factor |
| Report addressing | explicit `0x0000`/EP1 | same as left | does not depend on the binding table (R-09) |
| Report triggering | **manually send 4 independent reports per sample** (one each for T/RH/P/gas), **firmware does not configure ZCL Configure Reporting** | push 4 entities every 60 s | ZHA may still send Configure Reporting causing **extra** reports: count and record the actual number of reports within the window (will raise the ZB-side event count and power) |

**Build command shape** (, see [05-runbook.md](05-runbook.md) §3):

```powershell
idf.py -B build\zb1 `
  -D SDKCONFIG=build\zb1\sdkconfig `
  -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.zb1" `
  build
```

### 2.2 ESPHome side (YAML: generated package + variants)

**Layering (easy to get wrong)**: BME680 and I2C are **only allowed in the generated package**; the variant files only hold the power strategy.

```
experiment.yaml
  └─ tools/gen_configs.py
       ├─ firmware-esphome/packages/experiment.generated.yaml   # substitutions + i2c + single bme680 (4 entities)
       └─ firmware-zigbee/main/experiment_config.h              # EXPERIMENT_* macros

firmware-esphome/
  ├─ packages/experiment.generated.yaml   # AUTO-GENERATED, do not hand-edit
  ├─ common/base.yaml                     # board / api / wifi common header
  ├─ scripts/check_variants.py            # static checks that don't need ESPHome (controlled variables + forbidden items)
  └─ variants/
       ├─ esp0-baseline.yaml              # ESP0
       ├─ esp1-light-sleep.yaml           # ESP1
       ├─ esp1b-deep-sleep.yaml           # ESP1b (pilot)
       └─ debug-usb-logs.yaml             # for troubleshooting, with console+logs, power numbers void
       # only put wifi.power_save_mode / power_management / deep_sleep
       # must !include the generated package; must not carry its own sensor / i2c / logger
```

**Real commands** (`.venv` is under `firmware-esphome/`):

```powershell
cd firmware-esphome
python scripts\check_variants.py
.\.venv\Scripts\esphome.exe config variants\esp1-light-sleep.yaml
```

The Zigbee-side build entry is `firmware-zigbee/build.ps1 -Variant zb1` (variants are expressed only through the `sdkconfig.defaults.zb1` snippet, source is shared).

| Config | ESP0 | ESP1 | ESP1b |
| --- | --- | --- | --- |
| `wifi.power_save_mode` | **`none`** | **`light`** | **`none`** |
| `power_management` | none (the `power_management:` key does not even appear) | `- platform: esp32_power_management` + `enable_light_sleep: true` + `min_frequency: 40MHz` + `max_frequency: 160MHz` | none |
| `deep_sleep` | none | none | `run_duration: 10s`, `sleep_duration: 50s` |
| BME680 / i2c / 60 s sampling / 4 entities | from the generated package (same across the three cells) | same as left | same as left |
| `logger` | **completely omit the component** (no `logger:` block appears in the config, not `level: NONE`) | same as left | same as left |
| `ota`, `web_server` | off (a variant containing them fails the check) | same as left | same as left |

**Forbidden list (`check_parity.py` FAILs directly)**:

| Forbidden | Reason |
| --- | --- |
| `logger:` / `web_server:` / `ota:` appearing in a variant | changes power and attack surface; log disabling must have a single authoritative source |
| `sensor:` defined in a variant or `bme680` appearing | BME680 is only allowed once (generated package), otherwise the two stacks' parameters cannot be aligned |
| legacy top-level `esp32_power_management:` key | ESPHome 2026.11 requires `power_management: - platform: esp32_power_management` |
| ESP0 has any power management | baseline definition (PM off) |
| ESP1b also has `enable_light_sleep: true` | deep sleep stacked on light sleep makes the energy structure unexplainable |
| generated artifacts drift from `experiment.yaml` | `gen_configs.py --check` failure is rejected |

**Items to verify (must backfill this document, item 1 is P0)**:

1. **How log disabling is landed (already verified by `esphome config`, sdkconfig layer still pending compile review)**: the contract is to **not generate the `logger` component at all** (`logger: none` semantics = no `logger:` block in the config), not `logger: {level: NONE, baud_rate: 0}` — the latter still initializes the UART/USJ output path; `level: NONE` only lowers the level, it does not disable the driver.
   **Current state**: has used ESPHome 2026.11.2 `esphome config` to expand the four configs, and **none of the expansions contain the `logger` component** (the earlier worry that "ESPHome may inject logger by default" does not hold).
   **Remaining to-dos**: ① Zigbee-side `CONFIG_LOG_DEFAULT_LEVEL_NONE` / `CONFIG_ESP_CONSOLE_NONE` can only be reviewed from `sdkconfig` after `idf.py build`; ② on the ESPHome side, "config expansion has no logger" is not the same as "USJ driver is not registered at runtime", still treat V3 (USB fully disconnected) + waveform `<1 mA` share as the effectiveness evidence.
2. The key names `oversampling: 8X / 4X / 4X` and `iir_filter: 3X` have been **accepted** by ESPHome 2026.11.2 `esphome config` (four configs pass; wrong key names error out directly). Remaining: compare the expanded values against the contract item by item (`check_parity.py` already does static comparison) + **register readback** after power-on to confirm the values actually written.
3. `platform: esp32_power_management` has passed `esphome config` (**config-layer** legal, `min_frequency: 40MHz`/`max_frequency: 160MHz` accepted). Still unverified is whether it actually enters light sleep **at runtime**: can only be judged by V2 (≤0.5× baseline) + `<1 mA` share > 50%. If it does not take effect at runtime, ESP1 is actually only `power_save_mode: light` (modem sleep), and the label must be changed in results — must not call it light sleep ([04-reference-audit.md](04-reference-audit.md) R-01/R-02).
4. Whether ESP1b's `run_duration: 10s` is enough to complete boot → association → DHCP → sample → report. **If not**, the pilot only measures "deep sleep + no report"; bump `run_duration` to 20–25 s and rerun (changing `experiment.yaml` → full-rerun rules in [00-protocol.md](00-protocol.md) §11; the pilot rerun alone is fine because it does not enter the main table).
5. `fast_connect` / `manual_ip` / `api` are not written into `experiment.yaml`; must decide and record them in metadata (affects ESP1b's wake cost).

### 2.3 The "must be identical item by item" list for the two stacks

| Item | Value | Machine check |
| --- | --- | --- |
| Sample period | 60 s | ✅ `check_parity` (header macro = generated package substitution = yaml) |
| Report period | 60 s | ✅ `check_parity` |
| Number of reported values | 4 (entity names `exp_*`) | ✅ `check_parity` (checks 4 entity blocks and names) |
| heater | 320 °C / 150 ms, every sample | ✅ `check_parity` + dedicated `gas_interval == sample_interval` check |
| IIR | 3 | ✅ `check_parity` |
| Oversampling | 8x/4x/4x | ✅ `check_parity` |
| Warmup discard | 3 samples | ✅ `check_parity` (including a "must = 3" hard assertion) |
| I2C | GPIO10/9, 100 kHz, 0x76 | ✅ `check_parity` |
| CPU frequency boundary | baseline fixed at 160 MHz (`sdkconfig.defaults` / `base.yaml`); low-power cells 40–160 MHz | ✅ `check_parity` bidirectional: ZB source `ZB_CPU_MAX_MHZ`/`ZB_CPU_MIN_MHZ_LOW_POWER` + `CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ`; ESP `cpu_frequency` + ESP1 `min/max_frequency` |
| ED poll (ZB0 3000 / ZB1 5000 ms) | — | ✅ `check_parity`: scan `firmware-zigbee/main` keep_alive constants and compare with `variants.*.keep_alive_ms` |
| Zigbee channel 15 / AP channel 1 / 20 MHz / DTIM 1 | — | ⚠️ `check_parity` only checks these values exist and are self-consistent in `experiment.yaml`; the **actual settings** on coordinator and router still rely on on-site confirmation (CV-16/17) |

## 3. Expected Power Mechanisms (write the prediction first, then look at the data)

Writing the prediction is to **prevent making up a story after the fact**: if the data does not match the prediction, you must explain "why the mechanism judgment was wrong", not change the prediction.

| Cell | Expected magnitude | Dominant mechanism | Falsifiable observation |
| --- | --- | --- | --- |
| **ZB0** | tens of mA | MCU at 160 MHz always-on + radio always-on + poll every 3 s | average current roughly linear in poll period; <1 mA share ≈ 0 |
| **ZB1** | sub-mA – several mA | light sleep + DFS (40–160 MHz) dominant; residue = poll (5 s) + TX per report + BME680 heater every 60 s | <1 mA share > 50%; after moving poll to 30 s the average current drops |
| **ESP0** | tens of mA | MCU always-on + Wi-Fi always receiving (`power_save_mode: none`, radio always-on) | same order as ZB0; difference mostly from RF duty cycle and frame length |
| **ESP1** | sub-mA – several mA | modem sleep + auto light sleep + DFS (40–160 MHz); residue = DTIM wake (102.4 ms × 1) + each report | <1 mA share > 50%; after DTIM1→DTIM3 the current drops clearly (official same-basis 1.342 mA → 0.651 mA order) |
| **ESP1b** | pilot, look at "energy per report" | each wake (`run_duration: 10s`): boot + association + DHCP + sample + report, remaining 50 s deep sleep (board-level 15 µA order) | energy per report falls non-linearly as `run_duration` shrinks; wakes × fixed cost ≫ deep-sleep current |

**Warning**: if the <1 mA share of ZB1 or ESP1 is < 20%, "sleep" did not engage. Three most common causes: ① USB data cable still attached (USJ lock); ② `rx_on_when_idle` set after `esp_zb_start()`; ③ `power_management: - platform: esp32_power_management` not taking effect (framework/board unsupported). Troubleshoot per [05-runbook.md](05-runbook.md) §6, **do not suspect the meter first**.

## 4. Run Order (10 runs)

| # | Cell | Replicate | run_id example |
| --- | --- | --- | --- |
| 1 | ZB0 | r1 | `2026-12-08-zb0-r1` |
| 2 | ESP0 | r1 | `2026-12-08-esp0-r1` |
| 3 | ZB1 | r1 | `2026-12-08-zb1-r1` |
| 4 | ESP1 | r1 | `2026-12-08-esp1-r1` |
| 5 | ESP1b | r1 | `2026-12-08-esp1b-r1` |
| 6 | ESP1b | r2 | `2026-12-08-esp1b-r2` |
| 7 | ESP1 | r2 | `2026-12-08-esp1-r2` |
| 8 | ZB1 | r2 | `2026-12-08-zb1-r2` |
| 9 | ESP0 | r2 | `2026-12-08-esp0-r2` |
| 10 | ZB0 | r2 | `2026-12-08-zb0-r2` |

The sequence is a palindrome; each paired comparison satisfies ABBA (derivation in [00-protocol.md](00-protocol.md) §5). **Do not reorder**: reordering forfeits the time-drift balance.

## 5. Per-Cell Pre-checks (print and tick off item by item)

**A. Environment and infrastructure (check every cell, 10 s)**

- [ ] AP 2.4 GHz: channel **1**, bandwidth **20 MHz**, DTIM **1** (values finalized and added to `experiment.yaml`, see [00-protocol.md](00-protocol.md) §3.1 G-02)
- [ ] Coordinator channel = **15** (`experiment.yaml environment.zigbee_channel`), join window open
- [ ] On-site temperature/humidity within **25 ± 3 °C** / 40–60 %RH; no wind, no direct light, no people nearby
- [ ] DC source 3.8 V / limit 200 mA, output **off**, ready to connect

**B. Build and flash (check every cell, prevent flashing the wrong variant)**

- [ ] Variant name = this cell (`zb0`/`zb1`/`esp0`/`esp1`/`esp1b`)
- [ ] `git -C firmware-zigbee rev-parse HEAD` or `git -C firmware-esphome rev-parse HEAD` recorded into `meta.json`
- [ ] The config hash output by `idf.py size` / `esphome config` archived before flashing
- [ ] Metering build is **silent** (log/console off)

**C. Data path (all green before unplugging USB)**

- [ ] Join succeeded (Zigbee: device appears in ZHA; ESPHome: API `connected`)
- [ ] **3 consecutive reports** (matching the 3 warmup samples), timestamp spacing 60 s ± 2 s
- [ ] All 4 values present (T/RH/P/gas, gas non-zero)
- [ ] drop/reconnect count = 0

**D. Metering switch (after unplugging USB)**

- [ ] USB data cable unplugged (visual confirmation, including OTG adapter)
- [ ] meter in series on the BAT+ high side, GND single point
- [ ] meter started recording, branch current > 0.1 mA (V3)
- [ ] still producing numbers (wait one more period to confirm)

## 6. Metadata Fields to Record

One `runs/<run_id>/meta.json` per cell, fixed fields (analysis scripts read by these):

| Field | Type | Example | Source |
| --- | --- | --- | --- |
| `run_id` | string | `2026-12-08-zb1-r1` | directory name |
| `variant` | enum | `zb1` | this cell |
| `rep` | int | `1` | replicate ordinal |
| `seq` | int | `3` | ordinal from §4 (used for order analysis) |
| `started_at` / `ended_at` | ISO8601 | `2026-12-08T14:02:11+08:00` | operator |
| `fw_repo` / `fw_commit` | string | `firmware-zigbee` / `d18b2bb` | `git rev-parse` |
| `config_hash` | string | `sha256:…` | build script output |
| `idf_version` / `esphome_version` | string | `v6.1.1` / `2026.11.2` | toolchain |
| `meter` | enum | `ppk2` / `ina228` / `iotpower_cc` | operator |
| `meter_sr_hz` | number | `100000` | meter config |
| `meter_noise_ua` | number | `1.5` | noise floor calibration |
| `v_bat` | number | `3.80` | multimeter/source reading |
| `i_limit_ma` | number | `200` | source current limit |
| `ap_ssid` / `ap_channel` / `ap_bw_mhz` / `dtim` | mixed | `lab-2g` / `1` / `20` / `1` | AP backend |
| `zb_channel` | int | `25` | ZHA |
| `zb_parent` | string | `0x0000` | neighbor table |
| `poll_ms` | int | `5000` (ZB1) / `3000` (ZB0) | firmware constant |
| `env_start` / `env_end` | `{t_c, rh}` | `{23.1, 45}` | on-site thermo-hygrometer |
| `warmup_s` / `window_s` | int | `180` / `600` | contract N-06/N-07 |
| `usb_off_at` | ISO8601 | `2026-12-08T14:11:40+08:00` | operator |
| `reboot_during_run` | bool | `false` | V6 judgment |
| `deps` | array | `[]` | traceability |

`meta.json` is in the same directory as `samples.csv`, `samples.ingest.json`, `reports/`, archived together (see [06-analysis.md](06-analysis.md) §7).

## 7. Relationship to Other Documents

- The "why" of the variant definitions: [00-protocol.md](00-protocol.md) §4
- Tracking and disclosure of each config item: [02-controlled-variables.md](02-controlled-variables.md)
- How to flash and sample concretely: [05-runbook.md](05-runbook.md)
- Empty results table: [08-results-template.md](08-results-template.md)