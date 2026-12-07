# 00 · Experiment Protocol (Zigbee vs ESPHome Power Consumption Comparison)

> **Status**: design contract (v1, 2026-12-07). **This repository has not yet performed a single hardware metering run.** All current/power values in this document are contract values or cited values, not measured results.
> The machine-readable single source of truth is the repository root `experiment.yaml`; this document and `experiment.yaml` must agree item-by-item, and on conflict `experiment.yaml` takes precedence and this document is revised accordingly.

---

## 1. Research Questions

On the same **Seeed XIAO ESP32-C5 + Grove BME680**, with the same sampling/reporting contract and the same BAT supply path, changing only the **networking stack** and the **low-power strategy**, how much do the average current and the energy per report differ within a 10 min window?

| Code | Question | Allowed answer form |
| --- | --- | --- |
| **RQ1** | Under the same reporting contract, is there a resolvable difference in average current and energy per report between the always-on baselines (ZB0 vs ESP0)? | Interval + observed difference + mechanism explanation |
| **RQ2** | What level does the low-power strategy (ZB1 vs ESP1) drive the average current down to? Does each stack's "low power" actually take effect (there is data + a current step-down)? | Interval + effectiveness judgment + mechanism explanation |
| **RQ3** | Within the same protocol, which stack's low-power reduction relative to its own baseline is larger? Can the difference in reduction be explained by observable mechanisms (poll/DTIM/reconnect/sleep depth)? | Reduction interval + mechanism attribution (no ranking of "which protocol is better") |

**Not answered**: battery lifetime, which protocol is "more power saving" (not valid across hardware/AP), long-term (>1 h) drift, long-term gas-sensor stability.

## 2. Hypotheses (Falsifiable)

| Code | Hypothesis | If observed | Falsification condition |
| --- | --- | --- | --- |
| **H1** | Under always-on, the two stacks' average currents are of the same order (both > 10 mA), and the difference comes mainly from RF duty cycle rather than the MCU | Both > 10 mA | Any cell < 5 mA with complete data → H1 wrong, must check whether sleep/clock-down already occurred |
| **H2** | The low-power cells (ZB1/ESP1) can reach the sub-mA order, significantly below the same-build baseline (< 50%) | I_avg(ZB1) and I_avg(ESP1) both ≤ 0.5 × their respective baselines | Any low-power cell ≥ 0.5 × baseline → that cell judged "sleep not effective" (V2 fail), troubleshoot first, no conclusion |
| **H3** | The low-power cell's "low floor" dominates: the share of <1 mA sample points within the window > 50% | Both cells > 50% | Share < 20% → the waveform is sustained high level, the mechanism is not sleep |
| **H4** | Zigbee sleepy residual power comes mainly from ED poll (parent polling); ESPHome light sleep residual comes mainly from DTIM wake-up | Changing the poll period or DTIM changes the current accordingly | Neither sensitive to poll/DTIM → mechanism attribution wrong, go back to the waveform and re-analyze |

Hypotheses H1–H4 only describe observable behavior of "this device, this window", and do not constitute assertions about the external world.

## 3. Numerical Contract (N-xx)

> The full set of 10 runs shares one table; any change to one item = contract version bump + full re-run (see §11).

