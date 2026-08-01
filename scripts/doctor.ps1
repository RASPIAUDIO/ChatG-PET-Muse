Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$repoRoot = Split-Path $PSScriptRoot -Parent
$failures = 0

function Report-Check {
    param(
        [bool]$Passed,
        [string]$Success,
        [string]$Failure,
        [switch]$Optional
    )
    if ($Passed) {
        Write-Ok $Success
    }
    elseif ($Optional) {
        Write-Warn $Failure
    }
    else {
        Write-Host "[FAIL] $Failure" -ForegroundColor Red
        $script:failures++
    }
}

try {
    Write-Host "ChatG-PET Muse diagnostic" -ForegroundColor Cyan
    Write-Host "Windows: $([Environment]::OSVersion.VersionString)"
    $devices = @(Get-PnpDevicesSafe)
    $deviceText = @($devices | ForEach-Object { Get-DeviceText $_ })

    Report-Check (Test-MuseApplicationDevice -Devices $devices) `
        "Muse firmware USB device is connected (303A:2986)." `
        "Muse firmware USB device 303A:2986 is not connected."

    Report-Check (Test-MuseDisplayDevice -Devices $devices) `
        "Muse USB display driver is active." `
        "Muse USB display driver is missing or inactive."

    $microphonePresent = [bool](@($deviceText | Where-Object {
        $_ -match "Muse Radio" -and $_ -match "(Microphone|Input|Capture)"
    }).Count)
    Report-Check $microphonePresent `
        "Muse Radio microphone endpoint is present." `
        "Muse Radio microphone endpoint is missing."

    $speakerPresent = [bool](@($deviceText | Where-Object {
        $_ -match "Muse Radio" -and $_ -match "(Speakers|Speaker|Output|Render|Haut-parleurs)"
    }).Count)
    Report-Check $speakerPresent `
        "Muse Radio speaker endpoint is present." `
        "Muse Radio speaker endpoint is missing."

    $hidPresent = [bool](@($deviceText | Where-Object {
        $_ -match "VID_303A&PID_2986" -and $_ -match "(HID|Keyboard)"
    }).Count)
    Report-Check $hidPresent `
        "Muse Radio HID controls are present." `
        "Muse Radio HID controls were not identified." -Optional

    $venvPython = Join-Path $repoRoot "tools\codex_muse_bridge\.venv\Scripts\python.exe"
    Report-Check (Test-Path $venvPython) `
        "Windows bridge environment is installed." `
        "Windows bridge environment is missing. Run INSTALL_WINDOWS.cmd."

    $bridgeRunning = [bool](@(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -and $_.CommandLine -like "*codex_muse.py*" }).Count)
    Report-Check $bridgeRunning `
        "ChatG-PET bridge is running." `
        "ChatG-PET bridge is not running. Run START_CHATG_PET.cmd." -Optional

    $codexRunning = [bool](@(Get-Process -Name Codex -ErrorAction SilentlyContinue).Count)
    if (-not $codexRunning) {
        try {
            $codexRunning = [bool](@(Get-AppxPackage -Name "*Codex*" -ErrorAction SilentlyContinue).Count)
        }
        catch { $codexRunning = $false }
    }
    Report-Check $codexRunning `
        "Codex Desktop is installed or running." `
        "Codex Desktop was not detected." -Optional

    if ($failures -eq 0) {
        Write-Host "`nDiagnostic passed." -ForegroundColor Green
        exit 0
    }
    Write-Host "`nDiagnostic found $failures required item(s) to fix." -ForegroundColor Red
    exit 1
}
catch {
    Write-Host "`n[FAIL] Diagnostic error: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
