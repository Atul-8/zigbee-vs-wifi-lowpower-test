# 06 · Analysis Plan

> **Input**: `runs/<run_id>/{samples.csv, samples.ingest.json, meta.json, reports/}`
> **Output**: `reports/metrics.json` (machine) + `reports/summary.md` (human-readable) + the rollup `reports/summary.md` at the repository root
> **Iron rule**: any number that enters the main text must be traceable to some `run_id`'s `metrics.json`; no source = must not be written.

---

## 1. From Raw Data to Metrics: One Chain

```
samples.csv (time_s, voltage_v, current_a)  [+ samples.ingest.json sidecar]
   │  ① zero the time axis → t' = t − t_start
   │  ② trim: drop the first warmup_s (default 180 s); drop a trailing partial period
   │     ⚠️ the two stacks warm up asymmetrically: the Zigbee firmware already dropped the first 3
   │        samples (none are in the window anyway), while ESPHome's first 3 real reports fall in the
   │        trim segment — trimming runs on both, with identical effect
   │  ③ gap handling: cumulative missing ≤ 10 s may be linearly interpolated; > 10 s ⇒ VOID
   ▼
window (600 s) ──► ④ integrate → Q(mAh), E(mWh)
   │  ⑤ count → n_reports (number of events) / N_periods (= round(T/60), for normalization)
   ▼
metrics.json  ──► ⑥ roll up (2 runs per cell → interval) ──► summary.md
```

## 2. Metric Definitions and Formulas

Given sample points `(t_k, V_k, I_k)`, `k = 0…N−1`, window `T = t_{N−1} − t_0 ≈ 600 s`. Units follow `samples.csv`: **time s, voltage V, current A** (`tools/power/*` already normalized at intake; see `tools\power\canonical.py`).

### 2.1 Charge and Energy (Trapezoidal Integration)

```
Q_mAh = ( Σ_{k=0}^{N-2} (I_k + I_{k+1}) / 2 × (t_{k+1} − t_k) ) / 3.6
E_mWh = ( Σ_{k=0}^{N-2} (V_k·I_k + V_{k+1}·I_{k+1}) / 2 × (t_{k+1} − t_k) ) / 3.6
```

Unit note: `A·s = 1 C`, 1 mAh = 3.6 C ⇒ divide by 3.6 to get `mAh`; `V·A·s = 1 J`, 1 mWh = 3.6 J ⇒ divide by 3.6 to get `mWh`. SI form:

```
Q_C = Q_mAh × 3.6
E_J = E_mWh × 3.6
```

**Error control**: when the sampling interval is ≤ 1 s, the trapezoidal-integration error for a "low baseline + narrow pulse" comes mainly from pulses being smoothed. If the meter can export a ≥ 10 kS/s raw waveform, **you must integrate the raw waveform**, then compare the result against the 1 s aggregation; when the two differ by > 5%, take the raw waveform as authoritative and record `integration_source` in `metrics.json`.

### 2.2 Average Current and Average Power

```
I_avg_mA = Q_mAh × 1000 / T_s = 1000 × (∫I dt) / T     # A → mA
P_avg_mW = E_mWh × 1000 / T_s = 1000 × (∫VI dt) / T
```

`I_avg` is the **window average**, not a "typical value". If the waveform is "low baseline + periodic spikes", you must also give §2.4's share, otherwise looking at the mean alone underestimates the spike impact.

### 2.3 Energy per Report (this experiment's primary metric)

```
N_periods        = round(T / 60)          # for normalization: 600 s → 10, independent of event count
E_per_report_mJ  = E_mJ / N_periods
Q_per_report_mAh = Q_mAh / N_periods
n_reports        = number of sampling events in the window    # 10–11, used only for V1 validity
```

Why it is the primary metric: it normalizes away "report frequency". Both stacks report every 60 s (N-02), so `E_per_report` and `I_avg` are **equivalent** in this experiment (`E_per_report_mJ = P_avg_mW × 60`), but the former will not lie when "a cell missed a few reports" — so both are computed and reported, cross-checking each other.

**Validation formula** (must hold, otherwise the integration or the counting is wrong):

```
abs(E_per_report_mJ − P_avg_mW × 60) / E_per_report_mJ < 0.02
```

### 2.4 Low-Baseline Share and Floor Estimate

