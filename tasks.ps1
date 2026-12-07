# tasks.ps1 — umbrella repository entry points.
#
#   .\tasks.ps1 gen     # regenerate firmware-zigbee header + ESPHome package
#   .\tasks.ps1 check   # parity checks (0=PASS, 1=FAIL, 2=PENDING)
#   .\tasks.ps1 test    # stdlib unittest suite (no network)
#
# Exit-code discipline: `$code` starts at 1 (fail closed), is replaced with the
# native command's `$LASTEXITCODE` after it returns, and is forced back to 1 by
# the catch block if PowerShell throws before that assignment.
#
# Native stderr note: python/unittest write progress to stderr. Under
# ErrorActionPreference='Stop' (especially Windows PowerShell 5.1, where
# $PSNativeCommandUseErrorActionPreference does not exist) that would terminate
# the script mid-command and turn a successful test run into exit 1. The native
# calls therefore run under 'Continue'; only their exit code decides success.

[CmdletBinding()]
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('gen', 'check', 'test')]
    [string]$Action
)

$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$root = $PSScriptRoot
$code = 1

Push-Location $root
try {
    $python = (Get-Command python -ErrorAction Stop).Source

    $ErrorActionPreference = 'Continue'
    switch ($Action) {
        'gen' {
            & $python tools/gen_configs.py
        }
        'check' {
            & $python tools/check_parity.py
        }
        'test' {
            & $python -m unittest discover -s tools/tests -v
        }
    }

    $code = $LASTEXITCODE
    if ($null -eq $code) { $code = 0 }
    if ($code -ne 0) {
        Write-Host "tasks.ps1 $Action failed (exit $code)" -ForegroundColor Red
    }
}
catch {
    Write-Host "tasks.ps1 $Action failed: $($_.Exception.Message)" -ForegroundColor Red
    $code = 1
}
finally {
    $ErrorActionPreference = 'Stop'
    Pop-Location
}
exit $code