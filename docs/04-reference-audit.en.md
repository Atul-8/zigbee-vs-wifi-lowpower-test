# 04 · Reference Project Error Audit

> **Audit target**: `E:\_00AE_PROJECR\esp32c5_project\zigbee_application\Temperature_Humidity_HA` (Gitee `waterguy/Temperature_Humidity_HA`, MIT).
> **Audit purpose**: this project is the cautionary precedent for "the same board, the same sensor, the same class of problem". Its problems are not in the data itself, but in the **experimental design**: the conclusions were written as "protocol attributes", when in fact they were "products of the test conditions".
> **Line numbers cited in this document refer to the 2026-12-07 workspace files**, each item can be jumped to and verified in an editor; the cited files are unmodified.

## 0. Citation Abbreviations

| Abbrev | File (relative to the reference project root) |
| --- | --- |
| `PC` | `docs/power-comparison-2026-12-06.md` |
| `HW` | `docs/hardware.md` |
| `RM` | `README.md` |
| `SD` | `sdkconfig.defaults` |
| `KC` | `main/Kconfig.projbuild` |
| `AM` | `main/app_main.c` |
| `ZE` | `components/interface/zigbee_env/zigbee_env.c` |
| `BME` | `components/core/bme680/bme680.c` |

## 1. List Overview

| # | Category | One-liner | Severity | This repo's avoidance |
| --- | --- | --- | --- | --- |
| R-01 | design | USB data cable attached + `esphome logs` capturing serial → USJ blocks light sleep, yet the conclusions are built on this batch of data | **P0** | N-09 / N-10 / V3 |
| R-02 | basis | 17.14 mA labeled as light sleep, while the text admits it is modem-sleep + DFS | **P0** | V2 + [03-matrix.md](03-matrix.md) §3 |
| R-03 | design | using the same firmware's `mode wifi` (MQTT) as the ESPHome comparison | **P0** | two independent firmware repos |
| R-04 | variable | ESPHome 300 °C/100 ms vs Zigbee 320 °C/150 ms | P1 | N-05 / CV-07 |
| R-05 | variable | gas period 60 s vs 300 s | P1 | N-05 (gas = every sample) |
| R-06 | design | baseline build globally `CONFIG_PM_ENABLE=y`, baseline is not "PM off" | P1 | CV-19 / ZB0 explicit `PM=n` |
| R-07 | basis | PM itself +4%, and different builds used as baseline | P1 | same-build baseline + single variable |
| R-08 | implementation | `rx_on_when_idle` changed after join (ineffective) | **P0** | CV-20 + set before start |
| R-09 | implementation | report depends on binding table → zero reports | **P0** | CV-20 explicit addressing 0x0000 |
| R-10 | basis | `keep_alive=3000 ms` used as both "baseline" and "low-power to-tune item" | P2 | N-11 explicit tiers |
| R-11 | statistics | n=1, 1 h, fixed order, mixed periods across 10 h | **P0** | N-08 ABBA + n=2 + deviation table |
| R-12 | hardware | 4.9 V powered via USB/5 V path | **P0** | N-09 + [01-hardware.md](01-hardware.md) §3 |
| R-13 | basis | 10 kHz samples downsampled to 1 Hz aggregation, yet used to judge peaks | P2 | N-14 + peaks only reported under PPK2 |
| R-14 | conclusion | "low power only works for Wi-Fi" — writing test conditions as a protocol attribute | **P0** | [00-protocol.md](00-protocol.md) §10 |
| R-15 | conclusion | extrapolating 2000 mAh battery life from 1 h always-on data | P1 | §10 boundary 1 (no extrapolation) |
| R-16 | basis | C1 zero reports still recorded 18–28 mA, once treated as "sleep holds" | **P0** | V1 hard gate |
| R-17 | implementation | sleepy firmware auto-fallback reboot at 5 min/25 min | P1 | variants without auto-fallback |
| R-18 | docs | `HW:42` says "Zigbee Sleep Device unsupported", `AM:150-188` already implements sleepy | P2 | this document is the evidence chain |
| R-19 | variable | INFO logging + USJ console always on | P1 | N-10 |
| R-20 | environment | results table has no environment column, room-temperature drift invisible | P1 | CV-15 + environment recording |