| ID | Item | Value | Enforcement | Verifier |
| --- | --- | --- | --- | --- |
| N-01 | Sampling interval | **60 000 ms** (60 s) | Zigbee: `EXPERIMENT_SAMPLE_INTERVAL_MS=60000` (generated into `experiment_config.h` from `experiment.yaml`); ESPHome: `update_interval: 60s` | `tools/check_parity.py` |
| N-02 | Reporting interval | **60 000 ms** (60 s, every sample must be reported) | Zigbee: `EXPERIMENT_REPORT_INTERVAL_MS=60000`, firmware **manually sends 4 reports per sample** (does not configure ZCL Configure Reporting); ESPHome: reports all 4 values once every 60 s | Same as above + report continuity check |
| N-03 | Number of values per report | **4**: temperature, humidity, pressure, gas resistance | Both stacks produce 4 values at the same sample point | Same as above |
| N-04 | BME680 oversampling/filtering | forced mode; os_temp **8x**, os_pres **4x**, os_hum **4x**, IIR **3** | Both stacks explicitly write the same set of register values | Register read-back |
| N-05 | Gas heating | **320 °C / 150 ms**, **fired at every sample** (gas at the same sample point as T/RH/P) | Same heater config on both stacks; gas period = sampling interval | `check_parity` + code review |
| N-06 | Warm-up handling (**different between the two stacks**) | **Zigbee**: firmware discards the first **3** samples (= 180 s), does not report them; **ESPHome**: **no firmware-level warm-up**, first report ~60 s after boot, first 3 are **actually sent** but fall outside the analysis window | Zigbee `EXP_WARMUP_SAMPLES` counts and discards; both stacks are uniformly window-trimmed by the analysis side via `--warmup-s 180` | Analysis script + report timestamps (asymmetric analysis in [02-controlled-variables.md](02-controlled-variables.md) §2.5) |
| N-07 | Analysis window | **600 s** (10 reporting intervals) | Analysis script `--window-s 600` | `tools/analyze.py` |
| N-08 | Replication and order | Each cell **n=2**; overall **ABBA palindrome** order (§5) | Fixed run sequence in the runbook | Run log table |
| N-09 | Supply path | **3.8 V ± 0.05 V** via current meter into **BAT+ / BAT−**, **USB data cable disconnected for the whole window** | Wiring photo + criterion V3 (branch current > 0.1 mA) | Runbook checklist |
| N-10 | Log/console | Metering builds **disable** console and log. Zigbee: `CONFIG_LOG_DEFAULT_LEVEL_NONE=y` + `CONFIG_ESP_CONSOLE_NONE=y`. ESPHome: **completely omit the `logger` component** (no `logger:` block appears in the config file); `logger: {level: NONE, baud_rate: 0}` only as a fallback when omission is impossible, and it must be recorded in the deviation table | Fixed build variant | Config review + `check_parity` |
| N-11 | Zigbee channel and poll | Coordinator channel fixed at **15** (`experiment.yaml environment.zigbee_channel`); ED poll (`keep_alive`): ZB0 **3000 ms**, ZB1 **5000 ms** (written into `experiment.yaml` and verified against source constants by `check_parity`, see §3.1 G-01) | Coordinator settings + firmware constants | Runbook metadata |
| N-12 | Wi-Fi environment | 2.4 GHz, **20 MHz**, **DTIM=1** (`environment.dtim`); AP channel fixed at **1** and recorded (written into `experiment.yaml`; `environment AP/DTIM` verification passed, see §3.1 G-02) | AP backend settings + metadata | Runbook metadata |
| N-13 | Environment | **25 ± 3 °C** (`environment.ambient_c: 25`), 40–60 %RH, no wind, sensor ≥ 5 cm from board/body | On-site thermo-hygrometer + placement marker | Environment log table |
| N-14 | Meter | ≥ 1 s sampling interval; prefer PPK2; µA-level reading requires PPK2 or INA228 | Select meter per [01-hardware.md](01-hardware.md) §4 | Metadata `meter` |
| N-15 | Data completeness | Within the 600 s window there should be **10–11** sample events (both ends each counted once), **at least 10**; adjacent gap **≤ 65 s** (60 s ± 5 s); missing 2 (<10) = `VOID`; 0 resets within the window | `python tools\reports_check.py --reports <run>\reports.csv --min-events 10 --max-events 11 --max-interval 65 --cluster-gap 2` | Validity V1 |
| N-16 | Valid duration | Record ≥ 600 s; cumulative meter gaps ≤ 10 s may be trimmed, trimmed duration **≥ 590 s** | Analysis script trims the log | Validity V6 |

**Conversion**: 600 s / 60 s = 10 reporting intervals; 180 s / 3 = 60 s per sample. All three numbers must hold simultaneously; changing one requires changing the other two.

