# Build one variant of the Zigbee env-sensor firmware.
#
#   .\build.ps1 -Variant zb0                  # ZB0 always-on baseline
#   .\build.ps1 -Variant zb1                  # ZB1 sleepy low-power
#   .\build.ps1 -Variant zb1 -DebugOverlay    # ZB1 + console+logs (join debugging)
#   .\build.ps1 -Variant zb0 -Clean -VendorDeps
#
# (-DebugOverlay, not -Debug: PowerShell reserves -Debug as a common parameter.)
#
# The variant is expressed ONLY through the sdkconfig fragment list passed to
# idf.py (-D SDKCONFIG_DEFAULTS="sdkconfig.defaults;<variant>[;debug]"); the source
# tree is shared, so the two images cannot drift in sensor/report behaviour.
#
# ESP-IDF selection (team rule 11: acceptance builds run on the Linux build host):
#   * IDF_PATH set in the environment, or -IdfPath given explicitly -> used.
#   * otherwise this script FAILS. A local (Windows) toolchain is only used when the
#     caller passes -AllowLocalIdf, and that mode is for syntax diagnostics only --
#     never for an image that is used as acceptance evidence.
#
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('zb0', 'zb1')]
    [string]$Variant,

    [switch]$DebugOverlay,
    [switch]$Clean,
    [switch]$VendorDeps,

    [string]$IdfPath = '',
    [switch]$AllowLocalIdf,
    [string]$BuildRoot
)

$ErrorActionPreference = 'Stop'
$repo = $PSScriptRoot

# ---------------------------------------------------------------- ESP-IDF env
if (-not $IdfPath) { $IdfPath = $env:IDF_PATH }
if (-not $IdfPath -and $AllowLocalIdf) {
    foreach ($c in @('D:\esp\v6.1\esp-idf', 'C:\esp\v6.1\esp-idf', 'C:\Espressif\frameworks\esp-idf-v6.1')) {
        if (Test-Path (Join-Path $c 'tools\idf.py')) { $IdfPath = $c; break }
    }
}
if (-not $IdfPath -or -not (Test-Path (Join-Path $IdfPath 'tools\idf.py'))) {
    throw ("ESP-IDF not found. Set IDF_PATH or pass -IdfPath <idf> (expected <idf>\tools\idf.py). " +
        "Acceptance builds must run on the Linux build host (idf-vm); a local toolchain is only " +
        "accepted together with -AllowLocalIdf, and then only as a syntax diagnostic.")
}
if ($AllowLocalIdf) {
    Write-Host '== WARNING: -AllowLocalIdf given. A local build is a SYNTAX DIAGNOSTIC only.'
    Write-Host '   Experiment acceptance builds must be produced on the Linux build host (idf-vm).'
}
if (-not $env:IDF_PATH) {
    Write-Host "== activating ESP-IDF from $IdfPath"
    Push-Location $IdfPath
    try { . (Join-Path $IdfPath 'export.ps1') } finally { Pop-Location }
} else {
    Write-Host "== using active ESP-IDF at $env:IDF_PATH"
}

# ---------------------------------------------------------------- variants
$variantName = $Variant
if ($DebugOverlay) { $variantName = "$Variant-debug" }

if (-not $BuildRoot) { $BuildRoot = Join-Path $repo 'build' }
$buildDir = Join-Path $BuildRoot $variantName

$fragments = @('sdkconfig.defaults', "sdkconfig.defaults.$Variant")
if ($DebugOverlay) {
    $fragments += 'sdkconfig.defaults.debug'
    Write-Host '== DEBUG overlay: console + INFO logs enabled -- power numbers are INVALID for this image'
}
foreach ($f in $fragments) {
    if (-not (Test-Path (Join-Path $repo $f))) { throw "missing sdkconfig fragment: $f" }
}
$mergedDefaults = ($fragments -join ';')

if ($VendorDeps) {
    Write-Host '== vendoring managed_components (offline build)'
    & (Join-Path $repo 'scripts\vendor_deps.ps1') -Force
    if ($LASTEXITCODE -ne 0) { throw 'vendor_deps.ps1 failed' }
}

if ($Clean -and (Test-Path $buildDir)) {
    Write-Host "== clean $buildDir"
    Remove-Item -Recurse -Force $buildDir
}

# ---------------------------------------------------------------- build
$idfPy = Join-Path $IdfPath 'tools\idf.py'
$py = if (Get-Command python -ErrorAction SilentlyContinue) { 'python' } else { 'python3' }

$sdkconfigPath = Join-Path $buildDir 'sdkconfig'
$idfArgs = @(
    $idfPy,
    '-B', $buildDir,
    '-D', 'IDF_TARGET=esp32c5',
    '-D', "SDKCONFIG=$sdkconfigPath",
    '-D', "SDKCONFIG_DEFAULTS=$mergedDefaults",
    'build'
)

Write-Host ''
Write-Host '== idf.py command'
Write-Host ("   {0} {1}" -f $py, ($idfArgs -join ' '))
Write-Host ("   cwd: {0}" -f $repo)
Write-Host ("   SDKCONFIG_DEFAULTS={0}" -f $mergedDefaults)
Write-Host ''

Push-Location $repo
try {
    & $py @idfArgs
    $rc = $LASTEXITCODE
} finally {
    Pop-Location
}

if ($rc -ne 0) {
    Write-Host "BUILD FAILED ($variantName), exit $rc" -ForegroundColor Red
    exit $rc
}

$binDir = Join-Path $buildDir '.'
$appBin = Get-ChildItem -Path $buildDir -Filter 'zb_env_sensor.bin' -ErrorAction SilentlyContinue
Write-Host ''
Write-Host "== build OK: $variantName"
if ($appBin) {
    Write-Host ("   app image : {0} ({1} bytes)" -f $appBin.FullName, $appBin.Length)
} else {
    Write-Host "   app image : not found under $buildDir"
}
Write-Host ("   sdkconfig : {0}" -f $sdkconfigPath)
Write-Host ''
Write-Host "Flash (no reset games; USB-Serial/JTAG):"
Write-Host ("   {0} {1} -B {2} -p COM4 flash" -f $py, $idfPy, $buildDir)
exit 0