---

## 2. Item by Item

### R-01 · Measuring "light sleep" with the USB data cable attached (P0)

**What they did**: group B1 (ESPHome + `esp32_power_management` + Wi-Fi PS light) was measured **with the USB data cable attached and `esphome logs` capturing serial**, yielding 17.14 mA, and was used as evidence of "after enabling light sleep".

**Evidence**:

- `PC:43-45`: "**2026-12-07 review correction**: this segment was measured the whole time with the USB data cable attached and `esphome logs` capturing serial; under this condition USJ blocks light sleep……so 'enabling light sleep is clearly lower' only holds **with the data cable disconnected**."
- `PC:123`: `SOC_USB_SERIAL_JTAG_SUPPORT_LIGHT_SLEEP` is **commented out** in `soc_caps.h`; the Kconfig help text of `USJ_NO_AUTO_LS_ON_CONNECTION` states "the USB Serial/JTAG **cannot work under light sleep and after waking up**", and the enable condition of that option includes `PM_ENABLE && ESP_CONSOLE_USB_SERIAL_JTAG_ENABLED && !SOC_USB_SERIAL_JTAG_SUPPORT_LIGHT_SLEEP`.
- `PC:127-128`: the conclusion already concedes "as long as the USB data cable is plugged into the host, the system cannot enter light sleep".
- Code side: `SD:35` `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y` — the console lives on USJ, so "plug in to watch the log" necessarily triggers the above condition.

**Why it is a principled error**: this is the **measurement apparatus changing the measured object**. It is not a precision problem, but "the thing being measured does not exist". And it polluted both groups in the same experiment (the Wi-Fi group was raised, the Zigbee group was never asleep anyway), stripping the 12% difference of its mechanistic explanation.

**This repo's avoidance**:

1. N-09 makes "USB data cable disconnected + BAT-powered" a hard contract, and V3 uses "branch current > 0.1 mA" to prove current actually passes the meter.
2. N-10 metering build disables console/log, so there is no need to plug in to watch logs in the first place.
3. Troubleshooting info is all taken from the **coordinator side / HA side** (ZHA events, ESPHome API logs), not touching the device serial.
4. If a cable must be plugged in for troubleshooting, mark that run `VOID` and record `POWER` in the deviation table.

### R-02 · 17.14 mA called light sleep (P0)

**Evidence**:

- `PC:69`: table row B1's "config" column reads `ESPHome + esp32_power_management(light sleep) + Wi-Fi PS light`, value column `17.14 mA`.
- `PC:82`: the same document later writes "**B1's 17.14 mA is actually modem-sleep + DFS, not light sleep.**"
- `PC:116`: "B1 clearly enabled `esp32_power_management` + light sleep, yet only reached 17 mA, an order of magnitude from the official 1.3 mA."
- `PC:131`: the reasoning again confirms B1 = modem-sleep + DFS.

**Why it is a principled error**: the "config" column in a table is what people quickly copy conclusions from. The config column says "light sleep", the body says "not light sleep" — two readers get two conclusions. And the criterion existed back then: the official same-basis 1.342 mA (`PC:83`), 17.14 mA being an order of magnitude off is **in itself circumstantial evidence of "not entering light sleep"** — the data had been shouting, just not taken as a criterion.

**This repo's avoidance**:

1. V2 turns "low power effective" into a computable criterion: I_avg ≤ 0.5 × same-build baseline, **and** <1 mA share > 50% (H3).
2. [03-matrix.md](03-matrix.md) §3 first writes "expected mechanism + falsifiable observation"; if the data does not match, you must explain where the mechanism judgment was wrong, not change the label.
3. The table's "config" column only writes the config that **actually took effect**, not the config that "was meant to take effect"; whether it took effect is decided by the criterion.