### 3.1 Item-by-Item Mapping to `experiment.yaml`

`experiment.yaml` (schema_version 1) is the machine-readable single source of truth; its generated artifacts are
`firmware-zigbee/main/experiment_config.h`, `firmware-esphome/packages/experiment.generated.yaml`, `generated/parity.json`. Its correspondence with this document:

| Contract | `experiment.yaml` key | Generated-artifact manifestation |
| --- | --- | --- |
| N-01 sampling 60 s | `sensor.sample_interval_s: 60` | `EXPERIMENT_SAMPLE_INTERVAL_MS (60000)` / `exp_sample_interval: "60s"` |
| N-02 reporting 60 s | `report.interval_s: 60`, `report.on_change: false` | `EXPERIMENT_REPORT_INTERVAL_MS (60000)` / `exp_report_interval` |
| N-03 4 values | `report.values: [temperature, humidity, pressure, gas_resistance]` | 4 entities `exp_temperature` / `exp_pressure` / `exp_humidity` / `exp_gas_resistance` |
| N-04 oversampling/IIR | `sensor.oversampling{8,4,4}`, `sensor.iir_filter: 3` | `EXPERIMENT_OS_*`, `EXPERIMENT_IIR_FILTER (3)` / `exp_os_*`, `exp_iir_filter: "3X"` |
| N-05 heater 320/150, every sample | `sensor.heater{temperature_c: 320, duration_ms: 150}` | `EXPERIMENT_HEATER_TEMP_C/DUR_MS` / `exp_heater_*` |
| N-06 warm-up 3 samples | `sensor.warmup_samples: 3` | Zigbee: `EXPERIMENT_WARMUP_SAMPLES (3)`, **actually discarded in firmware**; ESPHome: `exp_warmup_seconds: "180s"` **is only a substitution parameter, the generated package has no filters and no discard logic** |
| N-07 window 600 s | `measurement.window_s: 600`, `settle_before_window_s: 180` | `EXPERIMENT_WINDOW_MS (600000)` / `exp_window` |
| N-08 n=2 | `measurement.replicates: 2` | `exp_replicates: "2"` |
| N-09 3.8 V / BAT / no USB | `hardware.supply{voltage_v: 3.8, entry: BAT, usb_connected: false}` | — (manual execution item) |
| N-10 disable logging | `variants.*.console/log_level: none` (ZB), `variants.ESP*.logger: none` | sdkconfig `CONFIG_ESP_CONSOLE_NONE` / `CONFIG_LOG_DEFAULT_LEVEL_NONE`; ESP side is delivered by **not generating the `logger` component at all** (the semantics of `logger: none` = no `logger:` block in the config) |
| N-11 channel 15 | `environment.zigbee_channel: 15` | — (coordinator-side setting) |
| N-12 DTIM 1 | `environment.dtim: 1`, `wifi_band: 2.4GHz` | — (AP-side setting) |
| N-13 25 °C | `environment.ambient_c: 25` | — (environment record) |
| N-14…N-16 | No corresponding key (meter/completeness/valid-duration are analysis-side contract) | `tools/analyze.py` parameters |

**Status of the supplementary fields** (formerly "gaps"; values are finalized, being written into `experiment.yaml` by coord):

| # | Field | Finalized value | Status |
| --- | --- | --- | --- |
| **G-01** | `variants.ZB0/ZB1.keep_alive_ms` | **3000 / 5000 ms** | ✅ Written into `experiment.yaml`, and verified against source constants by `check_parity` (`zigbee keep_alive constants` = PASS) |
| **G-02** | `environment.ap_channel` / `ap_bw_mhz` | **1 / 20 MHz** | ✅ Written into `experiment.yaml`, `check_parity` `environment AP/DTIM` = PASS; the AP-side actual settings remain an on-site execution item (CV-16) |
| **G-03** | `measurement.order` does not include the ESP1b pilot | pilot fixed at positions 5, 6 | Design decision, not added to yaml: pilot does not go into the main table; its position is executed manually per §5 |

