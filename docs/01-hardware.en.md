# 01 · Hardware and Power Path

> **Status**: wiring and power path come from measured records of the reference project (`E:\_00AE_PROJECR\esp32c5_project\zigbee_application\Temperature_Humidity_HA\docs\hardware.md`, 2026-12-04) and this repository's contract; **this repository has not yet re-measured on this device**. Any item marked "to verify" must be confirmed with a multimeter before the first run and filled into [08-results-template.md](08-results-template.md) §2.

---

## 1. Bill of Materials

| Part | Model | Key points |
| --- | --- | --- |
| MCU | Seeed Studio XIAO ESP32-C5 (ESP32-C5HR8) | RISC-V single-core 240 MHz, 2.4/5 GHz Wi-Fi 6, BLE5, 802.15.4; 8 MB Flash / 8 MB PSRAM; on-board SGM40567 charging IC |
| Sensor | Grove – Temperature Humidity Pressure Gas Sensor (BME680) | I2C, address `0x76` (SDO grounded) / `0x77` (SDO to VCC) |
| Current meter | Nordic PPK2 / INA228 module / Luat IoT Power CC | See §4; determines which level can be measured |
| Power supply | DC source 3.8 V (current-limited 200 mA) or 3.7 V Li battery | See §3 |
| Wire | 22 AWG short leads (≤ 15 cm), tinned or crimped | See §5 |

## 2. Wiring (I2C)

This repository follows the reference project's measured wiring: **SDA = D10 = GPIO10, SCL = D9 = GPIO9** (not the on-board Grove Base default D4/D5).

| BME680 | XIAO pin | ESP32-C5 GPIO | Note |
| --- | --- | --- | --- |
| SDA | D10 | **GPIO10** | 10 kΩ pull-up (provided on the Grove module) |
| SCL | D9 | **GPIO9** | Same as above |
| VCC | **3V3** | 3.3 V (on-board LDO output) | ⚠️ 3V3 is an **output** pin; never feed power into it |
| GND | GND | GND | Common ground with the meter GND (§5) |
| SDO | — | — | Module internally decides the address; read-back should be **0x76** |

```
        XIAO ESP32-C5                     Grove BME680
      ┌───────────────┐                  ┌──────────────┐
      │          3V3 ─┼──────────────────┤ VCC          │
      │          GND ─┼──────────────────┤ GND          │
      │   D10/GPIO10 ─┼──────────────────┤ SDA (0x76)   │
      │    D9/GPIO9  ─┼──────────────────┤ SCL          │
      │               │                  └──────────────┘
      │  BAT+  BAT−   │   ← 3.8 V via current meter (see §3)
      └───────────────┘
```

**The firmware side must match the wiring** (another place where "the two stacks must be identical" beyond contract N-04):

| Item | Zigbee side | ESPHome side |
| --- | --- | --- |
| I2C pins | `EXPERIMENT_I2C_SDA=10`, `EXPERIMENT_I2C_SCL=9` (generated from `experiment.yaml`) | `i2c: {sda: GPIO10, scl: GPIO9}` |
| I2C speed | 100 kHz (`EXPERIMENT_I2C_HZ=100000`) | `frequency: 100kHz` |
| Address | Probe `0x76` → `0x77` at startup | `address: 0x76` |

Power-on self-check: the I2C scan should see 1 address (`0x76`); reading the chip id should be **0x61**. If `0x77` also appears, the module's SDO wiring differs from our assumption → record it and change both stacks' address to the actual value at the same time — **never change only one side**.

## 3. Power Path

### 3.1 Adopted Path (the only valid one)

```
  3.8 V DC source ──┬── meter (HI) ── (LO) ── XIAO BAT+ pad
  (limited 200 mA)  │
                    └─────────────────────── XIAO BAT− pad
  USB-C port: **empty** (data cable unplugged; no mechanical presence allowed)
```

- The current meter is in series **between BAT+ and the supply positive**; the meter's GND, the supply negative, and the board's BAT− share a common ground.
- With no VBUS, the on-board SGM40567 is in "battery-powered" state, and its quiescent current is included in the measurement — which is exactly what we want (the real battery scenario).
- 3V3 is produced by the on-board LDO stepping down from BAT, and the BME680 hangs on this 3V3, so the **measurement point includes MCU + radio + sensor + LDO loss**, matching the "whole-device battery current" definition.

### 3.2 Explicitly Forbidden Paths