```
frac_below_1mA = count(I_k < 1.0) / N × 100        # %
floor_p5_mA    = 5th percentile current            # low-baseline estimate (robust to noise)
peak_mA        = max(I_k)                           # report only when sample_rate ≥ 10 kS/s
```

- `<1 mA share` is the shape evidence that "sleep actually happened" ([00-protocol.md](00-protocol.md) H3: the two low-power cells should be > 50%).
- `floor_p5` is more robust than `min(I)`: `min` gets dragged down by a single-point glitch.
- `peak` is reported **only under the PPK2 raw waveform**. The `max` of 1 Hz aggregated data is "the largest of the per-second averages", labeled `peak_1s_avg_mA`, and **must not** be written as "peak current" ([04-reference-audit.md](04-reference-audit.md) R-13).

### 2.5 Derived Metrics (optional, must be labeled "derived")

```
E_1h_nominal_mWh = P_avg_mW × 1        # nominal 1-hour energy, for order-of-magnitude comparison
```

**Forbidden**: `E_1h_nominal × 24 × 365`, "2000 mAh gives X days" and other battery-life extrapolations ([00-protocol.md](00-protocol.md) §10 boundary 1).

> `tools/analyze.py` computes `endurance.hours/days` from `--capacity-mah` (default 2000) and prints "2000 mAh battery-life rough estimate" in `summary.md`. This field is **order-of-magnitude reference only**: it must not be written into the conclusion table; when cited, it must be written as "a nominal value linearly extrapolated from this window's average current; it does not constitute a lifetime prediction."

## 3. Validity Determination: What Is Automatic, What Is Manual

**State the boundary first**: `tools/analyze.py` only encodes **V1 (data path)** and the **run-level part of V2** as code, outputting them under `validity.valid` / `validity.reasons[]` / `validity.checks{}` in `metrics.json`; **it does not check V3 (supply path), V4 (environment), or V6 (reset/duration)** — these three rely on `meta.json` fields + manual review.

### 3.1 Automatic (`analyze.py`, exit code 3 triggered by `--require-valid`)

| Check name (`validity.checks`) | Criterion | Failure reason code (`validity.reasons`) | Corresponding contract |
| --- | --- | --- | --- |
| `window_coverage` | the 600 s valid window is covered by samples | `window_short` | V6 duration part |
| `sampling_events` | 10–11 sampling events in the window (4 separate report frames clustered by 2 s count as 1) | `too_few_events` / `too_many_events` | V1 |
| `event_intervals` | adjacent sampling events ≤ 65 s | `event_interval_too_long` | V1 |
| `baseline_current` | baseline cell `median > 10 mA` | `median_below_baseline_threshold` | V2① |
| `sleep_current` / `wake_burst` | low-power cell `median < 5 mA` and `p99 > 20 mA` | `median_above_sleep_threshold` / `no_wake_burst` | V2① |
| `meter_resolution` | the low-power cell's meter must have µA resolution | `meter_resolution_insufficient` | V5 |
| —— | `variant` must be ZB0/ESP0/ZB1/ESP1/ESP1b | `variant_unknown` | metadata |

### 3.2 Manual (`meta.json` + rollup step)

| Criterion | Where to look | Who judges |
| --- | --- | --- |
| **V3** supply path | `meta.usb_off_at` non-empty; `median(I) > 0.1 mA` in the window; wiring photo | executor + reviewer |
| **V4** environment | `meta.env_start` / `meta.env_end`: `\|ΔT\| ≤ 1.5 °C`, `\|ΔRH\| ≤ 5 %RH` | executor + reviewer |
| **V6** reset/duration | `meta.reboot_during_run == false`; `valid_s ≥ 590`; no > 2 s gap (cumulative ≤ 10 s already interpolated); no announce storm on the coordinator side | executor + reviewer |
| **V2②** cross-cell drop | in the rollup table, low-power cell `I_avg ≤ 0.5 ×` same-build baseline | reviewer (manual comparison in rollup table) |
| **V5** upper-bound case | when `meter_resolution_insufficient`, only write "below X µA (upper bound)" | reviewer |

### 3.3 Design Goals (Not Current Status)

`tools/analyze.py`'s correctness goals are in **§8 A1–A6** (constant-current integration, square-wave energy, warmup trim, missing-report determination, gap interpolation boundary, interval calculation). They are "properties the analysis chain should satisfy", **not "criteria already auto-judged on real data"**: for real data, V3/V4/V6 always go through the §3.2 manual step.