### R-03 · Passing off the same firmware's `mode wifi` (MQTT) as ESPHome (P0)

**Evidence**:

- `RM:84`: "`mode`'s three paths (same firmware, no recompilation needed for power comparison)"; `RM:86-89` lists `zigbee` / `wifi` (Wi-Fi STA + MQTT) / `off`.
- `RM:91-92`: "Note: `wifi` is the **Wi-Fi/MQTT upstream in the same firmware**……**not the ESPHome firmware itself**; to compare power against real ESPHome, you still need to flash ESPHome firmware as the comparison."
- `RM:94-95`: "Recommended power measurement flow: `mode zigbee` → sample 10 minutes → `mode wifi` + `reboot` → another 10 minutes → `mode off` → another 10 minutes".
- `PC:12`: the A/B groups are described as "the only variable is the networking firmware".

**Why it is a principled error**: the difference between `mode wifi` and ESPHome is not "protocol", but the **entire firmware**: task structure, logging volume, API/OTA/mDNS components, Wi-Fi power-save defaults, watchdogs, console REPL all differ. Using it in place of ESPHome effectively books "firmware differences" under "protocol differences". The reference project itself concedes this in `RM:91-92`, yet `RM:94-95` gives a flow that induces people to do exactly that.

**This repo's avoidance**: two **independent repos, independent builds** (`firmware-zigbee` / `firmware-esphome`); there is no "switch mode in the same firmware" shortcut; all five variants in [03-matrix.md](03-matrix.md) §1 are independent artifacts, and metadata records `fw_repo` + `fw_commit`.

### R-04 · Inconsistent gas heating parameters (P1)

**Evidence**:

- `PC:38`: "**Gas heating cadence differs**: ESPHome ignites every 60 s (300 ℃/100 ms), Zigbee firmware ignites every 5 min (320 ℃/150 ms). A single ignition is about 6 mJ, on the order of <0.1 mWh/h, with no material effect on the 12% conclusion, but it is an uncontrolled variable."
- Code side: `BME:167-168` `.heatr_temp = 320`, `.heatr_dur = 150`; `BME:163-164` comments explain "the heater only ignites when measuring gas, because it disturbs the chip temperature".

**Why it is an error**: the author computed "about 6 mJ per ignition, impact <0.1 mWh/h" — this magnitude estimate is indeed negligible on a 1 h scale, **but it was computed under the premise that "gas period differs 5×"** (see R-05). The two differences multiply and are no longer noise. The more fundamental problem: once you concede it "is an uncontrolled variable", you should not write "the only variable is the networking method" in the conclusion.

**This repo's avoidance**: N-05 fixes heater at 320 °C / 150 ms and **ignites on every sample**, compared by machine via `check_parity` (CV-07); differing parameters across the two stacks fail the build immediately.

### R-05 · gas period 60 s vs 300 s (P1)

**Evidence**:

- `PC:38` (as above, ESPHome 60 s / Zigbee 300 s).
- `KC:38-44`: the **reference project** (not this repo) Kconfig symbol `ENV_SENSOR_GAS_INTERVAL_MS`, default `300000`, help text "Set to 0 to measure gas on every sample (not recommended)".
- `RM:124`: "gas once every 5 min (320 ℃ ignition)".
- `AM:232-233`: `gas_due` is determined by `GAS_INTERVAL_MS`, `AM:238` passes `gas_due` to `bme680_sensor_read`.

**Why it is an error**: the BME680 heater current is about **12 mA** (datasheet order), a single 150 ms is about **2–6 mJ** (estimate: 12 mA × 1.8–3.3 V × 150 ms; the reference project itself estimates about 6 mJ, `PC:39`) — it is **far smaller** than RF spikes (hundreds of mA order), so it is not the "largest pulse load". But 60 s vs 300 s means "60 times vs 12 times per hour", which on µA-level low-power cells can still change the mean by a percentage order, and it stacks with R-04's parameter difference. Writing it as "hundreds of mA" would mislead on two things at once: the heater's real cost, and the fact that "the spikes come from RF".

