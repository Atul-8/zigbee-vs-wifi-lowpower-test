# Vendor the pre-built Zigbee stack into this repository, so the firmware can be
# built on a machine without access to components.espressif.com.
#
#   .\scripts\vendor_deps.ps1
#   .\scripts\vendor_deps.ps1 -ReferenceRoot D:\path\to\Temperature_Humidity_HA
#   .\scripts\vendor_deps.ps1 -Destination .\managed_components -Force
#
# Copying (not linking) is deliberate: managed_components/ is git-ignored in this
# repository, so an offline build machine only needs this script plus a reference
# checkout that already has the component downloaded.
#
# Exit codes: 0 = ok (copied or already identical), 1 = source missing/incomplete.
[CmdletBinding()]
param(
    [string]$ReferenceRoot = 'E:\_00AE_PROJECR\esp32c5_project\zigbee_application\Temperature_Humidity_HA',
    [string]$Destination,
    [string]$Component = 'espressif__esp-zigbee-lib',
    [switch]$Force
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot

if (-not $Destination) { $Destination = Join-Path $repo 'managed_components' }

$sourceComponent = Join-Path (Join-Path $ReferenceRoot 'managed_components') $Component
$targetComponent = Join-Path $Destination $Component

Write-Host "== source     : $sourceComponent"
Write-Host "== destination: $targetComponent"

if (-not (Test-Path $sourceComponent)) {
    Write-Error "source component not found. Reference checkout must have run an idf.py build once (or use network access to the component registry)."
    exit 1
}

# The registry verifies this hash; keeping it next to the copy lets the build fail
# loudly instead of silently using a modified/partial component.
$sourceHash = Join-Path $sourceComponent '.component_hash'
if (-not (Test-Path $sourceHash)) {
    Write-Error "missing .component_hash in $sourceComponent -- incomplete component checkout"
    exit 1
}
$hash = (Get-Content -Raw $sourceHash).Trim()
Write-Host "== component hash: $hash"

if ((Test-Path $targetComponent) -and -not $Force) {
    # Idempotent re-run: report and stop rather than copying over a build in flight.
    Write-Host '== already present (use -Force to overwrite)'
    exit 0
}

if (Test-Path $targetComponent) { Remove-Item -Recurse -Force $targetComponent }
New-Item -ItemType Directory -Force -Path $Destination | Out-Null

Copy-Item -Recurse -Force -LiteralPath $sourceComponent -Destination $targetComponent

# Copy any sibling managed components a future dependency might need, without
# pulling in the reference project's unrelated ones (MQTT, Wi-Fi helpers).
Get-ChildItem (Join-Path $ReferenceRoot 'managed_components') -Directory |
    Where-Object { $_.Name -like 'espressif__*' -and $_.Name -ne $Component } |
    ForEach-Object { Write-Host "== note: $($_.Name) NOT copied (not a dependency of this firmware)" }

$copiedHash = Join-Path $targetComponent '.component_hash'
if (-not (Test-Path $copiedHash)) {
    Write-Error "copy incomplete: $copiedHash missing"
    exit 1
}
if ((Get-Content -Raw $copiedHash).Trim() -ne $hash) {
    Write-Error 'component hash mismatch after copy'
    exit 1
}

$files = Get-ChildItem -Recurse -File -LiteralPath $targetComponent
$bytes = ($files | Measure-Object -Property Length -Sum).Sum
Write-Host ("== copied {0} files, {1:N0} bytes" -f $files.Count, $bytes)
Write-Host '== done: managed_components is populated, idf.py build can run offline'
exit 0