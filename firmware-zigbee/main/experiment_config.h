/*
 * AUTO-GENERATED, DO NOT EDIT.
 *
 * Source: experiment.yaml (schema_version: 1)
 * Generator: tools/gen_configs.py
 *
 * Change experiment.yaml and re-run tools/gen_configs.py; never edit
 * this header by hand.
 */
#ifndef EXPERIMENT_CONFIG_H
#define EXPERIMENT_CONFIG_H

#define EXPERIMENT_SAMPLE_INTERVAL_MS (60000)
#define EXPERIMENT_GAS_INTERVAL_MS (60000)
#define EXPERIMENT_WARMUP_SAMPLES (3)

#define EXPERIMENT_I2C_SDA (9)
#define EXPERIMENT_I2C_SCL (10)
#define EXPERIMENT_I2C_HZ (100000)
#define EXPERIMENT_I2C_ADDR (0x76)

#define EXPERIMENT_OS_TEMP (8)
#define EXPERIMENT_OS_PRES (4)
#define EXPERIMENT_OS_HUM (4)
#define EXPERIMENT_IIR_FILTER (3)

#define EXPERIMENT_HEATER_TEMP_C (320)
#define EXPERIMENT_HEATER_DUR_MS (150)

#define EXPERIMENT_REPORT_INTERVAL_MS (60000)
#define EXPERIMENT_WINDOW_MS (600000)

#endif /* EXPERIMENT_CONFIG_H */
