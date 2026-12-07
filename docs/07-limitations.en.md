# 07 · Limitations

> This section is not a "disclaimer", but a **scope-of-applicability manual for the conclusions**. Each entry states: what the mechanism is, how it contaminates the conclusions, what we did, and how much could not be eliminated.
> When writing conclusions you must point back to this document's entries (e.g. "limited by L-03, this number excludes the reconnect cost").

---

## 1. List

| # | Limitation | Direction of effect | Mitigable | Residual |
| --- | --- | --- | --- | --- |
| L-01 | C5 sleepy ED depends on stack version and parent-node implementation | may keep ZB1 from sleeping entirely | partial | high |
| L-02 | ESPHome light sleep and USJ (USB-Serial/JTAG) are mutually exclusive | light sleep impossible to measure with USB online | yes | low |
| L-03 | deep sleep reconnects on every wake | ESP1b's energy includes a fixed reconnect cost | partial | high |
| L-04 | the AP's DTIM / TWT determines ESP1's wake rhythm | changing AP/settings changes the conclusion | partial | medium |
| L-05 | meter µA resolution | low-power cells can only give an upper bound | partial | medium |
| L-06 | single board, single sensor | no device-to-device variance, conclusion not extrapolatable to "this batch of boards" | no | high |
| L-07 | BME680 self-heating + gas burn-in | absolute temperature/humidity read high, gas resistance not comparable | partial | medium |
| L-08 | 10 min window vs long-term drift | cannot see hourly/daily behavior | no | high |
| L-09 | ZHA background polling / Configure Reporting interference | access traffic enters the Zigbee-side power | partial | medium |
| L-10 | disabling logs harms troubleshooting | less information on failure, easy to misjudge | partial | medium |

---

## 2. Item by Item

### L-01 · C5 sleepy ED stack and parent-node dependency

**Mechanism**: ESP32-C5's Zigbee sleepy ED depends on three things all holding: ① `rx_on_when_idle=false` set **before** `esp_zb_start()` (a MAC association capability bit; changing it after joining is ineffective); ② the parent node (coordinator) correctly treats the sleepy child (indirect queue/persistence); ③ reporting does not depend on the binding table. The reference project tripped on all three ([04-reference-audit.md](04-reference-audit.md) R-08/R-09), and explicitly records "not re-tested in the window after fixing" (`PC:112`).

**Effect on conclusions**: ZB1's current **may reflect "sleep not engaging"** rather than "Zigbee's sleep capability". Without looking at the parent's neighbor table, the two cannot be told apart.

**Mitigation**:

- The contract pins "before start" (CV-20); the reviewer statically checks the call order.
- Run-side evidence: after joining, that child device should appear as sleepy/rx-off in the parent's neighbor table; the HA device page should show `Power source: Battery` (ZHA's inference varies with `rx_on_when_idle`).
- V2 uses the dual condition "≤ 0.5 × baseline + <1 mA share > 50%" to avoid a misjudgment from the mean alone.

**Residual**: stack version upgrades and coordinator firmware differences will still change behavior; this experiment holds **only for this current stack + this coordinator**, and cannot be generalized to "Zigbee sleepy power is X".

### L-02 · ESPHome light sleep and USJ mutual exclusivity

**Mechanism**: ESP32-C5's `SOC_USB_SERIAL_JTAG_SUPPORT_LIGHT_SLEEP` is undefined; when `PM_ENABLE && ESP_CONSOLE_USB_SERIAL_JTAG_ENABLED`, Kconfig `USJ_NO_AUTO_LS_ON_CONNECTION` makes USJ hold the `ESP_PM_NO_LIGHT_SLEEP` lock while present. I.e.: **as long as the USB data cable is plugged into a host and the USJ console is enabled, light sleep cannot be entered** (confirmed by source evidence in the reference project, `PC:114-132`).

**Effect on conclusions**: any "ESP1 current measured with USB plugged in" is not light-sleep current. The reference project labeled exactly such data (17.14 mA) as light sleep (R-01/R-02).

**Mitigation**: N-09 (USB disconnected throughout) + N-10 (console/log disabled) + V3 (branch current > 0.1 mA). Troubleshooting information is then taken from the HA/API side.

**Residual (partly ruled out)**: after `esphome config` expands all four configurations, **none has a `logger` component** (measured), so "logger injected by default" no longer holds. Still not closed: ① the Zigbee-side `CONFIG_LOG_DEFAULT_LEVEL_NONE` / `CONFIG_ESP_CONSOLE_NONE` can only be re-checked from `sdkconfig` after `idf.py build`; ② "no logger in config" ≠ "no USJ driver registered at run time" — the latter can only be seen on hardware (USB disconnected throughout + waveform `<1 mA` share). Therefore ESP1's sleep conclusion still rests on V3 + waveform evidence, not on the configuration declaration alone.

