# 05 · Runbook

> **Status**: commands rewritten to match the repo's actual artifacts (`firmware-zigbee/build.ps1`, `firmware-esphome/.venv` + `variants/*.yaml`, `tools/power/*`).
> **Landed**: `experiment.yaml`, `tools/gen_configs.py`, `tools/check_parity.py`, `tools/analyze.py`, `tools/reports_check.py`, `tools/power/{ppk2,iotpower_cc,canonical}.py`, `firmware-esphome` (four variants passed ESPHome 2026.11.2 `esphome config`), `firmware-zigbee` source and `build.ps1`.
> **Unverified**: the Zigbee firmware **has not been compiled** (`idf.py build` not run); the PPK2 capture path **has not been verified on hardware** (`tools/power/ppk2.py` self-describes "NOT verified on hardware"); same for `tools/power/iotpower_cc.py`. For any command not yet field-tested, record the "first execution" result in the deviation table after running it.
> **Discipline**: change only one thing at a time; any operation inconsistent with this document must go into the deviation table ([08-results-template.md](08-results-template.md) §7).

---

## 0. Session Variables (run once each time you open a new window)

```powershell
$Repo   = "E:\_00AE_PROJECR\esp32c5_project\zigbee_application\zigbee_vs_esphome"
$Zb     = "$Repo\firmware-zigbee"
$Es     = "$Repo\firmware-esphome"
$EsCli  = "$Es\.venv\Scripts\esphome.exe"
$Runs   = "$Repo\runs"
$Run    = "2026-12-08-zb1-r1"          # change to the current cell
$RunDir = "$Runs\$Run"
$Variant = "zb1"                        # this cell's firmware variant: zb0 / zb1 / esp0 / esp1 / esp1b
New-Item -ItemType Directory -Force -Path $RunDir | Out-Null
```

