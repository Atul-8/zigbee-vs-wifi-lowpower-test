#Requires -Version 5.1
<#
.SYNOPSIS
    firmware-esphome 配置校验脚本：静态一致性检查 + esphome config 逐个变体校验。

.DESCRIPTION
    步骤：
      1. 准备变体用的临时 secrets.yaml（从 secrets.example.yaml 复制，已被 .gitignore 忽略）
      2. python scripts/check_variants.py —— 不需要 ESPHome 的受控变量断言
      3. esphome config variants/*.yaml —— ESPHome 2026.11 官方 schema 校验
      4. 可选 -Compile：esphome compile 并检查生成的 sdkconfig 里
         CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG 未启用（需要 ESP-IDF 工具链，会下载 ~1GB+）

.PARAMETER Install
    创建 .venv 并 pip install esphome（只装 Python 包，不下载 platformio 工具链）。

.PARAMETER Compile
    额外执行 esphome compile（会触发 platformio 的 ESP-IDF 工具链下载，耗时很长）。

.PARAMETER Variants
    只校验指定变体（不带 .yaml 后缀），默认四个全部。

.EXAMPLE
    .\validate.ps1 -Install
    .\validate.ps1
    .\validate.ps1 -Compile -Variants esp0-baseline

.NOTES
    只做配置层校验；真正的功耗结论必须来自硬件实测。
#>
[CmdletBinding()]
param(
    [switch]$Install,
    [switch]$Compile,
    [string[]]$Variants = @('esp0-baseline', 'esp1-light-sleep', 'esp1b-deep-sleep', 'debug-usb-logs')
)

$ErrorActionPreference = 'Stop'
if (Get-Variable -Name PSNativeCommandUseErrorActionPreference -ErrorAction SilentlyContinue) {
    $PSNativeCommandUseErrorActionPreference = $false
}

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Push-Location $root
try {
    $python = Join-Path $root '.venv\Scripts\python.exe'
    $esphome = Join-Path $root '.venv\Scripts\esphome.exe'

    # ---------------------------------------------------------------- 0) venv
    if ($Install) {
        if (-not (Test-Path $python)) {
            Write-Host '[0] 创建 .venv ...'
            python -m venv .venv
            if ($LASTEXITCODE -ne 0) { throw "python -m venv 失败（exit $LASTEXITCODE）" }
        }
        Write-Host '[0] pip install esphome ...'
        & $python -m pip install --disable-pip-version-check --upgrade esphome
        if ($LASTEXITCODE -ne 0) { throw "pip install esphome 失败（exit $LASTEXITCODE）" }
    }

    if (-not (Test-Path $esphome)) {
        throw '未找到 .venv\Scripts\esphome.exe：先运行 .\validate.ps1 -Install（需要一个能联网的 Python 环境）'
    }

    Write-Host ('[0] esphome 版本：' + ((& $esphome version) -join ' '))

    # ------------------------------------------------------------- 1) secrets
    # ESPHome 的 !secret 查找顺序：含 !secret 的文件所在目录 → 主配置所在目录。
    # 我们的 !secret 在 common/base.yaml，主配置在 variants/，
    # 因此 secrets.yaml 需要放在 variants/（已在 .gitignore 中）。
    $secretsPath = Join-Path $root 'variants\secrets.yaml'
    if (-not (Test-Path $secretsPath)) {
        Copy-Item (Join-Path $root 'secrets.example.yaml') $secretsPath
        Write-Host "[1] 已从 secrets.example.yaml 生成占位 $secretsPath（gitignored，仅供 config 校验）"
    }
    else {
        Write-Host "[1] 复用已有 $secretsPath"
    }

    # --------------------------------------------------- 2) 静态一致性检查
    Write-Host '[2] 静态受控变量检查（scripts/check_variants.py）...'
    & $python (Join-Path $root 'scripts\check_variants.py') --root $root
    if ($LASTEXITCODE -ne 0) { throw "check_variants.py 失败（exit $LASTEXITCODE）" }

    # ------------------------------------------------ 3) esphome config 校验
    $logDir = Join-Path $root '.validate-out'
    New-Item -ItemType Directory -Force -Path $logDir | Out-Null
    foreach ($variant in $Variants) {
        $file = "variants\$variant.yaml"
        if (-not (Test-Path (Join-Path $root $file))) { throw "变体不存在：$file" }
        $log = Join-Path $logDir "$variant.log"
        $errLog = Join-Path $logDir "$variant.err.log"
        Write-Host "[3] esphome config $file ..."
        # 注意：Windows PowerShell 5.1 里对原生命令做 2>&1 / *> 重定向会把 stderr
        # (ESPHome 的 INFO 日志) 变成 ErrorRecord，配合 $ErrorActionPreference=Stop
        # 会直接中止脚本。所以用 Start-Process 自己收 stdout/stderr，只信 ExitCode。
        $proc = Start-Process -FilePath $esphome -ArgumentList @('config', $file) `
            -NoNewWindow -Wait -PassThru -RedirectStandardOutput $log -RedirectStandardError $errLog
        if ($proc.ExitCode -ne 0) {
            Get-Content $log, $errLog -ErrorAction SilentlyContinue | Select-Object -Last 40 | ForEach-Object { Write-Host $_ }
            throw "esphome config $file 失败（exit $($proc.ExitCode)，日志 $log / $errLog）"
        }
        Remove-Item $errLog -ErrorAction SilentlyContinue
        Write-Host "    OK: $file（日志 $log）"
    }

    # ------------------------------------------------------- 4) 可选编译
    if ($Compile) {
        foreach ($variant in $Variants) {
            if ($variant -eq 'debug-usb-logs') { continue }   # 排障变体不参与计量，不编译
            $file = "variants\$variant.yaml"
            $log = Join-Path $logDir "$variant.compile.log"
            $errLog = Join-Path $logDir "$variant.compile.err.log"
            Write-Host "[4] esphome compile $file（首次会下载 ESP-IDF 工具链，可能非常久）..."
            $proc = Start-Process -FilePath $esphome -ArgumentList @('compile', $file) `
                -NoNewWindow -Wait -PassThru -RedirectStandardOutput $log -RedirectStandardError $errLog
            if ($proc.ExitCode -ne 0) {
                Get-Content $log, $errLog -ErrorAction SilentlyContinue | Select-Object -Last 40 | ForEach-Object { Write-Host $_ }
                throw "esphome compile $file 失败（exit $($proc.ExitCode)，日志 $log / $errLog）"
            }

            # 生成的 sdkconfig 必须不启用 USB Serial/JTAG 控制台
            $sdkconfig = Get-ChildItem -Path (Join-Path $root '.esphome') -Recurse -Filter sdkconfig -ErrorAction SilentlyContinue |
                Where-Object { $_.FullName -match "[\\/]build[\\/]$variant[\\/]" } |
                Select-Object -First 1
            if (-not $sdkconfig) {
                Write-Warning "未找到 $variant 的 sdkconfig，跳过 USB Serial/JTAG 控制台检查"
                continue
            }
            $usj = Select-String -Path $sdkconfig.FullName -Pattern '^CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y' -ErrorAction SilentlyContinue
            if ($usj) {
                throw "$($sdkconfig.FullName) 里 CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG=y（计量变体不允许初始化 USB 控制台）"
            }
            Write-Host "    OK: $variant sdkconfig 未启用 CONFIG_ESP_CONSOLE_USB_SERIAL_JTAG（$($sdkconfig.FullName)）"
        }
    }
    else {
        Write-Host '[4] 跳过 esphome compile（未加 -Compile；且本机未安装 ESP-IDF 工具链）'
    }

    Write-Host ''
    Write-Host '全部校验通过。'
}
finally {
    Pop-Location
}