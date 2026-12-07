# 一键编译 esp1-light-sleep
$root = Split-Path -Parent $PSScriptRoot
& "$root\firmware-esphome\compile.ps1" -Variant esp1