Two boundary notes:

- `LIMIT:V5` (insufficient meter resolution) is not a void: the data still goes into the table, but all µA-level conclusions for that cell are written as "below X µA (meter noise-floor upper bound)".
- The old "auto-judge V3→V1→V6→V4→V2→V5 in numbering order" wording is deleted: `analyze.py` only implements the checks listed in §3.1.

## 4. Handling Repeats and Ordering

### 4.1 Combining n=2

Each cell has two independent runs `r1`, `r2`, **not merged into a single number**:

```
cell = { lo: min(v1, v2), hi: max(v1, v2), mid: (v1+v2)/2, n: 2 }
```

- Reports always write the interval `[lo, hi]`; `mid` is reference only and labeled "midpoint of two repeats".
- **Forbidden** to compute standard deviation, standard error, confidence interval, or p-value (these quantities are meaningless at n=2). Violating this counts as faking precision.

### 4.2 Cross-Cell Difference

```
Δ(B−A) = [ lo(B) − hi(A),  hi(B) − lo(A) ]
```

This is a **conservative interval**: take the least favorable combination of the two intervals' endpoints. Determination:

| Condition | Wording |
| --- | --- |
| `lo(Δ) > 0` | "B higher than A, difference interval `[lo, hi]`" |
| `hi(Δ) < 0` | "B lower than A, difference interval `[lo, hi]`" (if comparing low-power cells, take the opposite sign when writing the drop) |
| interval crosses 0 | "two repeats insufficient to resolve (interval crosses 0), no difference claimed" |

### 4.3 Order Check (Whether ABBA Worked)

For each cell's two runs, compare `r1` and `r2`:

```
drift = |v(r1) − v(r2)| / mid
```

- `drift ≤ 10%`: treat as repeatable, enter the table normally.
- `10% < drift ≤ 25%`: add "X% between-repeat difference" in the table; the conclusion is downgraded to "directional".
- `drift > 25%`: the cell is not repeatable → excluded from cross-cell comparison; write it into the "observed findings" of [07-limitations.md](07-limitations.md).

Then do one more drift check by sequence position: sort the 10 runs' `I_avg` by `seq`, and see whether a monotonic trend appears (e.g. the last 5 consistently higher than the first 5). If a monotonic trend with magnitude > 10% appears, it means the 10 runs spanned past an environment change → all conclusions get the "time drift present" qualifier.

## 5. How to Write Conclusions

### 5.1 Allowed Phrasing

> Under <600 s window>, <n=2>, <ABBA order>, <BAT 3.8 V> conditions, <cell B>'s average current is `[lo, hi]` mA, <cell A>'s is `[lo, hi]` mA; observed difference `Δ = [lo, hi]` mA (**direction**: B lower/higher). Mechanistically attributable to <poll period / DTIM wake / association overhead / frame length>, supported by <frac_below_1mA comparison / parameter sweep / waveform shape>. The result is not extrapolated to <other hardware / long term / battery life>.

### 5.2 Forbidden Phrasing

| Forbidden | Why | Change to |
| --- | --- | --- |
| "Zigbee saves X% power vs ESPHome" | cross-device universal assertion | "under this device/this contract, the per-report energy difference between ZB1 and ESP1 is …" |
| "low power only works for Wi-Fi" | writes test conditions as a protocol property | "under <conditions> neither group entered the expected sleep state" ([04-reference-audit.md](04-reference-audit.md) R-14) |
| "about 15 µA, consistent with official" | unmeasured consistency assertion | "below the meter noise floor (upper bound X µA)" or "measured `[lo, hi]` µA" |
| "significantly lower" | n=2 has no significance to claim | "observed difference `[lo, hi]`, interval does not cross 0" |
| "can run Y days" | extrapolation | give only "nominal 1 h energy", and note it does not constitute a lifetime prediction |
| "difference mainly from the protocol stack" | no factor decomposition done | "difference is consistent with <observable mechanism>; no factor decomposition done, cannot rule out <other>" |

### 5.3 Conclusion Paragraph Structure (Fixed Four Parts)

1. **Observation**: numbers + interval + conditions.
2. **Validity**: which criteria passed, which `VOID`, which `LIMIT`.
3. **Mechanism**: candidate explanation + the evidence supporting it + alternative explanations not ruled out.
4. **Boundary**: what it is not extrapolated to.

