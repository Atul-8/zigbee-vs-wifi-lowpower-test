# 02 · Controlled Variables

> **Principle**: what can be forced identical is forced by config/code and checked by script; **what cannot be fully made identical must be quantified and disclosed, never pretend it was eliminated**.
> Every item in this document corresponds to a contract code (N-xx) in [00-protocol.md](00-protocol.md) §3.

---

## 1. Item-by-Item Table

| ID | Variable | Contract value | How enforced | Verified by | Consequence of deviation |
| --- | --- | --- | --- | --- | --- |
| **CV-01** | Dev board | XIAO ESP32-C5 (ESP32-C5HR8), the same board | Same board throughout; board serial / silkscreen photographed and archived | Runner (first-article check) | Changing boards = changing LDO/charging-IC quiescent current, cross-cell incomparable |
| **CV-02** | Sensor | The same Grove BME680, same board, same position | Do not change the sensor; record the module batch silkscreen | Runner | Sensor differences (os and heater consistency) enter gas resistance and self-heating |
| **CV-03** | Wiring | SDA=GPIO10, SCL=GPIO9, 3V3, GND; I2C 100 kHz; address `0x76` | Both stacks explicitly hard-coded (see [01-hardware.md](01-hardware.md) §2); compared by `check_parity` | `tools/check_parity.py` | Different pins/rates → different bus current and sampling duration |
| **CV-04** | OS / SDK | Zigbee: ESP-IDF v6.1.x + esp-zigbee-lib 2.x; ESPHome: fixed version (written into `firmware-esphome/requirements.txt`) | Version written into the build script; metadata records `idf_version` / `esphome_version` | reviewer | Version upgrade changes PM and Wi-Fi power-saving defaults; cross-version data must not be mixed |
| **CV-05** | BME680 oversampling | `os_temp=8x`, `os_pres=4x`, `os_hum=4x` | Both stacks write the same `bme68x_conf` fields / same YAML parameters | `check_parity` + register read-back | Higher oversampling → longer measurement (per-measurement energy and self-heating both change) |
| **CV-06** | BME680 IIR filter | `filter = 3` (coefficient 3) | Same as above | `check_parity` | Different IIR → different reading smoothness, but **does not** affect current; it affects gas settling time |
| **CV-07** | Gas heating | **320 °C / 150 ms, fired at every sample** | Same heater config on both stacks; gas period = sampling interval | `check_parity` + code review | This is the variable easiest to miss in this experiment: the reference project's ESPHome uses 300 °C/100 ms, Zigbee uses 320 °C/150 ms, and gas periods 60 s vs 300 s (see [04-reference-audit.md](04-reference-audit.md) R-03/R-04). A single firing is on the mJ order, but a 5× period difference directly changes average current |
| **CV-08** | Sampling interval | **60 000 ms** | Zigbee `EXPERIMENT_SAMPLE_INTERVAL_MS=60000` (generated from `experiment.yaml`); ESPHome `update_interval: 60s` | `check_parity` | Different period → different measurements-per-day, energy naturally differs |
| **CV-09** | Reporting interval | **60 000 ms** (report every sample, even when the value is unchanged) | Zigbee `EXPERIMENT_REPORT_INTERVAL_MS=60000`; firmware **manually sends 4 reports** per sample (does not configure ZCL Configure Reporting; ZHA may still push it separately); ESPHome pushes 4 values every 60 s | `check_parity` + report continuity | Reporting interval is the main driver of RF duty cycle; inconsistent → the whole table void. If ZHA's Configure Reporting adds extra reports, they must be counted and recorded within the window |
| **CV-10** | Number of values per report | **4** (T / RH / P / gas) | Both stacks use the same payload structure | `check_parity` | 4 vs 3 values → different frame length (see §2.2) |
| **CV-11** | Warm-up handling (different between the two stacks) | **Zigbee**: firmware discards the first 3 samples (180 s); **ESPHome**: does not discard, first report ~60 s after boot, first 3 actually sent but fall outside the analysis window | Zigbee `EXP_WARMUP_SAMPLES` counts and discards; both stacks uniformly trimmed by the analysis side via `--warmup-s 180` | `tools/analyze.py` + report timestamps (V1) | Without window trimming → ESPHome's power-on transient enters the mean; with trimming, both stacks have 10–11 events in the window (see §2.5) |
| **CV-12** | Log / console | Metering builds **disable**: Zigbee side `CONFIG_LOG_DEFAULT_LEVEL_NONE=y`, `CONFIG_ESP_CONSOLE_NONE=y`; ESPHome side `logger` disabled uniformly by the generated package, **variant files must not contain `logger`/`web_server`/`ota`** (appearing = `check_parity` FAIL) | Separate sdkconfig (`sdkconfig.defaults.zb0/.zb1`) and variant YAML (see [03-matrix.md](03-matrix.md) §2); build script only allows silent variants into metering | `tools/check_parity.py` + `firmware-esphome/scripts/check_variants.py` + `esphome config` expansion result + reviewer | Logging prints one line every 60 s + USJ driver always on = extra mA-level overhead and PM lock; **and USJ in place blocks light sleep** |
| **CV-13** | USB | Data cable **disconnected for the entire run** (within the metering window) | Physically unplug before the run; V3 criterion requires branch current > 0.1 mA | Runner + V3 | USB in place = light sleep cannot enter + supply goes via VBUS (official 375 µA vs 15 µA, see [01-hardware.md](01-hardware.md) §3.3) |
| **CV-14** | Power supply | **3.8 V ± 0.05 V**, BAT+ / BAT−, 200 mA current limit, the same source | Record open-circuit voltage before each cell; same source throughout | Runner (metadata `v_bat`) | Different voltage → `∫VI dt` incomparable; low voltage triggers BOD reset (V6 fail) |
| **CV-15** | Environment | **25 ± 3 °C** (`experiment.yaml environment.ambient_c`), 40–60 %RH, no wind, no direct light | On-site thermo-hygrometer recorded every 10 min; V4 criterion | Runner + V4 | Temperature drift changes BME680 self-heating balance and LDO efficiency; humidity drift changes post-heating readings |
| **CV-16** | AP (Wi-Fi) | 2.4 GHz, **20 MHz**, **DTIM=1** (`experiment.yaml environment.dtim`), no TWT/power-save proxy; **AP channel fixed at 1 and recorded** (`experiment.yaml environment.ap_channel: 1`, `ap_bw_mhz: 20`, `check_parity` `environment AP/DTIM` verification already passed) | Router backend screenshot archived; metadata recorded | Runner (metadata `ap_channel`/`dtim`) | DTIM is the direct determinant of the ESPHome light-sleep wake-up period: the official average current at DTIM3 is about half of DTIM1 (1.342 mA → 0.651 mA order); if changed mid-run, the whole ESP1 batch is void |
| **CV-17** | Zigbee channel | Coordinator channel fixed at **15** (`experiment.yaml environment.zigbee_channel`), unchanged for the full run set | Fixed in the ZHA settings page; metadata records `zb_channel` | Runner | Changing channel = changing interference environment; overlapping the Wi-Fi channel raises retransmission rate |
| **CV-18** | Role / topology | Zigbee: ED directly connected to coordinator (no routing); ESPHome: STA directly connected to the same AP | After join, confirm the parent is the coordinator (neighbor-table entry with short address 0x0000) | Runner (metadata `parent`) | Relayed via a router → one extra hop, one extra wake, power structure completely different |
| **CV-19** | CPU frequency / DFS | Baseline cells (ZB0/ESP0) **fixed 160 MHz** (no PM); low-power cells (ZB1/ESP1) **40–160 MHz** (min 40 / max 160) | Zigbee `esp_pm_config_t{.min_freq_mhz=40,.max_freq_mhz=160,.light_sleep_enable=true}` (before `esp_zb_start()`); ESPHome `power_management: - platform: esp32_power_management` + `min_frequency: 40MHz` + `max_frequency: 160MHz` | `check_parity` (machine check: ZB-side source constants `ZB_CPU_MAX_MHZ=160` / `ZB_CPU_MIN_MHZ_LOW_POWER=40` and `CONFIG_ESP_DEFAULT_CPU_FREQ_MHZ=160`; ESP-side `common/base.yaml` `cpu_frequency: 160MHz` and ESP1 `min_frequency: 40MHz` / `max_frequency: 160MHz`; all compared against `experiment.yaml` `variants.*.cpu_min_mhz/cpu_max_mhz`) + reviewer | **DFS and light sleep are the same low-power-strategy factor**, not split into a second variable (see [00-protocol.md](00-protocol.md) §4.3); if the two stacks' frequency bounds differ, "clock-down difference" mixes into "protocol difference" and cannot be attributed |
| **CV-20** | Report addressing / retry | Zigbee explicitly addresses the coordinator `0x0000`/EP1 (does not rely on the binding table); both stacks fix the retry count | Fixed in code; not runtime-adjustable | reviewer | Relying on the binding table → possible zero reports (the reference project C1 failure cause); different retry counts → different energy on failure |
| **CV-21** | Firmware source | Each cell records `git rev-parse HEAD` (umbrella + submodules) and config hash | Printed/written to `runs/<id>/meta.json` before the run | Runner | Wrong variant flashed is the most frequent accident; data without commit is not reproducible |
| **CV-22** | Time sync | No NTP/SNTP; neither stack does SNTP polling | Delete the `sntp`/`time` component from the config | reviewer | SNTP periodically wakes the network stack, a several-mA-level hidden overhead |

