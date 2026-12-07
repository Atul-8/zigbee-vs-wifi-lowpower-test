idf_component_register(SRC_DIRS "."
                       INCLUDE_DIRS "include"
                       REQUIRES "")

# Pure C, no ESP-IDF headers: the same two files are compiled by the host test
# runner in tests/host/ (gcc -lm), so keep them free of IDF dependencies.