## 6. Result Table Template (Rollup Layer)

The `reports/summary.md` table (one row per cell, interval from two repeats):

| Cell | n | I_avg (mA) | P_avg (mW) | E/report (mJ) | <1 mA share | floor_p5 (mA) | n_reports | verdict |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| ZB0 | 2 | `[lo, hi]` | `[lo, hi]` | `[lo, hi]` | `[lo, hi]%` | `[lo, hi]` | 10–11 | OK |
| ZB1 | 2 | | | | | | | |
| ESP0 | 2 | | | | | | | |
| ESP1 | 2 | | | | | | | |
| ESP1b (pilot) | 2 | | | | | | | |

Difference table (only fill comparisons that pass validity and are not `LIMIT:V5`):

| Comparison | Metric | Δ interval | Direction | Crosses 0? |
| --- | --- | --- | --- | --- |
| ESP0 − ZB0 | I_avg (mA) | | | |
| ZB1 − ZB0 | I_avg (mA) | | | |
| ESP1 − ESP0 | I_avg (mA) | | | |
| ESP1 − ZB1 | E/report (mJ) | | | |
| ESP1b − ESP1 | E/report (mJ) | | | pilot |

## 7. Raw Data Archive Naming

```
runs/
└── <YYYY-MM-DD>-<variant>-r<N>/          # e.g. 2026-12-08-zb1-r1
    ├── meta.json                          # fields from 03-matrix §6
    ├── samples.csv                        # canonical samples time_s,voltage_v,current_a (analyze.py input)
    ├── samples.ingest.json                # sidecar: meter/sample rate/coverage (PPK2 or canonical generated)
    ├── meter-export.csv                   # meter native export (kept verbatim before conversion)
    ├── timeline.txt                       # manual time points
    ├── deviations.md                      # deviation log (keep even if empty)
    ├── notes.md                           # observation notes
    └── reports/
        ├── metrics.json                   # generated by analyze.py
        └── summary.md                     # human-readable per-run summary
```

Rules:

- `<variant>` only uses `zb0|zb1|esp0|esp1|esp1b` (lowercase, no spaces).
- Date uses the **local date** (consistent with the date part of `meta.started_at`).
- When rerunning the same cell, `r<N>` increments, **do not** overwrite the old directory; a void run keeps its directory, the `VOID` reason is recorded in `deviations.md`, and it is noted in `meta.notes` (`meta.json` has no `verdict` field; `validity` is computed on the spot by `analyze.py`).
- `samples.csv` column names are fixed: `time_s, voltage_v, current_a` (see `tools/power/canonical.py`); time must be **strictly increasing**, otherwise `analyze.py` errors immediately.
- The meter's native export is named `meter-export.csv`, kept alongside `samples.csv` (to cross-check whether the conversion distorted anything). **Do not** hand-edit `samples.csv`.
- Once `metrics.json` is written into an archive directory, stop editing it (only append `ERR`/notes to `deviations.md`), to guarantee traceability.

## 8. Analysis Script Acceptance

| # | Acceptance | Method |
| --- | --- | --- |
| A1 | constant-current integration error < 0.1% | synthesize an `I = 10 mA` square wave for 600 s; `Q` should be `1.6667 mAh` |
| A2 | square-wave energy error < 0.1% | synthesize `V=3.8, I = 0/100 mA` alternating 1 s each; theoretical `E` known |
| A3 | warmup trim correct | synthesize first 180 s at 100 mA, next 600 s at 10 mA; `I_avg` must be ≈ 10 mA (only verify the **trim logic**; the two stacks' real-data warmup differs, see [02-controlled-variables.md](02-controlled-variables.md) §2.5) |
| A4 | missing-report determination correct | construct 9 reports → `VOID:V1` |
| A5 | gap interpolation boundary | 9 s gap → interpolated ok; 11 s gap → `VOID:V6` |
| A6 | interval calculation | `v1=1, v2=3` → `lo=1, hi=3`; `A=[1,2], B=[5,6]` → `Δ=[3,5]` |

Any failure → fix the script first, no "manual calculation to fill in".

Related: [00-protocol.md](00-protocol.md) §9 statistical conventions, [07-limitations.md](07-limitations.md), [08-results-template.md](08-results-template.md).