**Verification division of labor**:

- `tools/check_parity.py` is responsible for the machine comparison of CV-03/05/06/07/08/09/10 (`experiment.yaml` → the generated Zigbee header `firmware-zigbee/main/experiment_config.h` / ESPHome package `firmware-esphome/packages/experiment.generated.yaml`), and additionally verifies CV-12 (`CONFIG_ESP_CONSOLE_NONE` / `LOG_DEFAULT_LEVEL_NONE`; ESP variants must not contain `logger`/`web_server`/`ota`) and the ESP variant power strategy (ESP0 = `none` + no PM; ESP1 = `light` + `power_management` platform + `enable_light_sleep: true`; ESP1b = `deep_sleep` and must not stack light sleep on top).
  **It covers but does not equal on-site correctness**: CV-16/17 (AP channel/bandwidth/DTIM, Zigbee channel) is now verified for consistency between the `experiment.yaml` recorded values and the ZB keep_alive source constants, but **cannot verify whether your router/ZHA is actually set to that value** — that layer still relies on on-site screenshots and metadata.
**It does not cover at all**: CV-11 (Zigbee firmware discards are fixed in code, ESPHome has no discard; both stacks rely on analysis-side trimming), CV-13/14 (USB disconnect, actual voltage), CV-18 (parent node), CV-21 (commit record) — these rely only on metadata and on-site checks.
- `firmware-esphome/scripts/check_variants.py` + `esphome config` is responsible for the ESP-side static check of CV-12/19 (the three metering variants must not contain logger/web_server/ota; differences only allowed in power strategy and deep_sleep).
- `reviewer`  is responsible for the static check of CV-04/12/19/22 and "whether this item actually exists in the config".
- The runner is responsible for the on-site execution and metadata recording of CV-01/02/11/13/14/15/16/17/18/21.