## 4. Design: 2×2 + pilot

### 4.1 Two Factors, Two Levels

| Factor | Level A (baseline / always-on) | Level B (low power) |
| --- | --- | --- |
| **F1 Networking stack** | Zigbee (802.15.4, ED) | ESPHome (Wi-Fi + Native API) |
| **F2 Power strategy** | Radio always on, no PM, no light sleep, CPU **fixed 160 MHz** | Zigbee: `rx_on_when_idle=false` (before `esp_zb_start()`) + PM (light sleep + DFS 40–160 MHz); ESPHome: `power_save_mode: light` + `power_management: - platform: esp32_power_management` |

### 4.2 Four Main Cells + One Pilot

| Cell | Combination | Definition | Included in 2×2 |
| --- | --- | --- | --- |
| **ZB0** | Zigbee × baseline | ED, radio always on, PM off, poll 3000 ms, CPU **fixed 160 MHz** (`CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160`) | ✅ |
| **ZB1** | Zigbee × low power | sleepy ED: `rx_on_when_idle=false` set before start + PM (light sleep + DFS), poll 5000 ms, CPU 40–160 MHz | ✅ |
| **ESP0** | ESPHome × baseline | `power_save_mode: none`, no power management, CPU **fixed 160 MHz** (`cpu_frequency: 160MHz`) | ✅ |
| **ESP1** | ESPHome × low power | `power_save_mode: light` + `platform: esp32_power_management` (automatic light sleep + DFS), CPU 40–160 MHz | ✅ |
| **ESP1b** | ESPHome × deep sleep | Wake every 60 s (run 10 s / sleep 50 s) → sample → report → deep sleep; **pilot, energy-only, not in the 2×2** | ❌ pilot |

**Why ESP1b is listed separately**: deep sleep requires a fresh boot + reassociation with the AP on every wake, so its energy structure (fixed wake-up cost × count) is not comparable with light sleep (continuously online, periodic wake). Putting it into the 2×2 would disguise "sleep-architecture difference" as "protocol difference". It only answers "what order of magnitude the ESPHome side reaches using a deep-sleep architecture".

**Why the two factors are split this way**: what actually determines the µA level is "whether it can sleep", not "which protocol is used". The 2×2 measures the "protocol effect" once in the baseline row and once in the low-power row, thereby separating "protocol effect" from "sleep effect"; measuring only one diagonal (ZB0 vs ESP1) would mix the two together — the reference project mixed them exactly this way, see [04-reference-audit.md](04-reference-audit.md) R-01/R-14.

### 4.3 PM Settings for the Low-Power Cells (Same Set of Bounds on Both Stacks)

The two low-power cells use the **same frequency bounds 40–160 MHz** and enable light sleep (i.e., "DFS + light sleep" as a single overall low-power strategy):

- Zigbee (ZB1): `esp_pm_config_t {.max_freq_mhz = 160, .min_freq_mhz = 40, .light_sleep_enable = true}`, configured **before** `esp_zb_start()` (802.15.4 registers the light-sleep hook during driver initialization).
- ESPHome (ESP1, 2026.11 platform syntax):

  ```yaml
  power_management:
    - platform: esp32_power_management
      enable_light_sleep: true
      min_frequency: 40MHz
      max_frequency: 160MHz
  ```

**Why DFS and light sleep are combined into one factor**: these two knobs always appear together in real firmware (turning on PM simultaneously yields clock-down and automatic light sleep), and splitting them into "two variables" would produce a 2×2×2 design, which this experiment does not have the sample size for (n=2 per cell). So the contract defines the "low-power strategy" as a single composite factor = **{CPU 40–160 MHz DFS} + {light sleep}**, and both stacks take the **same frequency bounds**, keeping "protocol" the only dimension being compared.

