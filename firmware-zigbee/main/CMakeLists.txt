idf_component_register(SRC_DIRS "."
                       INCLUDE_DIRS "."
                       REQUIRES nvs_flash esp-zigbee-lib bme680 zcl_units esp_timer esp_pm console)

# The Zigbee SDK 1.x compat headers emit #warning on purpose; keep the notices
# visible but do not fail the build on them (-Werror is enabled by IDF).
target_compile_options(${COMPONENT_LIB} PRIVATE -Wno-error=cpp)