## 2. Mechanism Differences That Cannot Be Fully Made Identical (Must Disclose, Never Pretend Eliminated)

The four differences are **architecturally inherent** and cannot be removed by config. The uniform handling is: **quantify + state the direction + qualify in the conclusion**.

### 2.1 Different Protocol Stack and Sleep Primitives

| Dimension | Zigbee (802.15.4 ED) | ESPHome (Wi-Fi STA) |
| --- | --- | --- |
| Sleep primitive | `esp_pm` light sleep + `rx_on_when_idle=false` (MAC association capability bit, must be set **before** `esp_zb_start()`) | `esp_pm` light sleep + Wi-Fi modem sleep (`power_save_mode: light`) |
| Who decides the wake cadence | Parent (coordinator) indirect queue + ED's own poll period | AP's DTIM beacon + `listen_interval` |
| Association/reconnect | Join once; recovery via rejoin; parent aging 64 min | No reassociation needed per wake (light sleep keeps connection); deep sleep requires reassociation |
| Observable proxy | poll period (`keep_alive` ms) | DTIM × beacon interval (102.4 ms) |

**Disclosure method**: the results table gives both `poll_ms` and `dtim`, and the conclusion paragraph writes "the residual power is mainly determined by <poll/DTIM>, and the two time constants differ (5 s vs 102.4 ms), so the two cells' 'low-floor' shapes are not directly comparable with each other".

### 2.2 Different Frame Length and Air Time

The Zigbee side emits **4 separate ZCL Report Attributes frames** per sample point (T / RH / P / gas one frame each, each carrying only 1 attribute; the publish loop in `firmware-zigbee/main/zigbee_env.c` calls `report_attr()` once per quantity, with a comment reading "One attribute + one report per quantity"), while the Wi-Fi side sends **one** message carrying 4 fields (including the 802.11 MAC header, QoS/encryption overhead, and keepalive ACK/Beacon interaction). So **with the same 60 s reporting cadence, the air-time shape differs**: Zigbee is 4 short frames, ESPHome is 1 long frame.

> Impact on analysis: `tools/analyze.py` / `reports_check.py` uses **2 s clustering** (`REPORTS_CLUSTER_GAP_S = 2.0`) to count these 4 temporally adjacent frames as **1 sample event**, so the "10–11 sample events within the window" criterion holds for both stacks; do not count 4 frames as 4 events, nor conclude from this that Zigbee's report rate is higher.

**Disclosure method**: do not give "milliseconds per frame" in the report (not measured); only write in the mechanism explanation that "Wi-Fi single-frame air time is longer than 802.15.4, so even at the same report frequency the energy per report differs", and list it as one candidate (not the only) explanation for the ZB0/ESP0 difference.