**Therefore the low-power cells must not be written as "fixed frequency + light sleep"** either: that would exclude the DFS savings from the "low-power strategy", contradict the variant definitions in `experiment.yaml`, and understate the low-power cells' benefit. The baseline cells (ZB0/ESP0) are **fixed 160 MHz, no PM** (`CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160` in `firmware-zigbee/sdkconfig.defaults`, `cpu_frequency: 160MHz` in `firmware-esphome/common/base.yaml`) — that is exactly what "baseline vs low power" compares.

**Cost (must be disclosed)**: the low-power cells' reduction includes both "clock-down" and "sleep" parts and cannot be wholly attributed to "sleep depth". To separate them requires an additional frequency-sweep experiment (not in this contract; see the analogous note at [07-limitations.md](07-limitations.md) L-01).

## 5. Run Order: ABBA Palindrome (n=2)

The 10 runs execute in the fixed order below. The sequence is a **palindrome** (the same cell read forward and backward), so each adjacent pair's time drift appears once in each direction:

> **Aligned with `experiment.yaml`**: the 8 main-table runs are **strictly equal** to `measurement.order` (ZB0, ESP0, ZB1, ESP1, ESP1, ZB1, ESP0, ZB0). The two ESP1b pilots are inserted at positions 5 and 6 (i.e., between ESP1-r1 and ESP1-r2): without changing the main-table relative order, and keeping the whole sequence a palindrome (run k and run 11−k are the same cell).

| # | Cell | Replicate | Note |
| --- | --- | --- | --- |
| 1 | ZB0 | r1 | Sequence start |
| 2 | ESP0 | r1 | Interleaved insertion to avoid same-protocol back-to-back runs |
| 3 | ZB1 | r1 | |
| 4 | ESP1 | r1 | |
| 5 | ESP1b | r1 | pilot, sandwiched between ESP1s for same-wifi-condition comparison |
| 6 | ESP1b | r2 | |
| 7 | ESP1 | r2 | |
| 8 | ZB1 | r2 | |
| 9 | ESP0 | r2 | |
| 10 | ZB0 | r2 | Sequence end |

Pairwise ABBA verification:

- Pair (ZB0, ZB1): `ZB0(r1) → … → ZB1(r1) → … → ZB1(r2) → … → ZB0(r2)` = **A B B A** ✅
- Pair (ESP0, ESP1): `ESP0(r1) → … → ESP1(r1) → … → ESP1(r2) → … → ESP0(r2)` = **A B B A** ✅
- Overall palindrome: run k and run 11−k are the same cell ✅

**Allowed exception**: if a run is voided (§7), the replacement run must be inserted at the **symmetric position of the same cell** (i.e., re-run in place of the original), and must not be appended to the tail — appending would break the palindrome and reintroduce time bias. If symmetric replacement is impossible, record `BREAK-PALINDROME` in the deviation log and downgrade the conclusion to "unbalanced order, reference only".

**Per-run time budget**: warm-up 180 s + window 600 s + rewire/join ≈ 15 min/cell → 10 runs ≈ 2.5 h (excluding troubleshooting). Complete within a single day; crossing days requires re-recording the environment and treating them as different sessions.

## 6. Single-Run Timeline

Standard path (warm-up already naturally consumed during the USB troubleshooting phase):

| Relative time | Event | Recorded items |
| --- | --- | --- |
| T−∞ | Flash (USB in place), join/connect to HA, 3 consecutive reports confirmed | Firmware commit, config hash, join time |
| T−180 s | Last USB-phase report; no more serial reads after this | — |
| T−0 | Unplug USB → connect BAT (via meter) → confirm still reporting | `t_usb_off`, `v_bat` |
| T+0 | Start meter capture 600 s | `run_id`, `meter`, `sample_rate` |
| T+600 s | Stop capture, export/normalize, power down | `samples.csv` + `samples.ingest.json` paths, event count |
| T+610 s | Reboot / switch to next cell | Deviation log |

Abnormal path (reset caused by power switchover):

| Relative time | Event |
| --- | --- |
| T+0 | Meter starts recording (total duration **780 s**) |
| T+0…180 s | Warm-up segment: not included in statistics. After reboot Zigbee re-discards 3 samples (no reports in this segment); ESPHome **keeps reporting normally** (those data are just trimmed by the analysis side) |
| T+180…780 s | Analysis window 600 s |

