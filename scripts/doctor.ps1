Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$repoRoot = Split-Path $PSScriptRoot -Parent
$failures = 0
$bridgeRoot = Join-Path $repoRoot "tools\codex_muse_bridge"
$bridgeStatusPath = Join-Path $bridgeRoot "bridge-status.json"
$bridgeTaskName = "ChatG-PET Muse Bridge"

function Read-BridgeStatus {
    if (-not (Test-Path -LiteralPath $bridgeStatusPath)) { return $null }
    try {
        return Get-Content -LiteralPath $bridgeStatusPath -Raw | ConvertFrom-Json
    }
    catch {
        return $null
    }
}

function Get-BridgeProperty {
    param(
        $Object,
        [Parameter(Mandatory = $true)][string]$Name,
        $Default = $null
    )
    if ($null -eq $Object) { return $Default }
    $property = $Object.PSObject.Properties[$Name]
    if ($null -eq $property) { return $Default }
    return $property.Value
}

function Test-BridgeStatusFresh {
    param($Status)
    $updatedAt = Get-BridgeProperty $Status "updated_at" $null
    if (-not $updatedAt) { return $false }
    try {
        $updated = [DateTime]::Parse(
            [string]$updatedAt,
            [Globalization.CultureInfo]::InvariantCulture,
            [Globalization.DateTimeStyles]::AssumeUniversal
        ).ToUniversalTime()
        $ageSeconds = ([DateTime]::UtcNow - $updated).TotalSeconds
        return $ageSeconds -ge -2 -and $ageSeconds -lt 5
    }
    catch {
        return $false
    }
}

