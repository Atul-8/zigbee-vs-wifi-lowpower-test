# 08 · Results Template

> **Usage**: copy this file to the root `reports/` (or each run's `runs/<run_id>/notes.md`), and fill in only **measured** content. **Blank = not done**; do not fill with "about"/"roughly"/"should".
> **Forbidden**: fill unmeasured numbers into the tables; put external values like `reference` or `official` into the "measured" column (external values may only go into the "reference" column with the source labeled).

Experiment date: `____-__-__`  Executor: `________`  Contract version: `v1` ([00-protocol.md](00-protocol.md) §3)

---

## 1. Run Log (5 Cells × 2 Runs = 10 Rows)

| # | run_id | Cell | r | Start | End | Meter | Variant commit | samples.csv | verdict | Notes |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 1 | `____-__-__-zb0-r1` | ZB0 | 1 | | | | | ☐ | | |
| 2 | `____-__-__-esp0-r1` | ESP0 | 1 | | | | | ☐ | | |
| 3 | `____-__-__-zb1-r1` | ZB1 | 1 | | | | | ☐ | | |
| 4 | `____-__-__-esp1-r1` | ESP1 | 1 | | | | | ☐ | | |
| 5 | `____-__-__-esp1b-r1` | ESP1b | 1 | | | | | ☐ | | pilot |
| 6 | `____-__-__-esp1b-r2` | ESP1b | 2 | | | | | ☐ | | pilot |
| 7 | `____-__-__-esp1-r2` | ESP1 | 2 | | | | | ☐ | | |
| 8 | `____-__-__-zb1-r2` | ZB1 | 2 | | | | | ☐ | | |
| 9 | `____-__-__-esp0-r2` | ESP0 | 2 | | | | | ☐ | | |
| 10 | `____-__-__-zb0-r2` | ZB0 | 2 | | | | | ☐ | | |

**Order check**: this table must match [03-matrix.md](03-matrix.md) §4's sequence **row by row**. ☐ checked; if deviated → fill §7 `ORDER`.

## 2. Environment and Infrastructure (Record Once per Session)

| Item | Value | Collection method | Notes |
| --- | --- | --- | --- |
| Date / period | | manual | |
| Room temp start / end | `__._ °C` / `__._ °C` | on-site thermo-hygrometer | sensor same height, 20 cm from board |
| Humidity start / end | `__ %RH` / `__ %RH` | same as above | |
| Atmospheric pressure | `____ hPa` | sensor itself | record only |
| Doors-windows / AC | closed / open | manual | "open" → record `ENV` deviation |
| Board serial (silkscreen) | | visual | |
| BME680 batch silkscreen | | visual | |
| Sensor-to-board distance | `__ cm` | tape measure | ≥ 5 cm |
| Board position mark | applied / not applied | visual | |
| Meter model | PPK2 / INA228 / IoT Power CC | — | |
| Meter sample rate | `____ S/s` | meter config | |
| Meter noise floor | `____ µA` | 60 s no-load calibration | for V5 |
| Meter range | fixed / auto | meter config | auto range → record range-switch count |
| DC source voltage / current limit | `_._ V` / `___ mA` | source reading | |
| Measured v_bat | `_._ V` | multimeter | per cell |
| AP SSID / channel / bandwidth / DTIM | | router admin | screenshot to `ap-settings.png` |
| Coordinator model / Zigbee channel | | ZHA | |
| HA version / ZHA version | | HA about page | |
| ESPHome version / IDF version | | toolchain | |

## 3. Data-Path Observation (Gate Before Unplugging USB; Fill Once per Cell)

| Cell | Report #1 time | #2 | #3 | Interval (s) | 4 values complete | gas>0 | Join/online time | Parent/IP |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ZB0 r1 | | | | | ☐ | ☐ | | |
| ZB0 r2 | | | | | ☐ | ☐ | | |
| ZB1 r1 | | | | | ☐ | ☐ | | |
| ZB1 r2 | | | | | ☐ | ☐ | | |
| ESP0 r1 | | | | | ☐ | ☐ | | |
| ESP0 r2 | | | | | ☐ | ☐ | | |
| ESP1 r1 | | | | | ☐ | ☐ | | |
| ESP1 r2 | | | | | ☐ | ☐ | | |
| ESP1b r1 | | | | | ☐ | ☐ | | |
| ESP1b r2 | | | | | ☐ | ☐ | | |

> Three reports incomplete → must not unplug USB. The interval should be 60 s ± 2 s; for ESP1b, due to deep sleep, the interval is judged by `run_duration + sleep_duration`.

## 4. Validity Determination (Check per Cell; All Green Before Entering Statistics)

| Cell | V1 events ≥10 & interval ≤65 s | V2① tool thresholds | V2② ≤0.5× baseline | V3 branch >0.1 mA | V4 ΔT≤1.5 / ΔRH≤5 | V5 ≥20× noise | V6 no reset / ≥590 s | Verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ZB0 r1 | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ZB0 r2 | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ZB1 r1 | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ZB1 r2 | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ESP0 r1 | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ESP0 r2 | ☐ | ☐ | n/a | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ESP1 r1 | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ESP1 r2 | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | OK / VOID / LIMIT |
| ESP1b r1 | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | pilot |
| ESP1b r2 | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | ☐ | pilot |

**Criterion definitions** see [00-protocol.md](00-protocol.md) §7. `n/a` is only allowed in the **baseline cell's V2② column** ("cross-cell drop" is undefined for the baseline); V2① is still judged for baseline cells (`median > 10 mA`).

## 5. Metrics (Copy from `reports/metrics.json`; No Manual Calculation)

| run_id | valid_s | n_reports | Q (mAh) | E (mWh) | I_avg (mA) | P_avg (mW) | E/report (mJ) | <1 mA (%) | floor_p5 (mA) | peak (mA) | Integration source |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| zb0-r1 | | | | | | | | | | | PPK2 10 kS/s / 1 Hz |
| zb0-r2 | | | | | | | | | | | |
| zb1-r1 | | | | | | | | | | | |
| zb1-r2 | | | | | | | | | | | |
| esp0-r1 | | | | | | | | | | | |
| esp0-r2 | | | | | | | | | | | |
| esp1-r1 | | | | | | | | | | | |
| esp1-r2 | | | | | | | | | | | |
| esp1b-r1 | | | | | | | | | | | |
| esp1b-r2 | | | | | | | | | | | |

**Self-check** ([06-analysis.md](06-analysis.md) §2.3): `E/report ≈ P_avg × 60`, deviation < 2% —— ☐ checked.

## 6. Rollup (Each Repeat → Interval)

| Cell | n | I_avg (mA) | P_avg (mW) | E/report (mJ) | <1 mA (%) | verdict |
| --- | --- | --- | --- | --- | --- | --- |
| ZB0 | 2 | `[ , ]` | `[ , ]` | `[ , ]` | `[ , ]` | |
| ZB1 | 2 | `[ , ]` | `[ , ]` | `[ , ]` | `[ , ]` | |
| ESP0 | 2 | `[ , ]` | `[ , ]` | `[ , ]` | `[ , ]` | |
| ESP1 | 2 | `[ , ]` | `[ , ]` | `[ , ]` | `[ , ]` | |
| ESP1b (pilot) | 2 | `[ , ]` | `[ , ]` | `[ , ]` | `[ , ]` | not in 2×2 |

Difference (conservative interval `Δ = [lo(B) − hi(A), hi(B) − lo(A)]`):

| Comparison | Metric | Δ interval | Direction | Crosses 0? | Claimable |
| --- | --- | --- | --- | --- | --- |
| ESP0 − ZB0 | I_avg | `[ , ]` | | yes/no | yes/no |
| ZB1 − ZB0 | I_avg | `[ , ]` | | yes/no | yes/no |
| ESP1 − ESP0 | I_avg | `[ , ]` | | yes/no | yes/no |
| ESP1 − ZB1 | E/report | `[ , ]` | | yes/no | yes/no |
| ESP1b − ESP1 | E/report | `[ , ]` | | yes/no | pilot only |

**Between-repeat consistency** ([06-analysis.md](06-analysis.md) §4.3):

| Cell | drift = \|r1−r2\|/mid | Verdict (≤10% / ≤25% / >25%) | Handling |
| --- | --- | --- | --- |
| ZB0 | | | |
| ZB1 | | | |
| ESP0 | | | |
| ESP1 | | | |
| ESP1b | | | |

## 7. Deviation Log

| Time | run_id | kind | Symptom | Violates contract | Impact (estimated) | Handling | Recorder |
| --- | --- | --- | --- | --- | --- | --- | --- |
| | | ENV/POWER/DATA/ORDER/METER/FW/PROC | | N-__ / V_ | | void rerun / keep with note / downgrade to reference | |

> Even with no deviation, write one line "no deviation this session" and sign; an empty table counts as not recorded.
> `ORDER`-type deviations (not following ABBA) must appear both in this table and in [06-analysis.md](06-analysis.md) §4.3's drift check.

## 8. Void Area (VOID)

| run_id | Failed criterion | Symptom | Rerun? | Rerun run_id |
| --- | --- | --- | --- | --- |
| | V_ | | yes/no | |

> `VOID` runs **do not enter §5/§6**, and appear only here. Forbidden to "move" void data into the official tables.

## 9. Conclusion Draft

### 9.1 Observation (Numbers + Interval + Conditions Only)

```
Under 600 s window, n=2, ABBA order, BAT 3.8 V, <meter>:
  ZB0  I_avg = [ , ] mA   E/report = [ , ] mJ
  ZB1  I_avg = [ , ] mA   E/report = [ , ] mJ
  ESP0 I_avg = [ , ] mA   E/report = [ , ] mJ
  ESP1 I_avg = [ , ] mA   E/report = [ , ] mJ
  ESP1b(pilot) E/report = [ , ] mJ (includes per-wake reconnect cost)
```

### 9.2 Validity

```
Pass: V1/V3/V4/V6 all pass (__ runs)
Void: __ (reason: ______, see §8)
Limited: __ (LIMIT:V5, conclusion gives only upper bound)
```

### 9.3 Mechanism (Candidate Explanation + Supporting Evidence + Alternative Explanations Not Ruled Out)

```
Observed <phenomenon>, consistent with <mechanism>, supported by: <frac_below_1mA / floor_p5 / parameter sweep / waveform shape>.
Not ruled out: <alternative 1>, <alternative 2> (see 07-limitations.md L-__).
```

### 9.4 Boundary (Copy Verbatim; Do Not Delete)

```
This conclusion applies only to: this XIAO ESP32-C5 board + this BME680 + this AP (channel __, DTIM __) + this coordinator (channel __) + this contract v1 + 10 min steady-state window.
Not extrapolated to: battery life, other hardware, long-term (>1 h) behavior, other stack versions.
```

### 9.5 Unverified Items

| Item | Why not verified | Impact |
| --- | --- | --- |
| | | |

## 10. Sign-off

| Role | Name/agent | Date | Conclusion |
| --- | --- | --- | --- |
| Executor | | | |
| Reviewer (controlled variables) | | | |
| Reviewer (data/statistics) | | | |

> Review must be **independent** of execution; the reviewer must at least recompute one `E/report` and one difference interval ([06-analysis.md](06-analysis.md) §2.3, §4.2).