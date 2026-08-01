param(
    [string]$Port = ""
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$repoRoot = Split-Path $PSScriptRoot -Parent
$firmwarePath = Join-Path $repoRoot "firmware\chatg-pet-muse.factory.bin"
$checksumPath = Join-Path $repoRoot "firmware\chatg-pet-muse.factory.sha256"
$venvRoot = Join-Path $repoRoot ".venv-flash"
$venvPython = Join-Path $venvRoot "Scripts\python.exe"

try {
    Write-Step "Checking firmware"
    if (-not (Test-Path $firmwarePath)) { throw "Factory firmware is missing: $firmwarePath" }
    if (-not (Test-Path $checksumPath)) { throw "Checksum file is missing: $checksumPath" }

    $expectedHash = ((Get-Content $checksumPath -TotalCount 1).Trim() -split "\s+")[0].ToUpperInvariant()
    $actualHash = (Get-FileHash -Algorithm SHA256 $firmwarePath).Hash.ToUpperInvariant()
    if ($expectedHash -ne $actualHash) {
        throw "Firmware checksum mismatch. Do not flash this file."
    }
    Write-Ok "Firmware SHA-256 verified: $actualHash"

    if ($Port -and $Port -notmatch "^COM\d+$") {
        throw "Invalid port '$Port'. Use a value such as COM19."
    }

    if (-not $Port) {
        Write-Step "Finding the Muse bootloader port"
        $serialPorts = @(Get-CimInstance Win32_SerialPort -ErrorAction SilentlyContinue |
            Where-Object {
                ("$($_.PNPDeviceID) $($_.Name) $($_.Description)") -match "VID_303A&PID_1001"
            })
        if ($serialPorts.Count -eq 0) {
            throw @"
No Muse bootloader COM port was found.

1. Unplug the Muse Radio.
2. Hold BOOT.
3. Connect USB, or tap RESET while BOOT stays held.
4. Release BOOT after the Windows connection sound.
5. Run FLASH_FIRMWARE.cmd again.
"@
        }
        if ($serialPorts.Count -gt 1) {
            $names = ($serialPorts | ForEach-Object { $_.DeviceID }) -join ", "
            throw "Several Espressif bootloader ports were found: $names. Run FLASH_FIRMWARE.cmd -Port COMx."
        }
        $Port = [string]$serialPorts[0].DeviceID
    }
    Write-Ok "Bootloader port: $Port"

    Write-Step "Preparing esptool"
    if (-not (Test-Path $venvPython)) {
        $python = Find-PythonLauncher
        if (-not $python) {
            throw "Python 3.9 or newer was not found. Run INSTALL_WINDOWS.cmd first."
        }
        Invoke-PythonCommand -Python $python -Arguments @("-m", "venv", $venvRoot)
    }

    if (-not (Test-NativeCommand -FilePath $venvPython -Arguments @(
        "-c", "import importlib.metadata as m; raise SystemExit(m.version('esptool') != '5.2.0')"
    ))) {
        Invoke-NativeCommand -FilePath $venvPython -Arguments @(
            "-m", "pip", "install", "--disable-pip-version-check", "esptool==5.2.0"
        ) -FailureMessage "esptool could not be installed."
    }

    Write-Step "Flashing ChatG-PET Muse"
    $env:PYTHONIOENCODING = "utf-8"
    $env:PYTHONUTF8 = "1"
    Invoke-NativeCommand -FilePath $venvPython -Arguments @(
        "-m", "esptool", "--chip", "esp32s3", "--port", $Port,
        "--baud", "921600", "--before", "no-reset", "--after", "hard-reset",
        "write-flash", "0x0", $firmwarePath
    ) -FailureMessage "esptool failed."

    Write-Ok "Firmware flashed. The Muse Radio is restarting."
    exit 0
}
catch {
    Write-Host "`n[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
