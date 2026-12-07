"""Tools for the Zigbee vs ESPHome experiment contract.

Modules:
- ``gen_configs``  — render firmware artifacts from ``experiment.yaml``
- ``check_parity`` — static parity checks across Zigbee and ESPHome sides

Kept as a package so ``python -m tools.check_parity`` and unit tests can import
the helpers without relying on the current working directory.
"""