**This repo's avoidance**: N-05 makes gas period = sample period = 60 s, consistent across the two stacks (this is also the premise of "4 values per report", N-03).

### R-06 · Baseline build has PM globally on (P1)

**Evidence**:

- `SD:37-41`: comment `# Power management (runtime-controlled: zbsleep off|pm|sleepy)`, followed by `CONFIG_PM_ENABLE=y`, `CONFIG_FREERTOS_USE_TICKLESS_IDLE=y`.
- `PC:169`: "`CONFIG_PM_ENABLE` itself has overhead | same firmware `zbsleep off` measured 58.6 mA, about 4% higher than 56.1 mA before changing PM | comparing with the same-build `off` group as baseline is fairer".

**Why it is an error**: `CONFIG_PM_ENABLE` is not a "sleep switch"; it is the compile-time capability that "allows sleep", which itself carries tickless idle and lock-management overhead. Compiling `PM_ENABLE=y` into the "baseline" means the baseline is no longer "no power management". The reference project realized this later (`PC:169`), but by then the data was already collected.

**This repo's avoidance**: CV-19 + [03-matrix.md](03-matrix.md) §2.1 — **ZB0 explicitly `CONFIG_PM_ENABLE=n` + `TICKLESS_IDLE=n`**, only ZB1 is `y`; the two variants are two independent sdkconfigs, no "runtime switching".

### R-07 · PM itself +4% and using a different build as baseline (P1)

**Evidence**: `PC:169` (as above); `PC:69-70`'s B2 group "Zigbee + `CONFIG_PM_ENABLE` + `esp_pm_configure` (radio always-on)" yields 59.18 mA, relative to A2's 56.08 mA **+5.5%** — i.e. "enabling PM is actually more expensive".

**Why it is an error**: the +5.5% vs +4% magnitude difference shows that "PM overhead" is enough to swallow the entire signal of this class of comparison. Under an n=1, 1 h design, a difference of this magnitude **cannot be distinguished from drift**.

**This repo's avoidance**: ① same-build baseline (V2 uses "same build", not "a previous build"); ② n=2 + ABBA, making drift symmetric; ③ difference reported as an interval; if the interval crosses 0, write "cannot be resolved".

### R-08 · `rx_on_when_idle` changed after join (P0)

**Evidence**:

- `PC:100-103`: "**`RxOnWhenIdle` must be set before `esp_zb_start()`**. This bit is a MAC association capability bit; `ezbee/nwk.h` states for it "DO NOT change this value after the device is joined the network"; if changed after join, the parent still treats it as an "always-on child", so sleep is out of the question. Fix: move `esp_zb_set_rx_on_when_idle(false)` before `esp_zb_start()` (`main/app_main.c`)."
- Fixed code: `AM:167-173` comment `P0: RxOnWhenIdle is a MAC association capability bit. It MUST be set before esp_zb_start()`, then `AM:171` calls `esp_zb_set_rx_on_when_idle(false)`; `AM:184` is where `esp_zb_start(false)` is.

**Why it is a principled error**: this is the classic "written but not effective" configuration. Without reading this item, any "Zigbee sleepy also can't save power" conclusion is wrong — it cannot save power because **it never became sleepy on the parent side**.

**This repo's avoidance**: CV-20 + [03-matrix.md](03-matrix.md) §2.1 put "before start" into the contract; the reviewer statically checks call order (acceptance item). Runtime evidence: after join, the parent's neighbor table should show this child as sleepy (ZHA device page `Power source` / `rx_on_when_idle` field).

### R-09 · Report depends on the binding table (P0)

**Evidence**:

