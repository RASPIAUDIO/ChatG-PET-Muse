param(
    [switch]$Quiet
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$repoRoot = Split-Path $PSScriptRoot -Parent
$bridgeRoot = Join-Path $repoRoot "tools\codex_muse_bridge"
$bridgeScript = Join-Path $bridgeRoot "codex_muse.py"

try {
    $existing = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
        Where-Object {
            $_.Name -match "^pythonw?\.exe$" -and
            $_.CommandLine -and $_.CommandLine -like "*codex_muse.py*"
        })
    if ($existing.Count -gt 0) {
        if (-not $Quiet) { Write-Ok "ChatG-PET bridge is already running." }
        exit 0
    }

    $python = Find-PythonLauncher
    $venvPython = Initialize-BridgeEnvironment -RepoRoot $repoRoot -Python $python
    $stdoutLog = Join-Path $bridgeRoot "bridge.log"
    $stderrLog = Join-Path $bridgeRoot "bridge-error.log"
    $argumentLine = '"' + $bridgeScript + '"'
    $process = Start-Process -FilePath $venvPython `
        -ArgumentList $argumentLine `
        -WorkingDirectory $bridgeRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $stdoutLog `
        -RedirectStandardError $stderrLog `
        -PassThru
    if (-not $Quiet) {
        Write-Ok "ChatG-PET bridge started in the background (PID $($process.Id))."
        Write-Host "Logs: $stdoutLog"
    }
    exit 0
}
catch {
    Write-Host "[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