### L-03 · deep sleep reconnect cost (ESP1b)

**Mechanism**: after deep-sleep wake, the CPU reboots, Wi-Fi reassociates, DHCP redone, and the API/HA connection is re-established. The single cost is on the order of seconds (a static IP spares DHCP). The official 15 µA deep-sleep current only describes "while asleep", not "how much each wake costs".

**Effect on conclusions**: in ESP1b's `E_per_report`, **the fixed wake cost may dominate**. Comparing it directly with ESP1 (light sleep, no reconnect) for "does it save power" is comparing the fixed overhead of two different architectures, not sleep depth.

**Mitigation**: ESP1b is pilot only, not in the 2×2; metadata records `wake_count` and `run_duration`; the conclusion states "ESP1b's energy includes the per-wake association cost, not directly comparable to ESP1".

**Residual**: we do not decompose the wake cost (that needs an extra `run_duration` sweep). If done later, minimal experiment: `run_duration` at 10/20/30 s each once; extrapolate intercept = fixed cost, slope = per-second cost.

### L-04 · the AP's DTIM / TWT environment

**Mechanism**: ESPHome light-sleep wake rhythm is set by the AP's DTIM period (beacon 102.4 ms × DTIM). Official same-basis data shows DTIM1 ≈ 1.342 mA, DTIM3 ≈ 0.651 mA (`PC:83`), **a factor of two**. TWT (802.11ax target wake time), if negotiable, would further change the rhythm, but the reference project's AP returns `ESP_ERR_NOT_SUPPORTED` (`PC:72,86-87`).

**Effect on conclusions**: ESP1's current is a function of "this AP + this DTIM", not "ESPHome". Changing the router overturns the conclusion.

**Mitigation**: CV-16 pins channel/bandwidth/DTIM with screenshots archived; metadata records `dtim`; the conclusion must carry the AP condition. Optional: add one DTIM1 run and one DTIM3 run as mechanism evidence (not in the main table).

**Residual**: AP firmware power-saving proxy, MU-MIMO, band steering etc. are invisible and uncontrollable; internal consistency can only be guaranteed by "the same AP throughout".

### L-05 · meter µA resolution

**Mechanism**: µA-level measurement requires low internal resistance + dynamically switchable ranges; an ordinary meter's range-switch glitch when switching mA↔µA contaminates the waveform (ESP-IDF's official "Measuring Module Power" specifically warns about this). The IoT Power CC's recording is 10 kHz sampling → 1 Hz aggregation (`PC:12`), so µA-level detail is already averaged away.

**Effect on conclusions**: low-power cells with only an mA-class meter can only give "average current < X mA" as an upper bound; `frac_below_1mA`, `floor_p5` are all untrustworthy.

**Mitigation**: N-14 selects the meter by tier (low-power cells must use PPK2 or a calibrated INA228); V5 (`I_avg ≥ 20 × noise floor`) rules `LIMIT:V5` and the conclusion gives only an upper bound.

**Residual**: PPK2's µA range can still distort under high dynamic range (µA baseline + 300 mA spike); the waveform must be manually checked for range-switch marks.

### L-06 · single board, single sensor

**Mechanism**: n=2 is "the same board run twice", not "two boards each run once". Hence **device-to-device variance is inestimable**: LDO quiescent current, charge-IC leakage, BME680 individual differences, and antenna efficiency all sit in the same constant.

**Effect on conclusions**: all "cell-to-cell differences" hold by default for "the same board"; once you switch boards, the historical data is incomparable. Also can't say "this batch of XIAO are all like this".

**Mitigation**: CV-01/CV-02 pin the board and sensor; metadata records the board serial; the conclusion is qualified "this device".

**Residual**: cannot be eliminated. To estimate device variance, minimal experiment: swap 3 boards, run the baseline cell once each, and look at the dispersion.

### L-07 · BME680 self-heating and gas burn-in

**Mechanism**: ① the 320 °C/150 ms gas heating is a heat pulse **once every 60 s** (N-05), raising the chip temperature and making temperature/humidity read high (magnitude ≈ 0.1–0.5 °C, to be measured); ② gas resistance needs **24–48 h burn-in** before it is comparable (recorded explicitly in the reference project, `HW:43`); ③ the humidity sensing layer needs several minutes after power-up to stabilize (the reference project therefore discards the first 3 samples, `AM:260-266`).