- `PC:104-107`: "**Report addressing depends on the binding table**. The original `report_attr()` used `ESP_ZB_APS_ADDR_MODE_DST_ADDR_ENDP_NOT_PRESENT`, i.e. 'send to the target in the binding table'; a sleeping device may miss the Z2M binding window, the binding table is empty → packet has no target, Z2M zero messages. Fix: change to explicit addressing of coordinator `0x0000` / EP1 + `ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT`."
- Fixed code: `ZE:162-181`, in `report_attr()` `.dst_addr_u.addr_short = 0x0000`, `.dst_endpoint = 1`, `.address_mode = ESP_ZB_APS_ADDR_MODE_16_ENDP_PRESENT`, with a `P1` comment.

**Why it is a principled error**: this is one of the root causes of "data not flowing yet looking at power first". It is also the cause of R-16: with zero reports, a pretty current number is meaningless.

**This repo's avoidance**: CV-20 hard-codes "explicit addressing, no binding-table dependence"; V1 makes "≥10 sample events in the window, adjacent gap ≤65 s" the **first** gate (judgment order V3 → V1 → …); data that does not flow never enters statistics.

### R-10 · `keep_alive=3000 ms` basis confusion (P2)

**Evidence**:

- `PC:41`: "**Zigbee side keep_alive = 3000 ms** (default), polling is already the most power-hungry tier; moving to 30 s can lower it further."
- `KC:114-121`: `APP_ZIGBEE_KEEPALIVE_MS`, range 1000–60000, default `3000`, help text "This is the dominant radio cost in Zigbee mode: 3 s = 1200 polls/hour, 30 s = 120 polls/hour (10x less airtime)".
- `AM:163`: the sleepy branch changes `keep_alive` to `4000`.

**Why it is an error**: in the same document, 3000 ms is both the "baseline comparison" parameter and listed as a "low-power to-tune item". So part of "low-power group saves vs baseline" is actually "poll got slower". This is not a data error, but an **attribution error**.

**This repo's avoidance**: N-11 explicit tiers (ZB0 3000 ms / ZB1 5000 ms), and [02-controlled-variables.md](02-controlled-variables.md) §2.4 explicitly writes "poll/DTIM is part of the definition of the low-power variant; the reduction mixes two factors", coupled with H4's parameter scan for mechanistic evidence.

### R-11 · n=1, 1 h, fixed order, mixed periods across 10 hours (P0)

**Evidence**:

- `PC:16-26`: A and B once each (one `run_id` each), effective durations 3 565 s / 3 560 s (≈1 h).
- `PC:63`: "Addendum: comparison after low-power rework (**same day 13:58–23:45**)" — A1/A2/B1/B2/C1/C2 six groups spanning about 10 hours, order fixed (baseline first, then low-power), no randomization, no balancing.
- `PC:19-20`: the two groups' effective duration differs by 0.14% — showing the author cared about "duration consistency", but not "different time periods".

**Why it is a principled error**: room temperature, AP load, and neighboring Wi-Fi interference all change over 10 hours. Fixed order + unidirectional time drift = drift systematically booked onto "the later-measured group". This is a **design flaw that cannot be rescued by statistics** (with n=1 you cannot even estimate "how large the drift is").

**This repo's avoidance**: N-08 — n=2 + ABBA palindrome order ([00-protocol.md](00-protocol.md) §5); completed within the same day; across days counts as a different session; a voided rerun must be reinserted at the symmetric position; when symmetry is impossible, register `BREAK-PALINDROME` and downgrade the conclusion.

### R-12 · 4.9 V powered via USB/5 V path (P0)

**Evidence**: `PC:11`: "same hardware (XIAO ESP32-C5 + Grove BME680, **CC meter powered at 4.9 V**), same 60 s sampling, the only variable is the networking firmware."

**Why it is a principled error**: 4.9 V can only go through the 5V/VBUS path (see [01-hardware.md](01-hardware.md) §3.2). Going through VBUS: ① the board is in "external power" state, with the charging IC and VBUS detection circuit participating; ② if the USB data cable is attached, USJ blocks light sleep (R-01); ③ official data shows deep-sleep current differs 25× between power paths (375 µA vs 15 µA). So this batch of data **structurally cannot** answer "how much can be saved under battery power".

