# 一键编译 esp0-always-on
$root = Split-Path -Parent $PSScriptRoot
& "$root\firmware-esphome\compile.ps1" -Variant esp0
