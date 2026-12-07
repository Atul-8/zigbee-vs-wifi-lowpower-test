# 一键编译 esp1b-deep-15s45s
$root = Split-Path -Parent $PSScriptRoot
& "$root\firmware-esphome\compile.ps1" -Variant esp1b