**This repo's avoidance**: N-09 — 3.8 V through the current meter to BAT+/BAT−, USB data cable disconnected the whole time; [01-hardware.md](01-hardware.md) §3.3 writes the official 375 µA / 15 µA comparison into the doc, as the basis for "why the USB path cannot be used".

### R-13 · 10 kHz samples only aggregated to 1 Hz, yet used to judge peaks (P2)

**Evidence**:

- `PC:12`: "Measurement device: Heltec IoT Power CC (**10 kHz sampling of voltage/current, 1 Hz aggregation to disk**)."
- `PC:23`: table gives "peak current 237.0 mA / 284.6 mA".
- `PC:31`: "**Zigbee peaks higher** (+17.7%): always-on ED polls the parent every 3 s, instantaneous current spikes steeper than Wi-Fi's DTIM wakes".

**Why it is an error**: 1 Hz aggregation averages away the 10-ms-level TX spikes; the "peak" obtained is "the maximum of the per-1 s averages", not the true peak. Using it to infer "spikes are steeper" is over-interpretation — true peaks require ≥10 kS/s raw waveforms.

**This repo's avoidance**: N-14 requires meter ≥1 s sampling, with tier-appropriate meter selection; peaks only reported under PPK2 (raw waveform), annotated with the sample rate; 1 Hz aggregated data only used for **energy/average current**, not for peak and "steepness" judgments ([06-analysis.md](06-analysis.md) §2).

### R-14 · The causal conclusion "low power only works for Wi-Fi" (P0)

**Evidence**:

- `PC:78`: "**Low-power mode does only take effect for Wi-Fi, but the reason is not 'Zigbee radio always-on holding the PM lock'** — that is only a phenomenological description."
- `PC:80`: "the real root cause is **the ESP32-C5 USB-Serial/JTAG does not support light sleep**"
- `PC:1`: the top of the document still carries the warning banner "this document's low-power conclusion has been overturned".

**Why it is a principled error**: the revised "real root cause" (USJ blocks light sleep) is a **test condition**, not a protocol attribute. Writing it as "low power only works for Wi-Fi" makes readers understand "the Zigbee protocol is inherently incapable of low power" — which directly contradicts the sleepy path already implemented in `AM:150-188` (R-18). The correct statement should be: "under the four conditions — USB data cable attached, console over USJ, `rx_on_when_idle` set at the wrong time, report addressing depending on the binding table — neither group entered the intended sleep state; therefore this batch of data does not constitute a judgment of either protocol's low-power capability."

**This repo's avoidance**: [00-protocol.md](00-protocol.md) §10 boundary 3 — forbid statements like "protocol X saves more power / cannot save power"; only write "under this apparatus, this contract, this window, the energy difference between A and B is …, mechanism is …". [05-runbook.md](05-runbook.md) §6 troubleshooting table lists the four reasons for "sleep not engaging" as check items, not conclusions.

### R-15 · Extrapolating battery life from 1 h always-on data (P1)

**Evidence**: `PC:26`: "2000 mAh battery life estimate | 31.2 h | 35.7 h | +4.5 h"

**Why it is an error**: the implicit assumptions of this sentence are "constant current + usable battery capacity + no self-discharge + no temperature drift + constant DC-DC efficiency". For a 55–65 mA always-on device, linear extrapolation error can reach ±20%; for µA-level devices the error is larger (self-discharge is the same order as quiescent current). Writing it into a table makes people treat it as a "conclusion".

**This repo's avoidance**: [00-protocol.md](00-protocol.md) §10 boundary 1 — forbid extrapolation; if a magnitude must be given, only write "a **nominal value** linearly extrapolated from this window's average current, not constituting a lifetime prediction", separated from the conclusion.

### R-16 · Zero reports yet still recording 18–28 mA (P0)

**Evidence**:

- `PC:71`: C1 row "Zigbee sleepy ED (`rx_on_when_idle=0` + poll 30 s) | **18–28 mA** (PM lock released) | — | — | **not connected: zero reports, voided by criterion**".
- `PC:89`: "C1's real failure cause (corrected per evidence): sleep waveform holds, but Z2M zero reports."
- `PC:132`: "C1's 18–28 mA is likewise 'the low base after PM lock release', not light sleep."
- `PC:148`: "**Counterexample (this lesson)**: C1's 18–28 mA was once treated as 'sleep holds', but Z2M zero reports in the same period → should be voided directly by this criterion".

**Why it is a principled error**: it exposes a real process gap — **the criterion was retrofitted**. `PC:134-141`'s "validity criterion" was added on 2026-12-07, while C1's data was recorded and (temporarily) interpreted before that. A retrofitted criterion necessarily carries a bias toward "letting existing data pass".

**This repo's avoidance**: criterion up front ([00-protocol.md](00-protocol.md) §7 finalized before the experiment), and V1 is the **first** gate; voided runs only enter the deviation table, not the results table ([08-results-template.md](08-results-template.md) §1 has a dedicated "void" section).

### R-17 · sleepy firmware with built-in auto-fallback reboot (P1)

**Evidence**: `AM:42-60` `sleepy_watchdog_task`: 5 min without join → fallback `APP_ZB_LP_OFF` and `esp_restart()` (`AM:46-51`); 25 min hard timebox → same fallback reboot (`AM:53-59`).

**Why it is a risk for us**: this design is good for "preventing bricking", but **fatal interference for a 10 min window**: if the window crosses the 25 min boundary (warmup + troubleshooting can easily overflow), the device reboots mid-collection → V6 fails, and the current curve shows a "boot + rejoin" peak. The reference project never hit it only because it ran 1 h each time with manual switching midway.

**This repo's avoidance**: variants **do not** carry auto-fallback; fallback is executed manually by the operator (power off, reflash the baseline variant). If a watchdog must be kept for safety, the timebox must be ≫ the total single-run duration (warmup 180 s + window 600 s + margin), and `watchdog_timebox_s` recorded in metadata.

### R-18 · Docs contradict the implementation (P2)

**Evidence**:

- `HW:42`: "**ESP32-C5 does not support Zigbee Sleep Device** (as of ESP-IDF v6.1 / esp-zigbee-lib 2.x), therefore the device is an always-on End Device, power on the order of tens of mA."
- But `AM:150-188` already implements `APP_ZB_LP_SLEEPY`: `AM:155` comment `sleepy : light sleep + rx_on_when_idle=0, long poll (C1)`, `AM:170-173` sets `rx_on_when_idle(false)`, `AM:176` prints `sleepy (rx off after join, poll 5 s)`.
- `RM:122` also still writes "**always-on End Device**: ESP32-C5's Zigbee Sleep Device is not yet supported……therefore this device is a non-sleeping end device".

**Why it is an error**: this is neither "code wrong" nor "docs wrong", but **the two places describe facts at different points in time**, with neither saying "which version prevails". Anyone reading only `HW:42`/`RM:122` concludes "Zigbee cannot save power" — exactly the same trap as R-14.

**This repo's avoidance**: this repo's "capability statement" has a single source — the variant table in [03-matrix.md](03-matrix.md) §1 + their respective acceptance results; any "supported / unsupported" assertion in the docs must attach **this experiment's measured evidence** (commit + run_id), otherwise write "to be verified".

### R-19 · Logging and console always on (P1)

**Evidence**:

- `SD:27-29`: `# Logs` → `CONFIG_LOG_DEFAULT_LEVEL_INFO=y`
- `SD:31-35`: comments explain the console runs on USJ (`interval`/`gas`/`status` REPL), followed by `CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y`.
- Runtime effects: `AM:262-263` prints a line per warmup sample, `AM:268-270` prints a line per sample (INFO level), `AM:310-311` starts the console.

**Why it is an error**: every 60 s a synchronous serial output pulls the CPU out of idle, and the resident USJ driver holds the PM lock (R-01). On an mA-level baseline this is a systematic bias of a few percentage points; on a µA-level low-power cell it is **several-fold**.