**Effect on conclusions**: temperature/humidity **absolute values** cannot be used for cross-cell comparison; gas resistance is not comparable before burn-in, only "whether it is changing". If a cell is measured before burn-in completes, gas-related conclusions are void.

**Mitigation**: N-05 same parameters for both stacks (identical deviation); N-06 discards 180 s; V4 judges environmental stability by **relative change within the window** only; gas conclusions are given only after burn-in completes.

**Residual**: the self-heating deviation strongly depends on board placement and airflow; different days have different airflow → temperature/humidity absolute values are not comparable across days.

### L-08 · 10 min window vs long-term drift

**Mechanism**: the 600 s window only covers 10 report periods. You cannot see: ① parent aging (ED aging timeout 64 min); ② Wi-Fi reassociation/roaming; ③ battery voltage dropping with discharge; ④ the daily temperature cycle; ⑤ periodic reboot from memory fragmentation/heap growth.

**Effect on conclusions**: this experiment answers "10-minute steady-state average energy", not "what happens over a day". Cold nights, hot days change LDO efficiency and deep-sleep current.

**Mitigation**: complete all 10 runs within the same day; the conclusion states "10 min steady-state window" explicitly; use §4.3's sequence-drift check to catch "already drifting within half a day".

**Residual**: cannot be eliminated. Long-term behavior needs a separate experiment (≥ 24 h, and it must solve the data-volume and environment-recording problems).

### L-09 · ZHA background polling / Configure Reporting interference

**Mechanism**: after joining, ZHA issues **Configure Reporting** (min/max interval, reportable change) and may periodically read attributes / ping the device. These **downlink** flows wake the sleepy device through the parent (indirect queue), raising ZB1's average current; ESPHome has no equivalent mechanism (API is a long-lived connection + heartbeat).

**Effect on conclusions**: ZB1's current mixes in "ZHA access cost", while ESP1 mixes in "API heartbeat cost" — different magnitude and rhythm. This is a **mechanism difference** ([02-controlled-variables.md](02-controlled-variables.md) §2.1), not a removable variable.

**Mitigation**:

- Confirm during this run **not to open** the ZHA device page, not to click "reconfigure", not to trigger manual reads (runbook §3F "things not to do").
- Metadata records `zha_reporting` (min/max interval) and whether quirk is enabled.
- The conclusion lists "downlink access" as one of the candidate explanations.

**Residual**: ZHA's background behavior is not fully controllable (version differences, automatic health checks); its contribution cannot be quantified, only controlled by "staying consistent within the same session".

### L-10 · disabling logs harms troubleshooting

**Mechanism**: N-10 requires metering builds to disable logs/console. The cost: events like a join failure, sensor-read failure, or report failure become **invisible on the device side**, only inferable from HA/API (whether entities update, `last_seen`, whether the API disconnects).

**Effect on conclusions**: this can produce "data looks normal but is actually a cached value" or "the device keeps rebooting with nobody noticing" → V6 judgement loses evidence.

**Mitigation**:

- Two builds: `silent` (metering) and `debug` (troubleshooting), with the configuration difference on record; debug-build data **does not enter statistics**.
- Join/connect confirmation is done **before unplugging USB** (runbook §3D "3 consecutive reports" gate), when the debug build is still usable.
- During collection use the meter waveform as cross-evidence: a reset shows a "startup spike + reconnect segment", alignable with `timeline.txt`.

**Residual**: occasional device-side errors (e.g. I2C NAK retry) are invisible in silent builds, and may appear as "a report value missing". Such events are only backstopped by V1 (≥10 sampling events, interval ≤65 s).

---

## 3. How These Limitations Enter the Conclusions

| Conclusion element | Required qualifier | Corresponding entry |
| --- | --- | --- |
| any µA-level number | "BAT path, <meter>, upper bound/interval" | L-02, L-05 |
| any ZB1 number | "this stack version + this coordinator; parent neighbor table confirmed sleepy" | L-01, L-09 |
| any ESP1 number | "this AP, DTIM=<n>, 2.4 GHz 20 MHz" | L-02, L-04 |
| any ESP1b number | "includes the per-wake reconnect cost" | L-03 |
| cell-to-cell difference | "same board, same day, 10 min steady-state window" | L-06, L-08 |
| temperature/humidity/gas related | "relative change only, no absolute values; gas needs burn-in complete" | L-07 |

Related: [00-protocol.md](00-protocol.md) §10 conclusion boundaries, [06-analysis.md](06-analysis.md) §5 conclusion writing, [04-reference-audit.md](04-reference-audit.md).