### 2.3 Different Reconnect/Rejoin Behavior

| Scenario | Zigbee | ESPHome light sleep | ESPHome deep sleep (pilot) |
| --- | --- | --- | --- |
| After disconnection | rejoin (possible announce storm) | auto-reconnect (no rejoin) | fresh boot + association + DHCP per wake |
| Single cost | seconds + broadcast | seconds | 1–3 s (including DHCP, unless static IP) |

**Disclosure method**: ESP1b's energy **necessarily includes** the association cost of every wake, so it can only be compared against "energy per report" with the same denominator, and cannot be directly compared against light sleep's "average current". The run log records `wake_count` separately.

### 2.4 The poll / DTIM Parameters Are Themselves Energy Knobs

`keep_alive=3000 ms` (ZB0) vs `5000 ms` (ZB1), and `DTIM=1` vs `DTIM=3`, are **part of the definition of the low-power variant**, not "uncontrolled variables". But this also means "the low-power cell saves X% over the baseline cell" mixes two factors — "sleep depth" and "polling frequency".

**Disclosure method**:

1. In [03-matrix.md](03-matrix.md) §3, explicitly write "low-power variant = the combination of three knobs: DFS (40–160 MHz) + light sleep + poll/DTIM", and state that these three knobs are treated as **one** low-power-strategy factor ([00-protocol.md](00-protocol.md) §4.3).
2. If time allows, add a **parameter sweep** (without changing the main table): ZB1 runs 3000/5000/30000 ms once each, ESP1 runs DTIM1/DTIM3 once each, as mechanism evidence (corresponding to hypothesis H4), listed separately, not in the 2×2.

### 2.5 Asymmetric Warm-up Mechanism: Zigbee Discards Samples, ESPHome Does Not

**Facts** (code takes precedence; do not guess from the config names):

| Stack | Firmware behavior | Evidence |
| --- | --- | --- |
| Zigbee | The first `EXP_WARMUP_SAMPLES = 3` samples are **discarded and not reported** (log `warm-up sample discarded`) | The `warmup_left` branch in `firmware-zigbee/main/experiment_sensor.c` |
| ESPHome | **No firmware-level warm-up**: `exp_warmup_samples` / `exp_warmup_seconds` are only substitution parameters; the generated package has no `filters:` and no skip logic; first report ~60 s after boot | `firmware-esphome/packages/experiment.generated.yaml` (no filters) + its `substitutions` |

**Why this does not affect the fairness of the 600 s window**:

1. **Window starts at 180 s**: both stacks are trimmed by `--warmup-s 180`; ESPHome's first 3 reports (≈60/120/180 s) fall on the window boundary or outside it and do not participate in the mean and energy integral.
2. **Same event count within the window**: both stacks have **10–11 sample events** within the 600 s window (V1), because both report at a 60 s cadence (N-01/N-02).
3. **No boot transient inside the window**: as long as there is no reset inside the window (V6), neither stack has a "just powered on" sample inside the window.

**When the asymmetry bites** (must be written as a risk, not pretended not to exist):

- ESPHome **restarts inside the window**: the boot transient (Wi-Fi association, DHCP, first frame) lands directly inside the window → intercepted by V6 (`meta.reboot_during_run`), whole cell void.
- Zigbee **restarts inside the window**: after rejoin, 3 more samples are discarded → 1–3 fewer events inside the window → V1 (≥10) fails, also void.
- Both stacks **drop offline without restart**: insufficient events → V1 fails.

**Disclosure method**: the results table annotates the two stacks' warm-up difference (Zigbee does not report the first 3 samples / ESPHome actually reports the first 3 but they are trimmed); the conclusion is **forbidden** from writing "the two stacks' warm-up is identical" or "both discard the first 3 samples".

## 3. Disclosure Discipline

| Practice | Judgment |
| --- | --- |
| Give `poll_ms` / `dtim` / `zb_channel` / `ap_channel` / `meter` in the results table | ✅ Must |
| Use the sentence form "mechanistically attributable to …, supported by …" in the conclusion paragraph | ✅ Must |
| Write "the two stacks are fully equivalent, the only variable is the protocol" | ❌ Forbidden (§2 already proves non-equivalence) |
| Write "the difference comes entirely from the protocol stack" | ❌ Forbidden (factor decomposition not done) |
| Write an unquantified difference as "negligible" | ❌ Forbidden; either give a number or write "not quantified" |

Related: [00-protocol.md](00-protocol.md) §7 validity criteria, [06-analysis.md](06-analysis.md) §5 conclusion phrasing, [07-limitations.md](07-limitations.md).