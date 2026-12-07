# Host test runner (Windows / PowerShell). Requires gcc on PATH (tested with
# w64devkit GCC 16.2 and MinGW; any C11 compiler with libm works).
#
#   pwsh -File tests/host/run_tests.ps1            # build + run
#   pwsh -File tests/host/run_tests.ps1 -Clean     # wipe the build dir first
#
# Exit code 0 = all tests passed.
[CmdletBinding()]
param(
    [string]$Cc = 'gcc',
    [switch]$Clean
)

$ErrorActionPreference = 'Stop'
$root = Resolve-Path (Join-Path $PSScriptRoot '..\..')
$outDir = Join-Path $root 'build\host-tests'
$zclDir = Join-Path $root 'components\zcl_units'

if ($Clean -and (Test-Path $outDir)) {
    Remove-Item -Recurse -Force $outDir
}
New-Item -ItemType Directory -Force -Path $outDir | Out-Null

$ccPath = (Get-Command $Cc -ErrorAction SilentlyContinue)
if (-not $ccPath) {
    Write-Error "C compiler '$Cc' not found on PATH"
}
Write-Host "== compiler: $(& $Cc --version | Select-Object -First 1)"

$common = @('-std=c11', '-Wall', '-Wextra', '-Werror')

$targets = @(
    @{
        Name = 'zcl_units'
        Output = Join-Path $outDir 'test_zcl_units.exe'
        Sources = @(
            (Join-Path $PSScriptRoot 'test_zcl_units.c'),
            (Join-Path $zclDir 'zcl_units.c')
        )
        Includes = @('-I', (Join-Path $zclDir 'include'))
        Extra = @('-lm')
    },
    @{
        # Compiles the REAL main/experiment_sensor.h (alias layer + #error contract)
        # against a stub esp_err.h: proves the generated macros resolve.
        Name = 'experiment_contract'
        Output = Join-Path $outDir 'test_experiment_contract.exe'
        Sources = @((Join-Path $PSScriptRoot 'test_experiment_contract.c'))
        Includes = @('-I', (Join-Path $PSScriptRoot 'stub'), '-I', (Join-Path $root 'main'))
        Extra = @()
    }
)

$failed = 0
foreach ($t in $targets) {
    Write-Host "`n== build $($t.Name)"
    $cmd = @($Cc) + $common + $t.Includes + $t.Sources + @('-o', $t.Output) + $t.Extra
    Write-Host ('   ' + ($cmd -join ' '))
    & $Cc @($common + $t.Includes + $t.Sources + @('-o', $t.Output) + $t.Extra)
    if ($LASTEXITCODE -ne 0) {
        Write-Host "   BUILD FAILED: $($t.Name)"
        $failed++
        continue
    }

    Write-Host "== run $($t.Name)"
    & $t.Output
    if ($LASTEXITCODE -ne 0) {
        Write-Host "   TEST FAILED: $($t.Name)"
        $failed++
    }
}

Write-Host ''
if ($failed -ne 0) {
    Write-Host "FAILED: $failed target(s)"
    exit 1
}
Write-Host 'ALL HOST TESTS PASSED'
exit 0