Three pieces of evidence for judging "did a reset occur": whether a new `device_announce`/short-address change appears on the Zigbee side; whether the HA entity went `unavailable` and then recovered; whether a boot line appears in the ESPHome API log. Any hit → take the abnormal path.

## 7. Validity Criteria

A run enters statistics only when **all of V1–V6 pass**; otherwise it is marked void (`VOID`) with a reason recorded — **never** "record it first and decide later".

| Code | Criterion | Pass condition | Meaning of failure |
| --- | --- | --- | --- |
| **V1** | Data path | **≥10** sample events within 600 s (window ends each counted once → 10–11 events); adjacent gap **≤ 65 s**; missing 2 (<10) = fail | Data path broken → the current figure for that run is meaningless (the reference project C1's 18–28 mA was misread this way) |
| **V2** | Low power effective | Two layers: ① **run-level (`analyze.py` automatic)**: baseline cells `median(I) > 10 mA`; low-power cells `median(I) < 5 mA` **and** `p99 > 20 mA`. ② **cross-cell (manual/script comparison at aggregation)**: low-power cell `I_avg ≤ 0.5 ×` same-build baseline | Did not enter sleep (USB in place / PM not on / rx not off) |
| **V3** | Supply path | USB data cable disconnected; metering branch current > 0.1 mA (proves current actually passes through the meter) | Meter is measuring "charging current" or "nothing at all" |
| **V4** | Environment stability | Within window \|ΔT\| ≤ **1.5 °C**, \|ΔRH\| ≤ **5 %RH** | Environmental drift enters current as sensor-heating/humidity changes, making cells laterally incomparable |
| **V5** | Meter resolution | I_avg ≥ **20 ×** meter noise floor | Resolution insufficient → only write "below X (upper bound)", no point value |
| **V6** | No disturbance | 0 resets, 0 announce storms, 0 OTA/flash within window; data duration ≥ 590 s | Reset/reconnect inflates the mean, must void the entire segment |

**Judgment order**: V3 → V1 → V6 → V4 → V2 → V5. If an earlier one fails, no need to compute the later ones.

## 8. Deviation Log

Every departure from the contract or unplanned event must be recorded (written into [08-results-template.md](08-results-template.md) §5, synced to `runs/<run_id>/deviations.md`). An empty table = claiming "zero deviation", which requires a signature.

| Field | Example value | Rule |
| --- | --- | --- |
| `time` | `2026-12-08T14:32+08:00` | Local time, with timezone |
| `run_id` | `2026-12-08-zb1-r1` | Matches the directory name |
| `kind` | `ENV` / `POWER` / `DATA` / `ORDER` / `METER` / `FW` / `PROC` | Controlled vocabulary |
| `what` | `Room temperature rose 2.1 °C within 30 min` | The phenomenon, with numbers |
| `contract_ref` | `N-13` / `V4` | The contract or criterion violated |
| `impact` | `I_avg possibly ~0.3 mA high (estimate)` | Must be an estimate only, must be labeled "estimate" |
| `action` | `void and rerun` / `keep and annotate` / `downgrade to reference` | Choose one of three, must not be left blank |
| `by` | `docs-writer` | Recorder |

Deviation classification and default disposition:

| kind | Typical event | Default action |
| --- | --- | --- |
| `ENV` | Window opened / AC on / person approaches | Exceeds V4 → void and rerun; not exceeded → keep and annotate |
| `POWER` | USB forgotten plugged in, battery voltage droop | Always void and rerun |
| `DATA` | Missing reports, duplicate reports, HA restart | V1 fail → void |
| `ORDER` | Not in ABBA order | Record `BREAK-PALINDROME`, downgrade conclusion |
| `METER` | Range switch, sample-rate change, dropout | Depends on gap duration: >10 s void |
| `FW` | Wrong variant flashed, config drift | Always void and rerun |
| `PROC` | Two changes made at once | Always void and rerun (violates single-variable) |

## 9. Statistics and Reporting Conventions

**n=2, therefore report intervals only; do not fabricate confidence intervals.**

1. Two values per cell → report **`[min, max]`** and midpoint `mean = (x₁+x₂)/2` (midpoint is reference only, not called "mean ± standard deviation").
2. Two-cell comparison → report the **conservative difference interval**: `Δ = [min(B) − max(A), max(B) − min(A)]`. If the interval crosses 0, write "two replicates are insufficient to resolve (interval crosses 0)".
3. **Forbidden**: t-test, p-value, confidence interval, error bars, ±σ, "significant", and similar words. With n=2 these statistics' premises do not hold; writing them is fabricating precision.
4. Significant digits: current `0.01 mA`; energy `0.1 mJ`; percentage `1%`; battery lifetime **not reported** (§10).
5. Every number must be traceable to `runs/<run_id>/reports/metrics.json`. What appears in the report is a citation, not a recomputation.
6. Metric definitions and formulas: [06-analysis.md](06-analysis.md) §2.

**Statement template** (copy the structure, substitute the numbers):

> In a 600 s window, n=2, ABBA order, ZB1's energy per report is `[a, b]` mJ, ZB0's is `[c, d]` mJ; observed difference `Δ = [..]` mJ/report (interval does not cross 0 / crosses 0). Mechanistically attributable to <poll period / DTIM wake-up / association overhead>, supported by <waveform low-floor share / parameter sweep>.

## 10. Conclusion Boundaries

The following four are hard boundaries; crossing any of them voids the conclusion:

1. **Do not extrapolate battery lifetime.** A 10 min window + a single supply-voltage droop cannot infer "a 2000 mAh battery lasts X days": missing self-discharge, missing temperature coefficient, missing DC-DC efficiency curve, missing long-term drift. Any lifetime figure may only be written as "a **nominal value** linearly extrapolated from this window's average current, not constituting a lifetime prediction", and must be placed in a separate column from the conclusion.
2. **Do not extrapolate to other hardware.** Conclusions hold only for "this XIAO ESP32-C5 + this BME680 + this AP + this coordinator".
3. **Do not claim "one protocol is more power saving".** What may be written is "on this device, under this contract, in this window, the energy difference between cell A and cell B is …, and the mechanism is …". Stack version, parent implementation, and AP firmware all change the result.
4. **Do not write "not measured" as "none".** ESP1b covers only one wake-up cadence; when sub-µA resolution is insufficient, write "below the meter noise floor (upper bound X µA)", not "about 0 µA".

## 11. Change Control

| Change type | Handling |
| --- | --- |
| Change any of N-01…N-16 | Contract version bump (v1 → v2), `experiment.yaml` synced, **full 10-run rerun**; "rerun only the two affected cells" is not allowed (time drift pollutes cross-cell comparison) |
| Change criterion thresholds (V1–V6) | Must be changed **before** seeing the data; changing thresholds after seeing data = post-hoc tuning, must be recorded in the deviation table and the conclusion downgraded |
| Add a cell | Only pilots may be appended, and they do not participate in the main conclusion; a new main cell requires rebuilding the 2×2 and re-ordering |
| Change the meter | Allowed, but the existing cells must be re-measured once with the same-table meter to bridge (`METER-BRIDGE` record) |

## 12. Related Documents

- Hardware and power path: [01-hardware.md](01-hardware.md)
- Controlled-variable item table and mechanism differences: [02-controlled-variables.md](02-controlled-variables.md)
- Variant build and run matrix: [03-matrix.md](03-matrix.md)
- Reference-project error audit (origin of every rule in this document): [04-reference-audit.md](04-reference-audit.md)
- Runbook (copyable commands): [05-runbook.md](05-runbook.md)
- Metrics and statistics: [06-analysis.md](06-analysis.md)
- Limitations: [07-limitations.md](07-limitations.md)
- Results template: [08-results-template.md](08-results-template.md)