ESP-IDF (only the Zigbee side needs it; `build.ps1` will find IDF itself, pass `-IdfPath` explicitly when it can't):

```powershell
. C:\Espressif\tools\Microsoft.v6.1.PowerShell_profile.ps1   # if installed via EIM
idf.py --version
```

## 1. One-time Prerequisites (once per entire session)

### 1.1 Home Assistant / ZHA

- [ ] HA has **ZHA** installed, coordinator online (Settings → Devices & services → ZHA → shows "connected")
- [ ] Coordinator **channel fixed at 15** (`experiment.yaml environment.zigbee_channel`): ZHA → Configure → Radio settings, save and **never change again**
- [ ] Turn off "automatic channel migration" type options (if present)
- [ ] Record: `zb_channel`, coordinator model, HA version → write into [08-results-template.md](08-results-template.md) §2

### 1.2 2.4 GHz AP

- [ ] 2.4 GHz: **channel 1**, bandwidth **20 MHz**, **DTIM = 1**
- [ ] Turn off TWT / power-save proxy / band steering (would push the STA to 5 GHz)
- [ ] 5 GHz and 2.4 GHz on **different SSIDs** (ESPHome connects only to the 2.4 GHz one)
- [ ] Archive the router backend screenshot to `$RunDir\ap-settings.png`
- [ ] Record `ap_ssid` / `ap_channel` / `ap_bw_mhz` / `dtim`

> DTIM is the direct determinant of ESPHome light-sleep wake period. DTIM=1 means every beacon (102.4 ms) may wake; changing to 3 nearly halves the average current, **changing it midway voids the whole batch** ([02-controlled-variables.md](02-controlled-variables.md) CV-16).

### 1.3 Meter and power path

- [ ] Meter selection per [01-hardware.md](01-hardware.md) §4 (low-power cells must use PPK2 or a calibrated INA228)
- [ ] Noise floor calibration (60 s, 10 kΩ load), result written to `meta.json.meter_noise_ua`
- [ ] DC source 3.8 V / limit 200 mA, **output off**
- [ ] BAT+ / BAT− wiring placed but **not powered**; USB data cable still attached (needed for the flash stage)

```powershell
# List PPK2 ports (no capture, probe only; depends on the optional ppk2-api package)
python -m tools.power.ppk2 --list-devices
```

> If there is no PPK2: use the vendor host tool (nRF Connect Power Profiler / Heltec IoT Power host tool) to export CSV, then convert to `samples.csv` via §3G's `tools.power.iotpower_cc` or `tools.power.canonical`. This repo **has no separate capture wrapper script**; the only capture entry points are `tools/power/*`.

### 1.4 Directories and templates

```powershell
Copy-Item "$Repo\docs\08-results-template.md" "$RunDir\notes.md" -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force -Path "$RunDir\reports" | Out-Null

# meta.json must be created from the template: analyze.py only reads it, never generates it
Copy-Item "$Repo\docs\meta-template.json" "$RunDir\meta.json" -ErrorAction SilentlyContinue

```

## 2. Start of Each Session (10 minutes)

```powershell
# 0) three-repo status and version (write into meta)
git -C $Repo rev-parse --short HEAD
git -C $Zb   rev-parse --short HEAD
git -C $Es   rev-parse --short HEAD
git -C $Repo status --short

# 1) environment reading (copy by hand into template §2): thermo-hygrometer at sensor height, 20 cm from the board

# 2) meter probe (see §1.3)
python -m tools.power.ppk2 --list-devices
```

## 3. Single-run Procedure (A → H)

ZB1 is the example; other cells only change `$Variant` and the corresponding commands.

### A. Build

**Zigbee (ZB0 / ZB1)** — use the repo's own script, variants expressed only through the sdkconfig snippet:

```powershell
cd $Zb
.\build.ps1 -Variant $Variant          # zb0 or zb1; build directory build\<variant>\
# only for join troubleshooting (adds console+logs to the firmware, power numbers void):
# .\build.ps1 -Variant $Variant -Debug
```

```powershell
# Gate: confirm PM / console / log all match this cell's variant
Select-String -Path "$Zb\build\$Variant\sdkconfig" -Pattern "CONFIG_PM_ENABLE|CONFIG_FREERTOS_USE_TICKLESS_IDLE|CONFIG_LOG_DEFAULT_LEVEL|CONFIG_ESP_CONSOLE_NONE|CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG"
```

**ESPHome (ESP0 / ESP1 / ESP1b)** — variant files are `variants/esp0-baseline.yaml`, `variants/esp1-light-sleep.yaml`, `variants/esp1b-deep-sleep.yaml`:

```powershell
cd $Es
python scripts\check_variants.py                       # static checks that don't need ESPHome (controlled variables + forbidden items)
& $EsCli config variants\esp1-light-sleep.yaml         # authoritative check (ESPHome 2026.11.2)
& $EsCli compile variants\esp1-light-sleep.yaml
```

**Gate**: in the `esphome config` output you must see `power_save_mode: light`, `update_interval: 60s`, `enable_light_sleep: true`, `min_frequency: 40MHz`, `max_frequency: 160MHz`, and **no `logger` component appears in the expansion** (contract requires complete omission; confirmed all four configs have no logger via `esphome config`, but every variant switch must re-inspect this line, stop if it appears). On the Zigbee side, `sdkconfig` must show `PM_ENABLE=y` (ZB1) or `=n` (ZB0). If you don't see it, stop — don't "flash first, ask later".

### B. Flash (USB attached)

```powershell
# Find the port (XIAO's COM port is the chip's built-in USB-Serial/JTAG)
Get-CimInstance Win32_PnPEntity | Where-Object { $_.Name -match "COM\d+" } | Select-Object Name
```

```powershell
# Zigbee
cd $Zb
idf.py -B build\$Variant -p COM4 flash        # build.ps1 also prints this at the end
```

```powershell
# ESPHome
cd $Es
& $EsCli upload variants\esp1-light-sleep.yaml --device COM4
```

> After flashing the device may stay in ROM download mode (`boot:0x8 DOWNLOAD`). Press the on-board RST or replug USB to reset; do not use DTR/RTS manual pulses .

### C. Join / Connect

**Zigbee (ZB0/ZB1)**

1. HA → Settings → Devices & services → ZHA → **Add device** (coordinator enters permit-join)
2. Power the device, wait for join (a new device appears on the ZHA page)
3. If not within 5 minutes: power-cycle and retry once; two failures → troubleshooting table T2

Record: join time, short address, parent (should be coordinator `0x0000`), `zb_channel`.

**ESPHome (ESP0/ESP1/ESP1b)**

```powershell
# Watch logs over the network API, no USB (critical: don't trigger the USJ lock)
cd $Es
& $EsCli logs variants\esp1-light-sleep.yaml
```

In HA confirm all 4 entities (`exp_temperature` / `exp_humidity` / `exp_pressure` / `exp_gas_resistance`) appear and gas is non-zero. Record: IP, first online time.

### D. Confirm "3 consecutive reports" (the unplug-USB gate)

**Record timestamps one by one** (fill [08-results-template.md](08-results-template.md) §3), spacing per the unified basis: **60 s ± 5 s** (consistent with the default tolerance of `tools/analyze.py` and `tools/reports_check.py`; don't strangle yourself with ±2 s).

| # | Timestamp (local) | Gap (s) | 4 values present | gas>0 |
| --- | --- | --- | --- | --- |
| 1 | | — | ☐ | ☐ |
| 2 | | | ☐ | ☐ |
| 3 | | | ☐ | ☐ |

All three incomplete → **must not unplug USB**, go back to troubleshooting table T6.

> **The two stacks' "first 3 reports" are not the same thing**: the Zigbee firmware discards the first 3 samples (**no reports within 180 s**), so the first report you see is already after 180 s; ESPHome **has no firmware-level warmup** and sends the 1st report ~60 s after boot, so these 3 are **real reports** (only the analysis window starts at 180 s, which will crop them). So on the ESPHome side, don't assume warmup is over just because "data is visible", nor assume the Zigbee side is broken just because "no data yet" — first check whether 180 s hasn't elapsed.

> The pass condition for the whole window is: **≥10 sample events in the window (the 600 s boundary allows 10–11), all adjacent gaps ≤ 65 s** (= 60 s ± 5 s). Missing 2 means `VOID`.

### E. Unplug USB → connect BAT

1. Turn off the DC source output (off before touching wires)
2. Unplug the USB data cable (visual confirmation, including adapters)
3. Put the meter in series on the BAT+ high side; GND single point ([01-hardware.md](01-hardware.md) §3.1)
4. Turn on the DC source 3.8 V / 200 mA
5. Watch the meter: branch current should be > 0.1 mA (V3); also confirm it is still producing numbers (wait one period)
6. Record `t_usb_off`, `v_bat` (multimeter measured)
7. Fill `meta.json` (template: `docs/meta-template.json`): `variant`/`replicate`/`seq`/`meter`/`meter_sr_hz`/`supply_v`/`v_bat`/`usb_off_at`/`env_start`/`env_end`/`fw_commit`; set `window_start_s`/`window_end_s` per the §3F path (standard 0/600, abnormal 180/780)

```powershell
$tOff = (Get-Date).ToString("o"); $tOff | Tee-Object -Append "$RunDir\timeline.txt"
```

> If the device reboots after the switch (HA entity goes `unavailable` then recovers / ESPHome log shows a boot line) → take the **abnormal path** in [00-protocol.md](00-protocol.md) §6: capture 780 s, crop the first 180 s as warmup. Note the two stacks behave differently: Zigbee has **no reports** within 180 s after reboot; ESPHome starts **normal reporting** ~60 s after reboot (these frames will be cropped, but can confirm the data path has recovered).

### F. Start Capture (pick one path first; the two are mutually exclusive)

**Decide the window basis first** — picking wrong causes the "600 s capture but 180 s warmup required" contradiction (only 420 s left in the window, necessarily judged `window_short`):

| Path | When to use | Capture duration | `meta.json` | `analyze.py` args |
| --- | --- | --- | --- | --- |
| **A standard** | after switching to BAT the device **did not reboot**, and §3D's 3 consecutive reports are confirmed; capture starts from "the first report in the window" | **600 s** | `window_start_s: 0`, `window_end_s: 600` | **do not pass** `--warmup-s 180` |
| **B abnormal** | the power switch caused a **reset**, or must start from boot | **780 s** | `window_start_s: 180`, `window_end_s: 780` | may pass `--warmup-s 180` (consistent with meta) |

> `analyze.py`'s window prefers `meta.window_start_s`/`window_end_s`; when both exist, `--warmup-s` no longer affects the window start. So **path A passing 180 won't error but will mislead**, and path B not passing may accidentally "guess right" with the default 180 — fill the pair per the table above.

**A standard path (600 s)**:

```powershell
python -m tools.power.ppk2 `
  --out "$RunDir\samples.csv" `
  --duration 600 `
  --rate 10000 `
  --mode ampere `
  --port COM7
```

**B abnormal path (780 s, first 180 s for cropping)**:

```powershell
python -m tools.power.ppk2 `
  --out "$RunDir\samples.csv" `
  --duration 780 `
  --rate 10000 `
  --mode ampere `
  --port COM7
```

- `--mode source` means "the meter powers the device itself", in which case you must disconnect the external DC source and use `--voltage-mv 3800`; **only one of the two**, written into `meta.json.meter_mode`.
- At the end of capture `samples.ingest.json` is also written (meter model, sample rate, coverage); coverage < 0.98 warns → rerun.

**When there is no PPK2** (baseline cells fine): vendor host tool exports CSV → convert to `samples.csv`:

```powershell
# Heltec IoT Power CC export
python -m tools.power.iotpower_cc --in "$RunDir\meter-export.csv" --out "$RunDir\samples.csv"
# other meters / hand-cleaned CSV
python -m tools.power.canonical --in "$RunDir\meter-export.csv" --out "$RunDir\samples.csv"
```

**Things to do during capture** (only these three):

- [ ] minute 0 record environment once (temperature, humidity)
- [ ] minute 5 record environment once
- [ ] minute 10 record environment once, and record `t_end` in `timeline.txt`

**Things not to do during capture**: don't open the serial port, don't open HA's "reconfigure device", don't run OTA, don't touch the board, don't open/close doors or AC.

### G. Analyze

```powershell
# 1) metrics (reads samples.csv + meta.json)
#    path A (meta 0/600): do not pass --warmup-s
python "$Repo\tools\analyze.py" --run "$RunDir" --window-s 600 --plot
#    path B (meta 180/780): consistent with meta
# python "$Repo\tools\analyze.py" --run "$RunDir" --window-s 600 --warmup-s 180 --plot

# 2) report continuity (if there is reports.csv: exported from coordinator/HA side)
python "$Repo\tools\reports_check.py" --reports "$RunDir\reports.csv" `
  --min-events 10 --max-events 11 --max-interval 65 --cluster-gap 2

# 3) strict mode: exit code 3 if validity fails, for scripting
python "$Repo\tools\analyze.py" --run "$RunDir" --require-valid
```

> `analyze.py` prints a `2000 mAh battery life rough estimate` line. **This value is only an order-of-magnitude reference and must not be written into the conclusion** ([00-protocol.md](00-protocol.md) §10 boundary 1); if cited in the report, it must be written as "a nominal value linearly extrapolated from this window's average current".

### H. Archive and Power Off

```powershell
# Archive check: samples.csv / samples.ingest.json / meta.json / reports four-piece set
Get-ChildItem $RunDir -Recurse | Select-Object FullName,Length
```

1. Turn off the DC source output → disconnect BAT wires → remove the meter
2. Plug in USB (next cell needs to flash)
3. In the corresponding row of [08-results-template.md](08-results-template.md), fill the `samples.csv` and `reports\metrics.json` paths
4. Enter the next cell per the order in [03-matrix.md](03-matrix.md) §4 (**don't skip, don't reorder**)

Final shape of `$RunDir`:

```
runs/2026-12-08-zb1-r1/
├── meta.json                 # 03-matrix §6 fields
├── samples.csv               # canonical samples: time_s,voltage_v,current_a
├── samples.ingest.json       # meter/sample rate/coverage (generated by PPK2 or canonical)
├── meter-export.csv          # meter's native export (kept as-is before conversion, for review)
├── reports.csv               # coordinator/HA-side report timestamps (for V1; note "none" if absent)
├── timeline.txt              # key time points
├── ap-settings.png           # taken once in the first session
├── deviations.md             # deviation record (must exist even if empty)
├── notes.md                  # observation notes (per the 08 template)
└── reports/
    ├── metrics.json
    ├── summary.md
    └── current_vs_time.png   # generated by --plot
```

## 4. Command Quick Reference

| Purpose | Command |
| --- | --- |
| Activate IDF | `. C:\Espressif\tools\Microsoft.v6.1.PowerShell_profile.ps1` |
| List ports | `Get-CimInstance Win32_PnPEntity \| Where-Object { $_.Name -match "COM\d+" } \| Select Name` |
| Zigbee build (recommended) | `cd firmware-zigbee; .\build.ps1 -Variant zb1` |
| Zigbee build (equivalent manual) | `idf.py -B build\zb1 -D IDF_TARGET=esp32c5 -D SDKCONFIG=build\zb1\sdkconfig -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.defaults.zb1" build` |
| Zigbee flash | `idf.py -B build\zb1 -p COM4 flash` |
| Zigbee monitor (**forbidden inside the metering window**) | `idf.py -B build\zb1 -p COM4 monitor` |
| ESPHome static check | `cd firmware-esphome; python scripts\check_variants.py` |
| ESPHome check | `.\.venv\Scripts\esphome.exe config variants\esp1-light-sleep.yaml` |
| ESPHome compile | `.\.venv\Scripts\esphome.exe compile variants\esp1-light-sleep.yaml` |
| ESPHome flash | `.\.venv\Scripts\esphome.exe upload variants\esp1-light-sleep.yaml --device COM4` |
| ESPHome remote log (over API, no USB) | `.\.venv\Scripts\esphome.exe logs variants\esp1-light-sleep.yaml` |
| Meter probe | `python -m tools.power.ppk2 --list-devices` |
| PPK2 capture | `python -m tools.power.ppk2 --out runs\<run>\samples.csv --duration 600 --rate 10000 --mode ampere --port COM7` |
| IoT Power CC ingest | `python -m tools.power.iotpower_cc --in runs\<run>\meter-export.csv --out runs\<run>\samples.csv` |
| Generic CSV ingest | `python -m tools.power.canonical --in runs\<run>\meter-export.csv --out runs\<run>\samples.csv` |
| Analyze (path A, meta 0/600) | `python tools\analyze.py --run runs\<run> --window-s 600 --plot` |
| Analyze (path B, meta 180/780) | `python tools\analyze.py --run runs\<run> --window-s 600 --warmup-s 180 --plot` |
| Report continuity | `python tools\reports_check.py --reports runs\<run>\reports.csv --min-events 10 --max-events 11 --max-interval 65` |
| Contract consistency | `python tools\check_parity.py` (exit code 2 = has PENDING artifacts) |
| Regenerate config | `python tools\gen_configs.py` + `python -m unittest discover -s tools/tests -v` |

## 5. 30-second self-check at the end of each cell

- [ ] `samples.csv` row count ≈ 600 × sample rate (PPK2 10 kS/s → 6e6 rows order; 1 Hz → 600 rows)
- [ ] `samples.ingest.json` exists and coverage ≥ 0.98
- [ ] in `metrics.json`, `valid_s ≥ 590`, `n_reports ≥ 10` (normally 10–11), adjacent gaps ≤ 65 s
- [ ] `frac_below_1mA` computed (low-power cells should be > 50%)
- [ ] `deviations.md` exists (write "none" and sign if no deviations)
- [ ] the template's corresponding row has paths filled, nothing left blank

## 6. Troubleshooting Table

| # | Symptom | Most likely cause | Check | Mitigation |
| --- | --- | --- | --- | --- |
| **T1** | device not enumerated (no COM port) | ① cable is "charge-only" ② USB stuck in download mode, not reset ③ driver/port occupied | try a cable known to pass data; check Device Manager for unknown devices; whether `idf.py -p COM4 flash` reports `Failed to connect` | ① swap cable ② press RST or replug ③ close the program holding the port (`esphome logs`, serial assistant, another `idf.py monitor`) |
| **T2** | ZHA interview fails (add-device timeout / device not appearing) | ① coordinator permit-join not open ② stale network left in device NVS ③ `rx_on_when_idle`/steering logic issue ④ distance/interference | whether the ZHA page shows a "permit join" countdown; whether the device repeatedly announces; whether coordinator channel = 15 | ① reopen permit-join (power on within the 60 s window) ② `idf.py -p COM4 erase-flash` then reflash ③ re-check `esp_zb_set_rx_on_when_idle(false)` is **before** `esp_zb_start()` ([04-reference-audit.md](04-reference-audit.md) R-08) ④ move within 1 m of the coordinator and retry |
| **T3** | ESPHome can't connect to API (`esphome logs` timeout / HA shows unavailable) | ① device on 5 GHz or wrong SSID ② `manual_ip` conflict ③ firewall blocking 6053 ④ device in deep sleep (normal for ESP1b) | find the device in the router's DHCP list; `ping <ip>`; the ESPHome integration entry status in HA | ① confirm the SSID is the 2.4 GHz one ② change to static IP ③ allow 6053/tcp ④ normal for ESP1b, grab a log once within each wake window instead |
| **T4** | meter drift / range-switch glitches / data drops | ① auto-range repeatedly switching between µA↔mA ② host tool handle lost ③ sample rate changed ④ `samples.csv` timestamps not strictly increasing | `samples.ingest.json`'s coverage and sample rate; whether `analyze.py` reports `not strictly increasing` | ① lock the range ② restart the host service, **don't let the device reboot mid-capture** ③ sample rate written into `meta.json`, changed = void ④ re-export and canonicalize, don't hand-sort |
| **T5** | sleep current abnormal (low-power cell current didn't drop, > 0.5 × baseline) | ① USB data cable still attached (USJ lock) ② PM not compiled in / `esp_pm_configure` not called ③ `rx_on_when_idle` set at the wrong time ④ `power_management` platform not effective ⑤ logs/console still on | ① visually + V3 ② `Select-String build\<variant>\sdkconfig -Pattern PM_ENABLE` ③ look at the order around `esp_zb_start()` ④ whether the `esphome config` expansion contains `esp32_power_management` and 40/160 MHz ⑤ whether `CONFIG_LOG_DEFAULT_LEVEL` is `NONE`, whether logger appears in the expansion | eliminate in ①→⑤ order; **change only one thing at a time** and rerun the cell; if still not down → judge the cell `VOID`, write "sleep not effective", **must not** treat it as "this protocol can't be low-power" ([04-reference-audit.md](04-reference-audit.md) R-14) |
| **T6** | data flow broken (zero/missing reports during capture) | ① coordinator-side binding table empty / addressing wrong ② parent packet loss ③ Wi-Fi drop and reconnect ④ device reset ⑤ HA restart | ① whether explicitly addressing `0x0000` ([04-reference-audit.md](04-reference-audit.md) R-09) ② ZHA device `last_seen` ③ ESPHome log boot line ④ align `timeline.txt` with `samples.csv` spikes | any hit → **V1 fails, whole cell void**; fix the data path before measuring power, never allow "zero reports recording current" (R-16) |
| **T7** | device reboots mid-capture (curve shows a boot spike) | ① DC source current limit tripped ② voltage sag ③ watchdog/auto-fallback ④ manually touched a wire | whether `samples.csv` shows an mA→A-level spike; the `v_bat` record; whether firmware has an auto-fallback timebox ([04-reference-audit.md](04-reference-audit.md) R-17) | raise limit to 300 mA (still < 500); shorten the single run; disable auto-fallback; void and rerun this run |
| **T8** | `esphome config` / `idf.py build` fails | ① version mismatch ② missing offline components (build machine no internet) ③ YAML key name wrong | read the full error; `idf.py --version`; `& $EsCli version`; the error line from `python scripts\check_variants.py` | fix per the error; missing components per the offline-provision flow; **don't** delete contract items (PM/logger/60 s) just to get it to compile |
| **T9** | `analyze.py` exit code 3 (`--require-valid` failed) | validity criteria not met | look at `reports\metrics.json`'s `validity.valid` / `validity.reasons[]` / `validity.checks{}` (reason codes like `too_few_events`, `median_above_sleep_threshold`, `window_short`), and the `validity:` line in `reports\summary.md` | go back to §3D/§3F per the `reports_check.py` reason code, fix and rerun, don't bypass `--require-valid`; V3/V4/V6 are not covered here (they are decided by meta.json + manual judgment, see [06-analysis.md](06-analysis.md) §3) |

Meta-rule of troubleshooting: **two consecutive same-root-cause failures → stop, register an ERR card (G3 five-step), don't try a third time.** 

## 7. Wrap-up Check

- [ ] all 10 cells have `samples.csv` or an explicit `VOID` reason
- [ ] all `meta.json` fields complete ([03-matrix.md](03-matrix.md) §6)
- [ ] deviation table has no blank rows, no "to be filled"
- [ ] results table ([08-results-template.md](08-results-template.md)) filled, and **no unmeasured numbers**
- [ ] no extrapolation like "2000 mAh battery life rough estimate" in the conclusion ([00-protocol.md](00-protocol.md) §10)
- [ ] whether `runs/` is committed follows the repo policy (raw data recommended to commit or archive separately, choose one and write into the root README)
- [ ] report to PM: file list + the `run_id` source of every number + unverified items