# Compile one ESPHome variant (one-command reproduce).
#
#   .\compile.ps1 -Variant esp0      # ESPHome 常在线
#   .\compile.ps1 -Variant esp1      # ESPHome 浅睡
#   .\compile.ps1 -Variant esp1b     # ESPHome 深睡
#   .\compile.ps1 -Variant debug     # USB 日志调试
#
# Output: variants\.esphome\build\<variant-name>\build\firmware.factory.bin
# Requires: variants\secrets.yaml (copy from secrets.example.yaml and fill in).
# ESPHome toolchain is resolved from .venv if present, else from PATH.

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('esp0', 'esp1', 'esp1b', 'esp1b10', 'debug')]
    [string]$Variant
)

$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot

$yamlMap = @{
    esp0    = 'esp0-baseline.yaml'
    esp1    = 'esp1-light-sleep.yaml'
    esp1b   = 'esp1b-deep-sleep.yaml'
    esp1b10 = 'esp1b-deep-sleep-10s50s.yaml'
    debug   = 'debug-usb-logs.yaml'
}
$yaml = $yamlMap[$Variant]

$esphome = Join-Path $repo '.venv\Scripts\esphome.exe'
if (-not (Test-Path $esphome)) { $esphome = 'esphome' }

Write-Host "==> esphome compile variants\$yaml"
& $esphome compile "variants\$yaml"
exit $LASTEXITCODE