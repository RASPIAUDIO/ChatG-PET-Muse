param(
    [switch]$Quiet,
    [switch]$Restart
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$repoRoot = Split-Path $PSScriptRoot -Parent
$bridgeRoot = Join-Path $repoRoot "tools\codex_muse_bridge"
$bridgeScript = Join-Path $bridgeRoot "codex_muse.py"
$taskRunner = Join-Path $PSScriptRoot "run_bridge_task.ps1"
$statusPath = Join-Path $bridgeRoot "bridge-status.json"
$taskName = "ChatPET Bridge"
$legacyTaskNames = @("ChatG-PET Muse Bridge")

function Remove-LegacyBridgeTasks {
    $migrated = $false
    foreach ($legacyTaskName in $legacyTaskNames) {
        $legacyTask = Get-ScheduledTask -TaskPath "\" -TaskName $legacyTaskName -ErrorAction SilentlyContinue
        if (-not $legacyTask) { continue }

        $runnerName = Split-Path $taskRunner -Leaf
        $legacyPrincipalId = [string]$legacyTask.Principal.UserId
        $isCurrentUser =
            [string]::Equals(
                $legacyPrincipalId,
                $userId,
                [StringComparison]::OrdinalIgnoreCase
            ) -or
            [string]::Equals(
                $legacyPrincipalId,
                $userSid,
                [StringComparison]::OrdinalIgnoreCase
            )
        $isInteractiveUserTask =
            [string]$legacyTask.Principal.LogonType -eq "Interactive" -and
            $isCurrentUser
        $isLegacyBridge = $isInteractiveUserTask -and [bool](@($legacyTask.Actions | Where-Object {
            $_.Execute -and
            [IO.Path]::GetFileName([string]$_.Execute) -ieq "powershell.exe" -and
            $_.Arguments -and
            ([string]$_.Arguments).IndexOf(
                $runnerName,
                [StringComparison]::OrdinalIgnoreCase
            ) -ge 0
        }).Count)
        if (-not $isLegacyBridge) {
            throw "A scheduled task named '$legacyTaskName' exists but does not run the ChatPET bridge. It was left unchanged."
        }

        Disable-ScheduledTask -TaskPath "\" -TaskName $legacyTaskName -ErrorAction Stop | Out-Null
        if ($legacyTask.State -eq "Running") {
            Stop-ScheduledTask -TaskPath "\" -TaskName $legacyTaskName -ErrorAction Stop
            for ($attempt = 0; $attempt -lt 20; $attempt++) {
                Start-Sleep -Milliseconds 100
                $legacyTask = Get-ScheduledTask -TaskPath "\" -TaskName $legacyTaskName -ErrorAction SilentlyContinue
                if (-not $legacyTask -or $legacyTask.State -ne "Running") { break }
            }
        }
        Unregister-ScheduledTask -TaskPath "\" -TaskName $legacyTaskName -Confirm:$false -ErrorAction Stop
        $migrated = $true
    }
    return $migrated
}

function Read-BridgeStatus {
    if (-not (Test-Path -LiteralPath $statusPath)) { return $null }
    try {
        return Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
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

function Test-BridgeProcessMatches {
    param($Status)
    $statusPid = [int](Get-BridgeProperty $Status "pid" 0)
    $statusSession = [int](Get-BridgeProperty $Status "session_id" -1)
    if ($statusPid -le 0 -or $statusSession -lt 0) { return $false }
    $process = Get-CimInstance Win32_Process `
        -Filter "ProcessId = $statusPid" `
        -ErrorAction SilentlyContinue
    return [bool](
        $process -and
        [int]$process.SessionId -eq $statusSession -and
        $process.CommandLine -and
        $process.CommandLine.IndexOf(
            $bridgeScript,
            [StringComparison]::OrdinalIgnoreCase
        ) -ge 0
    )
}

function Test-NativeStatusContract {
    param($Status)
    if (-not (Test-BridgeStatusFresh $Status)) { return $false }
    if ([int](Get-BridgeProperty $Status "schema_version" 0) -ne 2) { return $false }
    if ([string](Get-BridgeProperty $Status "display_mode" "") -ne "native") { return $false }
    $state = [string](Get-BridgeProperty $Status "state" "")
    if ($state -notin @("ready", "waiting")) { return $false }
    if ($state -eq "ready") {
        $overlay = Get-BridgeProperty $Status "native_overlay" $null
        if (
            -not [bool](Get-BridgeProperty $Status "output_ready" $false) -or
            -not [bool](Get-BridgeProperty $Status "window_mapped" $false) -or
            -not $overlay -or
            -not [bool](Get-BridgeProperty $overlay "visible" $false) -or
            -not [bool](Get-BridgeProperty $overlay "on_muse" $false)
        ) {
            return $false
        }
    }
    if ($state -eq "waiting") {
        $reason = [string](Get-BridgeProperty $Status "waiting_reason" "")
        if ($reason -notin @("muse_missing", "pet_hidden", "codex_not_running", "relocating")) {
            return $false
        }
        if ([bool](Get-BridgeProperty $Status "output_ready" $false)) { return $false }
    }
    return (Test-BridgeProcessMatches $Status)
}

function Stop-CheckoutBridgeProcesses {
    $candidates = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match "^pythonw?\.exe$" -and
            $_.CommandLine -and
            $_.CommandLine.IndexOf(
                $bridgeScript,
                [StringComparison]::OrdinalIgnoreCase
            ) -ge 0
        })
    foreach ($candidate in $candidates) {
        try {
            Stop-Process -Id ([int]$candidate.ProcessId) -Force -ErrorAction Stop
        }
        catch {
            if (Get-Process -Id ([int]$candidate.ProcessId) -ErrorAction SilentlyContinue) {
                throw "Could not stop stale bridge process $($candidate.ProcessId): $($_.Exception.Message)"
            }
        }
    }
}

try {
    $python = Find-PythonLauncher
    [void](Initialize-BridgeEnvironment -RepoRoot $repoRoot -Python $python)

    if (-not (Test-Path -LiteralPath $taskRunner)) {
        throw "Bridge task runner is missing: $taskRunner"
    }

    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    $userId = $identity.Name
    $userSid = $identity.User.Value
    $powershell = Join-Path $env:SystemRoot "System32\WindowsPowerShell\v1.0\powershell.exe"
    $taskArguments = '-NoLogo -NoProfile -NonInteractive -ExecutionPolicy Bypass ' +
        '-WindowStyle Hidden -File "' + $taskRunner + '"'
    $action = New-ScheduledTaskAction -Execute $powershell `
        -Argument $taskArguments `
        -WorkingDirectory $repoRoot
    $trigger = New-ScheduledTaskTrigger -AtLogOn -User $userId
    $principal = New-ScheduledTaskPrincipal -UserId $userId `
        -LogonType Interactive `
        -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit ([TimeSpan]::Zero) `
        -MultipleInstances IgnoreNew `
        -RestartCount 10 `
        -RestartInterval (New-TimeSpan -Minutes 1) `
        -StartWhenAvailable
    Register-ScheduledTask -TaskPath "\" -TaskName $taskName `
        -Action $action `
        -Trigger $trigger `
        -Principal $principal `
        -Settings $settings `
        -Description "Move the native Codex pet to the ChatPET display in the signed-in user's desktop session." `
        -Force | Out-Null
    $legacyTaskMigrated = Remove-LegacyBridgeTasks

    $status = Read-BridgeStatus
    $healthy = Test-NativeStatusContract $status
    if ($Restart -or $legacyTaskMigrated -or -not $healthy) {
        $task = Get-ScheduledTask -TaskPath "\" -TaskName $taskName -ErrorAction SilentlyContinue
        if ($task -and $task.State -eq "Running") {
            Stop-ScheduledTask -TaskPath "\" -TaskName $taskName
            for ($attempt = 0; $attempt -lt 20; $attempt++) {
                Start-Sleep -Milliseconds 100
                if ((Get-ScheduledTask -TaskPath "\" -TaskName $taskName).State -ne "Running") { break }
            }
        }
        Stop-CheckoutBridgeProcesses
        if (Test-Path -LiteralPath $statusPath) {
            Remove-Item -LiteralPath $statusPath -Force
        }
        Start-ScheduledTask -TaskPath "\" -TaskName $taskName
    }

    $deadline = [DateTime]::UtcNow.AddSeconds(20)
    $status = $null
    $stableWaitingReason = ""
    $stableWaitingCount = 0
    while ([DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 250
        $candidate = Read-BridgeStatus
        if (-not (Test-BridgeStatusFresh $candidate)) { continue }
        if ([int](Get-BridgeProperty $candidate "schema_version" 0) -ne 2) { continue }
        if ([string](Get-BridgeProperty $candidate "display_mode" "") -ne "native") { continue }
        $status = $candidate
        $state = [string](Get-BridgeProperty $status "state" "")
        if ($state -eq "ready" -and [bool](Get-BridgeProperty $status "output_ready" $false)) {
            break
        }
        if ($state -eq "error") {
            throw "Bridge reported an error: $(Get-BridgeProperty $status 'error' 'unknown error')"
        }
        if ($state -eq "waiting") {
            $reason = [string](Get-BridgeProperty $status "waiting_reason" "")
            if ($reason -eq $stableWaitingReason) {
                $stableWaitingCount++
            }
            else {
                $stableWaitingReason = $reason
                $stableWaitingCount = 1
            }
            # A hidden or unopened pet is a stable, healthy wait. Monitor
            # attachment and relocation keep the full timeout to absorb hotplug.
            if ($stableWaitingCount -ge 8 -and $reason -in @("pet_hidden", "codex_not_running")) {
                break
            }
        }
    }

    $statusState = [string](Get-BridgeProperty $status "state" "")
    if (
        $status -and
        (Test-BridgeStatusFresh $status) -and
        $statusState -eq "ready" -and
        [bool](Get-BridgeProperty $status "output_ready" $false)
    ) {
        if (-not $Quiet) {
            $monitor = Get-BridgeProperty $status "monitor" $null
            Write-Ok "The native Codex pet is attached to the Muse (PID $(Get-BridgeProperty $status 'pid' '?'))."
            Write-Host "Monitor: $(Get-BridgeProperty $monitor 'name' '?') $(Get-BridgeProperty $monitor 'width' '?')x$(Get-BridgeProperty $monitor 'height' '?')"
            Write-Host "Status: $statusPath"
        }
        exit 0
    }

    if ($status -and (Test-BridgeStatusFresh $status) -and $statusState -eq "waiting") {
        $reason = [string](Get-BridgeProperty $status "waiting_reason" "")
        switch ($reason) {
            "muse_missing" {
                $displayPresent = Test-MuseDisplayDevice -Devices @(Get-PnpDevicesSafe)
                if ($displayPresent) {
                    throw "The Muse USB display exists but Windows does not expose it as an extended 320x240 monitor. Open Display settings and select Extend these displays."
                }
                if (-not $Quiet) {
                    Write-Warn "Bridge autostart is installed and waiting for the Muse display."
                }
                exit 0
            }
            "pet_hidden" {
                if (-not $Quiet) {
                    Write-Warn "The Muse is ready, but the Codex pet is tucked away. Use /pet or Wake Pet in Codex; it will move to the Muse automatically."
                }
                exit 0
            }
            "codex_not_running" {
                if (-not $Quiet) {
                    Write-Warn "The Muse is ready, but no native Codex pet window exists. Start Codex, then use /pet or Wake Pet."
                }
                exit 0
            }
            "relocating" {
                $overlay = Get-BridgeProperty $status "native_overlay" $null
                if ([bool](Get-BridgeProperty $overlay "reflow_timeout" $false)) {
                    $diagnostic = [string](Get-BridgeProperty $overlay "diagnostic" "Codex did not adapt its native pet window to the Muse display.")
                    throw "$diagnostic Update Codex Desktop or verify that its native pet layout is enabled."
                }
                throw "The bridge found the Muse and Codex pet but could not finish relocating the native window within 20 seconds."
            }
            default {
                throw "The bridge reported an unsupported waiting reason: $reason"
            }
        }
    }

    $taskInfo = Get-ScheduledTaskInfo -TaskPath "\" -TaskName $taskName -ErrorAction SilentlyContinue
    $lastResult = if ($taskInfo) { $taskInfo.LastTaskResult } else { "unknown" }
    throw "The scheduled bridge did not publish a fresh status within 20 seconds (task result: $lastResult). See tools\codex_muse_bridge\bridge-error.log."
}
catch {
    Write-Host "[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