function Test-NativeOverlayContained {
    param($Status)
    $monitor = Get-BridgeProperty $Status "monitor" $null
    $overlay = Get-BridgeProperty $Status "native_overlay" $null
    $rect = Get-BridgeProperty $overlay "rect" $null
    if (-not $monitor -or -not $overlay -or -not $rect) { return $false }
    if ([int64](Get-BridgeProperty $overlay "hwnd" 0) -le 0) { return $false }
    if ([int](Get-BridgeProperty $overlay "pid" 0) -le 0) { return $false }
    if (-not [bool](Get-BridgeProperty $overlay "visible" $false)) { return $false }
    if ([bool](Get-BridgeProperty $overlay "iconic" $false)) { return $false }
    if (-not [bool](Get-BridgeProperty $overlay "on_muse" $false)) { return $false }

    $tolerance = 2
    $monitorLeft = [int](Get-BridgeProperty $monitor "left" 0)
    $monitorTop = [int](Get-BridgeProperty $monitor "top" 0)
    $monitorRight = $monitorLeft + [int](Get-BridgeProperty $monitor "width" 0)
    $monitorBottom = $monitorTop + [int](Get-BridgeProperty $monitor "height" 0)
    $rectLeft = [int](Get-BridgeProperty $rect "left" 0)
    $rectTop = [int](Get-BridgeProperty $rect "top" 0)
    $rectRight = [int](Get-BridgeProperty $rect "right" 0)
    $rectBottom = [int](Get-BridgeProperty $rect "bottom" 0)
    return (
        $rectRight -gt $rectLeft -and
        $rectBottom -gt $rectTop -and
        $rectLeft -ge $monitorLeft - $tolerance -and
        $rectTop -ge $monitorTop - $tolerance -and
        $rectRight -le $monitorRight + $tolerance -and
        $rectBottom -le $monitorBottom + $tolerance
    )
}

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

    $displayPresent = Test-MuseDisplayDevice -Devices $devices
    Report-Check $displayPresent `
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

    $venvPython = Join-Path $bridgeRoot ".venv\Scripts\python.exe"
    Report-Check (Test-Path $venvPython) `
        "Windows bridge environment is installed." `
        "Windows bridge environment is missing. Run INSTALL_WINDOWS.cmd."
    $mediaDependenciesReady = (Test-Path $venvPython) -and
        (Test-NativeCommand -FilePath $venvPython -Arguments @(
            "-c",
            "import winrt.windows.foundation; import winrt.windows.foundation.collections; import winrt.windows.media.control"
        ))
    Report-Check $mediaDependenciesReady `
        "Windows media pause/resume support is installed." `
        "Windows media support is missing. Run START_CHATG_PET.cmd once to install it."

    $bridgeTask = Get-ScheduledTask -TaskName $bridgeTaskName -ErrorAction SilentlyContinue
    $interactiveTask = $bridgeTask -and
        [string]$bridgeTask.Principal.LogonType -eq "Interactive"
    Report-Check $interactiveTask `
        "ChatG-PET bridge autostart uses the interactive logon session." `
        "ChatG-PET bridge autostart is missing or is not interactive. Run START_CHATG_PET.cmd."

    $bridgeStatus = Read-BridgeStatus
    $freshStatus = Test-BridgeStatusFresh $bridgeStatus
    $statusPid = [int](Get-BridgeProperty $bridgeStatus "pid" 0)
    Report-Check $freshStatus `
        "ChatG-PET bridge heartbeat is fresh." `
        "ChatG-PET bridge heartbeat is missing or stale. Run START_CHATG_PET.cmd."

    $nativeStatusContract = $freshStatus -and
        [int](Get-BridgeProperty $bridgeStatus "schema_version" 0) -eq 2 -and
        [string](Get-BridgeProperty $bridgeStatus "display_mode" "") -eq "native"
    Report-Check $nativeStatusContract `
        "ChatG-PET bridge publishes the native display status contract." `
        "ChatG-PET bridge is not running in native display mode. Run START_CHATG_PET.cmd."

    $bridgeProcess = $null
    if ($freshStatus -and $statusPid -gt 0) {
        $bridgeProcess = Get-CimInstance Win32_Process `
            -Filter "ProcessId = $statusPid" `
            -ErrorAction SilentlyContinue
    }
    $statusSessionId = [int](Get-BridgeProperty $bridgeStatus "session_id" -1)
    $sameInteractiveProcess = $bridgeProcess -and
        [int]$bridgeProcess.SessionId -eq $statusSessionId -and
        $bridgeProcess.CommandLine -and
        $bridgeProcess.CommandLine -like "*codex_muse.py*"
    Report-Check $sameInteractiveProcess `
        "ChatG-PET bridge process matches its interactive heartbeat (PID $statusPid)." `
        "ChatG-PET bridge heartbeat does not match a live bridge process. Run START_CHATG_PET.cmd."

    if ($displayPresent) {
        $displayMode = [string](Get-BridgeProperty $bridgeStatus "display_mode" "")
        $state = [string](Get-BridgeProperty $bridgeStatus "state" "")
        $waitingReason = [string](Get-BridgeProperty $bridgeStatus "waiting_reason" "")
        $monitor = Get-BridgeProperty $bridgeStatus "monitor" $null
        $museMonitor = $monitor -and
            [int](Get-BridgeProperty $monitor "width" 0) -eq 320 -and
            [int](Get-BridgeProperty $monitor "height" 0) -eq 240 -and
            -not [bool](Get-BridgeProperty $monitor "primary" $true)

        if ($displayMode -eq "native") {
            $nativeReady = $freshStatus -and
                $state -eq "ready" -and
                [bool](Get-BridgeProperty $bridgeStatus "output_ready" $false) -and
                [bool](Get-BridgeProperty $bridgeStatus "window_mapped" $false) -and
                [int](Get-BridgeProperty $bridgeStatus "frame_count" -1) -eq 0 -and
                $museMonitor -and
                (Test-NativeOverlayContained $bridgeStatus)

            if ($nativeReady) {
                Write-Ok "The visible native Codex pet is contained by the non-primary 320x240 Muse monitor."
            }
            elseif ($freshStatus -and $state -eq "waiting" -and $waitingReason -eq "pet_hidden") {
                Report-Check $false "" `
                    "The Muse is black because the Codex pet is tucked away. Use Wake Pet in Codex." -Optional
            }
            elseif ($freshStatus -and $state -eq "waiting" -and $waitingReason -eq "codex_not_running") {
                Report-Check $false "" `
                    "The Muse is black because Codex or its pet window is not running. Start Codex, then use Wake Pet." -Optional
            }
            elseif ($freshStatus -and $state -eq "waiting" -and $waitingReason -eq "muse_missing") {
                Report-Check $false "" `
                    "The Muse USB display is present but no extended 320x240 Muse monitor is available. Reconnect it or extend the desktop."
            }
            elseif (
                $freshStatus -and
                $state -eq "waiting" -and
                $waitingReason -eq "relocating" -and
                [bool](Get-BridgeProperty (Get-BridgeProperty $bridgeStatus "native_overlay" $null) "reflow_timeout" $false)
            ) {
                $overlay = Get-BridgeProperty $bridgeStatus "native_overlay" $null
                $diagnostic = [string](Get-BridgeProperty $overlay "diagnostic" "Codex did not adapt its native pet window to 320x240.")
                Report-Check $false "" `
                    "$diagnostic Update Codex Desktop or verify that its native pet layout is enabled."
            }
            else {
                Report-Check $false "" `
                    "The native Codex pet is still relocating or is not fully contained by the Muse monitor. Run START_CHATG_PET.cmd."
            }
        }
        else {
            $legacyRendering = $freshStatus -and
                $state -eq "ready" -and
                [bool](Get-BridgeProperty $bridgeStatus "window_mapped" $false) -and
                [int](Get-BridgeProperty $bridgeStatus "frame_count" 0) -gt 0 -and
                $museMonitor
            Report-Check $legacyRendering `
                "ChatG-PET rendered legacy frames on the non-primary 320x240 Muse monitor." `
                "The selected legacy display mode has not rendered a mapped frame on the Muse monitor."
        }
    }
    else {
        $waitingCleanly = $freshStatus -and
            [string](Get-BridgeProperty $bridgeStatus "state" "") -eq "waiting" -and
            [string](Get-BridgeProperty $bridgeStatus "waiting_reason" "") -eq "muse_missing"
        Report-Check $waitingCleanly `
            "ChatG-PET bridge is waiting for the disconnected Muse display." `
            "ChatG-PET bridge is not ready to attach when the Muse display reconnects." -Optional
    }

    $codexInstalled = $false
    try {
        $codexInstalled = [bool](@(Get-AppxPackage -Name "*Codex*" -ErrorAction SilentlyContinue).Count)
    }
    catch { $codexInstalled = $false }
    Report-Check $codexInstalled `
        "Codex Desktop is installed." `
        "Codex Desktop was not detected." -Optional

    $codexRunning = [bool](@(
        Get-Process -Name ChatGPT, Codex -ErrorAction SilentlyContinue
    ).Count)
    Report-Check $codexRunning `
        "Codex Desktop is running." `
        "Codex Desktop is not running; the bridge will wait with codex_not_running." -Optional

    $animationsEnabled = Get-BridgeProperty $bridgeStatus "animations_enabled" $null
    if ($null -ne $animationsEnabled) {
        Report-Check ([bool]$animationsEnabled) `
            "Windows client-area animations are enabled." `
            "Windows animations are disabled. Codex intentionally keeps the pet and Live Orb still when reduced motion is enabled." -Optional
    }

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
