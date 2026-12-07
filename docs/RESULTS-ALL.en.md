# Experiment Report: Zigbee vs ESPHome Wireless Power Comparison

**Date**: 2026-12-07 ~ 12-08　**Location**: lab bench

---

## 1. Objective

1. Under identical sensor and sampling configuration, measure the average current of
   Zigbee and ESPHome in both "always-on" and "low-power" modes.
2. Verify whether the Zigbee sleepy end device reaches sub-milliampere level, and the
   real power saving of each ESPHome low-power tier.

## 2. Principle

1. **Zigbee sleepy end device**: the radio is fully off during deep sleep; it only polls
   its parent briefly every 5 s. The parent (coordinator) buffers downlink data, so the
   device stays logically reachable while asleep, and average current can reach the
   sub-milliampere level.
2. **ESPHome power-saving**:
   - Light sleep: Wi-Fi modem sleeps between beacons (modem sleep) + CPU auto light sleep,
     waking briefly only on the DTIM period.
   - Deep sleep: radio and CPU fully off; wakes on a timer, reconnects Wi-Fi, then reports.
3. **Measurement**: a DC power meter samples voltage/current at 10 kHz, integrates to
   energy, and divides by duration to get average current.

## 3. Equipment

| Item | Model / version |
| --- | --- |
| MCU | Seeed XIAO ESP32-C5 |
| Sensor | Grove BME680 (I2C addr 0x76, SDA=GPIO9 / SCL=GPIO10) |
| Zigbee coordinator | XIAO ESP32-C6 (channel 15) |
| Power meter | IoT Power CC (1209:7301, 10 kHz) |
| Zigbee toolchain | ESP-IDF 6.1.1 + esp-zigbee 2.1.0 |
| ESPHome toolchain | ESPHome 2026.11.2 (ESP-IDF 5.5.6) |

## 4. Procedure

1. **Unified sampling**: every group samples once per minute and reports temperature,
   relative humidity, pressure, gas resistance; sensor parameters are identical (temp
   oversampling 8×, humidity 4×, pressure 4×, IIR 3×, heater 320 ℃/150 ms), generated
   from the single source `experiment.yaml`, 23 parity checks PASS.
2. **Differentiating variable**:
   - Control (no low-power): Zigbee always-on, ESPHome always-on.
   - Low-power: Zigbee sleepy ED (auto light sleep + 802.15.4 power-down + idle-RX off,
     5 s poll), ESPHome light sleep, ESPHome deep sleep (sleep 45 s / run 15 s; also
     sleep 50 s / run 10 s).
3. **Flash and verify reporting**: after join/connect, Zigbee reports are logged via the
   coordinator and ESPHome states are received via the native API; power measurement
   starts only after four quantities are actually received every 60 s.
4. **Capture**: the meter samples at 10 kHz for ~600 s per group, then average current
   and energy are computed.

## 5. Data and results

| Group | Avg current | 600 s energy | Reported |
| --- | --- | --- | --- |
| Zigbee always-on | 57.7 mA | 46.18 mWh | yes |
| ESPHome always-on | 89.3 mA | 72.10 mWh | yes |
| ESPHome light sleep | 17.0 mA | 14.10 mWh | yes |
| ESPHome deep sleep (15s/45s) | 21.1 mA | 17.03 mWh | yes |
| ESPHome deep sleep (10s/50s) | 14.1 mA | 11.40 mWh | no (void) |
| **Zigbee sleepy ED** | **0.79 mA** | 0.635 mWh | yes |

Reported values are all plausible (temp ≈25.7–26.0 ℃, humidity ≈73–75 %, pressure
≈1006–1007 hPa, gas ≈40–47 kΩ); the Zigbee sleepy ED sent 10 groups at 59955–59973 ms
intervals, a stable cadence.

Current distribution: Zigbee sleepy ED 98.6% of time in 0.1–1 mA; ESPHome light sleep
93.7% of time below 20 mA; ESPHome deep sleep 81.5% deep sleep, wake window ≈79 mA.

## 6. Discussion

1. **Why low-power tiers are below always-on**: always-on keeps radio + CPU active
   (57.7–89.3 mA). Light sleep uses modem sleep + auto light sleep, waking only between
   beacons, down to 17.0 mA. Deep sleep turns everything off but the 15 s wake window must
   reconnect Wi-Fi (≈80 mA), averaging 21.1 mA — below always-on, yet above light sleep.
2. **Why the Zigbee sleepy ED is lowest**: full radio off + 5 s short poll + parent
   buffering gives 0.79 mA, sub-milliampere — a structural edge over Wi-Fi.
3. **Why deep sleep 10s/50s failed to report and was voided**: within the 10 s run, boot
   (≈1 s) + 5 GHz association (1–4 s) + DHCP (0.5–2 s) already exhaust the window; the API
   service never started before sleep (TCP 6053 never opened over 200 s). It failed the
   core "report" duty, so its 14.1 mA is invalid and voided.
4. **Error and limits**: conclusions are within the "report once per 60 s" constraint;
   ESPHome always-on (89.3 mA) is above Zigbee always-on (57.7 mA), reflecting 5 GHz
   Wi-Fi's constant modem listening — higher radio cost than Zigbee.

## 7. Conclusion

1. Under identical sampling/reporting, **the Zigbee sleepy ED (0.79 mA) is the only
   sub-milliampere option**, ~22× below ESPHome's best (light sleep 17.0 mA).
2. For ESPHome at a 60 s period, light sleep is optimal; deep sleep is worse (21.1 mA)
   because it reconnects Wi-Fi every cycle.
3. Deep sleep only beats light sleep if the sleep is stretched to minutes, at the cost of
   reporting frequency.

## 8. Data sources and versions

- Capture sessions: `20261207-183712-f560` (Zigbee always-on), `20261207-191751-4b68`
  (Zigbee sleepy ED), `20261208-102855-883e` (ESPHome always-on), `20261208-104050-61d4`
  (ESPHome light sleep), `20261208-092325-d169` (deep sleep 10s/50s),
  `20261208-094741-6503` (deep sleep 15s/45s).
- Firmware commits: firmware-zigbee `ec3f90e`/`921a958`; firmware-esphome
  `cb7a57e`/`d6a63b4`.