**This repo's avoidance**: N-10 — metering build `LOG_DEFAULT_LEVEL_NONE` + `CONSOLE_NONE`; ESPHome `logger: level: NONE` + `baud_rate: 0`. Troubleshooting uses a separate debug variant whose data never enters statistics.

### R-20 · Results table has no environment column (P1)

**Evidence**: `PC:16-26`'s raw data table only has run_id / effective duration / energy / average current / average power / peak / fluctuation / battery life, **without room temperature, humidity, pressure, AP channel, meter model** etc.; `PC:36-46`'s "measurement basis" section supplements part of the differences in prose, but not on the data rows.

**Why it is an error**: when environment fields are missing, a 10% difference between two groups after the run cannot be attributed to mechanism vs a 2 °C room-temperature rise. The reference project substituted "prose explanation" for "structured fields", making regression/exclusion impossible.

**This repo's avoidance**: CV-15 + the `meta.json` field table in [03-matrix.md](03-matrix.md) §6 (`env_start`/`env_end`/`ap_channel`/`dtim`/`v_bat`/`meter` etc. as mandatory fields); V4 uses `|ΔT| ≤ 1.5 °C`, `|ΔRH| ≤ 5 %RH` as criteria rather than relying on memory.

---

## 3. Mapping from Audit to Contract

| Contract | Main errors addressed |
| --- | --- |
| N-01/N-02/N-03 | R-04, R-05 (inconsistent period and value count) |
| N-05 | R-04, R-05 (heater and gas period) |
| N-06/N-07 | R-11 (window and warmup unclear) |
| N-08 | R-11 (no replication, fixed order) |
| N-09 | R-01, R-12 (USB / 5 V path) |
| N-10 | R-19, R-01 (logging and USJ) |
| N-11/N-12 | R-10 (poll/DTIM basis confusion) |
| N-14 | R-13 (sample rate and peak interpretation) |
| N-15/N-16 | R-16 (zero reports yet recording power) |
| V1–V6 | R-02, R-16 (criterion retrofitted) |
| §10 conclusion boundaries | R-14, R-15 (causal over-inference and extrapolation) |

## 4. Reproducing This Document's Evidence

```powershell
# Run in the reference project root, check line numbers item by item (read-only, no modification)
$ref = "E:\_00AE_PROJECR\esp32c5_project\zigbee_application\Temperature_Humidity_HA"
Select-String -Path "$ref\docs\power-comparison-2026-12-06.md" -Pattern "USB 数据线在位|17.14|RxOnWhenIdle|绑定表|keep_alive|只对 Wi-Fi 生效|4.9 V|10 kHz|2000 mAh"
Select-String -Path "$ref\sdkconfig.defaults" -Pattern "PM_ENABLE|TICKLESS|CONSOLE_USB_SERIAL_JTAG|LOG_DEFAULT_LEVEL"
Select-String -Path "$ref\main\Kconfig.projbuild" -Pattern "GAS_INTERVAL_MS|KEEPALIVE_MS|WARMUP_SAMPLES"
Select-String -Path "$ref\main\app_main.c" -Pattern "rx_on_when_idle|esp_zb_start|sleepy_watchdog|keep_alive"
Select-String -Path "$ref\components\interface\zigbee_env\zigbee_env.c" -Pattern "ADDR_MODE|0x0000"
Select-String -Path "$ref\components\core\bme680\bme680.c" -Pattern "heatr_temp|heatr_dur"
```

> Note: `Select-String`'s line numbers count by byte lines, consistent with the local editor; if using `Get-Content` indices, Chinese files may become misaligned due to encoding detection — rely on the editor/`Select-String`.

## 5. Copyright and Usage Boundaries

The reference project is **MIT** (its `LICENSE`). This document only does **defect analysis and citation** (critical citation, with short excerpts), not copying its code into this repo. If any of its source files are later reused, the source and license must be registered in the repo-root README "Attribution and third-party code" . The Bosch BME68x SensorAPI is **BSD-3-Clause**; if this project vendors it, the copyright notice must be preserved.