| Forbidden | Reason |
| --- | --- |
| 5V pin / USB-C supply | Goes VBUS → charging IC → system rail, mixing charging and VBUS-detection current into the measurement; and USB in place makes USJ (USB-Serial/JTAG) block light sleep (see [04-reference-audit.md](04-reference-audit.md) R-01) |
| Feeding power into the 3V3 pin | 3V3 is the LDO output; back-feeding fights the LDO, the reading is meaningless and there is damage risk |
| Battery + USB simultaneously | Charging current adds into the measurement, and USJ is in place |
| Meter only in the GND leg | High-side measurement is required to keep the board GND at the same potential as the meter GND; a low-side meter floats the board GND and shifts the I2C levels relative to the host |

### 3.3 Why BAT and Not USB: Official Data

Seeed official specs (XIAO ESP32-C5 product page / wiki, Typ. values, "Low Power Firmware" condition):

| Supply mode | Deep sleep current (Typ.) | Relative to BAT |
| --- | --- | --- |
| **USB supply** | **375 µA** | 25 × |
| **Battery (BAT)** | **15 µA** | 1 × |

Source: Seeed product spec sheet <https://www.seeedstudio.com/Seeed-Studio-XIAO-ESP32C5-p-6609.html> (the same data also appears in the official spec reprinted by a distributor: <https://www.robotshop.com/products/seeedstudio-seeed-studio-xiao-esp32-c5>); battery connection see wiki <https://wiki.seeedstudio.com/xiao_esp32c5_getting_started/> (Battery Usage section).
> These are **official Typ. values**, not measured values on this device. If this experiment measures a PPK2 value of the same order as 15 µA or higher, that is normal (on-board charging IC, LDO, and sensor leakage are all included); when it disagrees with the official values, **the measured value takes precedence** and the source of the difference must be explained.

The significance of this data is not "15 µA is small", but: **on the same board, the quiescent current differs 25× solely because of the supply path**. If the experiment uses USB supply to measure the low-power cells, what it measures is "the 375 µA floor of the USB path + on-board circuitry", which completely buries the ZB1/ESP1 difference. Hence N-09 makes "USB data cable disconnected + BAT supply path" a hard contract, not a "recommendation".

**Corollary (must be written into the conclusion)**: every µA-level figure in this experiment holds only for the BAT path; any "with USB plugged in it can also reach xx µA" claim contradicts the official data and must not be written into the report.

### 3.4 Power Quality

| Item | Requirement | Consequence of not meeting it |
| --- | --- | --- |
| Voltage | 3.8 V ± 0.05 V, same level throughout | Voltage drift directly enters `∫VI dt` |
| Current limit | 200 mA | Peaks (TX burst 200–300 mA) trigger the limit → voltage droop reset → V6 fail |
| Ripple | < 20 mVpp | Ripple enters the current reading |
| Wire resistance | meter-to-board < 50 mΩ | Peak voltage drop > 50 mV, possibly triggering BOD |

If using a real battery: full charge 4.1–4.2 V, below 3.6 V the voltage droop becomes obvious → measure open-circuit voltage before each cell; a difference > 0.1 V is treated as a different condition and requires recording a `POWER` deviation. **DC source is recommended** (reproducible, current-limit-able); battery is used only for verifying "real battery behavior".

## 4. Meter Options and Resolution

The difference between the three meters is not "accuracy", but **whether the µA-level low floor can be seen**. Choosing the wrong meter = V5 fails immediately.

| Meter | Range/resolution (nominal) | Sampling | Effect on the circuit under test | Applicable cells | Explicitly not applicable |
| --- | --- | --- | --- | --- | --- |
| **Nordic PPK2** | 200 nA – 1 A, multi-range auto-switch; µA range resolution ~ hundreds of nA | Up to 100 kS/s | Low internal resistance, can supply directly in source mode | **ZB1 / ESP1 / ESP1b** (µA level requires it) | Long continuous recording (memory/host limits) |
| **INA228 module** | 20-bit ΔΣ; range set by shunt (0.1 Ω + high side) | Set by host polling (typically 10–100 S/s) | Shunt drop = I×R, peak 300 mA × 0.1 Ω = 30 mV | Baseline cells (ZB0/ESP0) and long recording | µA-level resolution needs a large shunt, but a large shunt drops voltage at peaks → pick one or the other |
| **Luat IoT Power CC** | mA level; the reference project used it for 56–64 mA baseline data | **10 kHz voltage/current sampling, 1 Hz aggregated to disk** | In series with the USB path, range-switch glitches | **Cross-validation** of baseline cells | Any µA-level conclusion; peak reading (1 Hz aggregation loses peaks) |

**Selection rules**:

1. Baseline cells (ZB0/ESP0, expected 10–70 mA) → INA228 or IoT Power CC both acceptable.
2. Low-power cells (ZB1/ESP1, expected < 2 mA) → **PPK2 required**; with only INA228, first do noise-floor calibration (see below), and only "below X µA (upper bound)" may be written.
3. Do not change meters within one cell; changing meters across cells requires `METER-BRIDGE` (measure the same cell once with each of the two meters, difference < 5% before splicing).
4. Meter noise-floor calibration: disconnect the load (meter in series with a 10 kΩ resistor to ground), record 60 s, take p95 as the noise floor; V5 uses this value.

Source: ESP-IDF official "Measuring Module Power Consumption" recommendation for µA-level deep-sleep measurement (needs a low-internal-resistance, dynamically-range-switchable meter, recommends Joulescope and PPK2): <https://docs.espressif.com/projects/esp-idf/zh_CN/v6.1.1/esp32c5/api-guides/current-consumption-measurement-modules.html>

## 5. Grounding, Wiring, and Placement

| Item | Practice | Reason |
| --- | --- | --- |
| Grounding | **Single-point ground**: supply negative, meter GND, and board BAT− join at one point | Avoid ground loops coupling RF current into the measurement loop |
| Wire | 22 AWG, ≤ 15 cm, twisted (power +/-) | Long thin wires = high resistance + antenna effect |
| Routing | Current-meter leads away from the antenna (≥ 3 cm), not wrapped around the board | 2.4 GHz induces on the cable |
| Placement | Board flat on a non-metallic surface, sensor facing up, ≥ 5 cm from the board | Reduce on-board LDO thermal coupling |
| Body | Sensor ≥ 30 cm from people, no prolonged presence during runs | A body is a 37 °C heat source + humidity source, directly breaking V4 |
| Wind | Turn off fans / AC direct airflow | Forced convection changes the BME680 self-heating balance |
| Marker | Tape the board position, 10 runs at the same position | Position drift = environment drift |

**BME680 self-heating note**: gas heating (320 °C / 150 ms, once every 60 s) produces periodic heat pulses inside the chip; temperature/humidity readings are briefly elevated after heating. Both stacks share the same parameters (N-05), which keeps this bias **identical**, but it raises the "absolute temperature" by about 0.1–0.5 °C (magnitude to be measured experimentally). The conclusion only uses **relative change within the window** to compare environments, never absolute values.

## 6. Safety Notes

1. **Li battery**: with a real battery, never short BAT+/BAT−; when soldering, solder GND first then BAT+, and after soldering verify no short with a multimeter before applying power; stop using immediately if bulging/heating.
2. **Reverse connection**: reversed BAT forms a path through the charging IC body diode and may cause permanent damage. Confirm polarity with the multimeter diode mode before applying power.
3. **DC source current limit**: set 3.8 V / 200 mA before wiring, enable output only after wiring is complete; turn off output before changing voltage.
4. **Cannot flash after USB disconnect**: with BAT supply and USB not in place, `idf.py flash` / `esphome upload` over serial is impossible. Restore to flashable state: disconnect BAT → hold BOOT → plug USB to power → release (reference project record: after light sleep takes effect, USB-JTAG fails, and only BOOT power-on can enter download mode).
5. **Do not hot-plug BAT pads**: repeatedly bending soldered pads breaks them; use header pins / terminal blocks as transition.
6. **ESD**: touch grounded metal before touching the board; especially in dry season.
7. **Meter common ground**: if the meter is USB-powered and the host and HA host have different grounds, a ground potential difference may appear → use the same host or add isolation.

## 7. First-Article Checklist (check off each item before the first run)

- [ ] Multimeter confirms BAT+/BAT− no short (> 1 kΩ)
- [ ] 3V3-to-GND voltage 3.3 V ± 0.1 V (measured with USB supply, only to verify the LDO is normal, not as a measurement condition)
- [ ] I2C scan finds `0x76`, chip id `0x61`
- [ ] Meter noise floor calibrated and recorded into metadata
- [ ] Current meter in series on the BAT+ high side, single-point GND junction
- [ ] Board position marked, environment thermo-hygrometer in place
- [ ] Confirmed AP channel / DTIM / coordinator channel match [03-matrix.md](03-matrix.md) §5
- [ ] Confirmed the build variant and firmware commit for this run (avoid flashing the wrong one)

Related: [00-protocol.md](00-protocol.md) §3 contract, [02-controlled-variables.md](02-controlled-variables.md) item enforcement, [05-runbook.md](05-runbook.md) per-cell flow.