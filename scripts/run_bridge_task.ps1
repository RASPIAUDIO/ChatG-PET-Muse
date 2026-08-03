Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

$repoRoot = Split-Path $PSScriptRoot -Parent
$bridgeRoot = Join-Path $repoRoot "tools\codex_muse_bridge"
$bridgeScript = Join-Path $bridgeRoot "codex_muse.py"
$venvPython = Join-Path $bridgeRoot ".venv\Scripts\python.exe"
$stdoutLog = Join-Path $bridgeRoot "bridge.log"
$stderrLog = Join-Path $bridgeRoot "bridge-error.log"
$statusPath = Join-Path $bridgeRoot "bridge-status.json"

function Rotate-BridgeLog {
    param([Parameter(Mandatory = $true)][string]$Path)
    if (-not (Test-Path -LiteralPath $Path)) { return }
    $item = Get-Item -LiteralPath $Path
    if ($item.Length -eq 0) { return }
    $stamp = Get-Date -Format "yyyyMMdd-HHmmss"
    $archive = Join-Path $item.DirectoryName "$($item.BaseName)-$stamp$($item.Extension)"
    Move-Item -LiteralPath $Path -Destination $archive -Force
}

try {
    if (-not (Test-Path -LiteralPath $venvPython)) {
        throw "Bridge environment is missing: $venvPython"
    }
    if (-not (Test-Path -LiteralPath $bridgeScript)) {
        throw "Bridge program is missing: $bridgeScript"
    }

    Rotate-BridgeLog -Path $stdoutLog
    Rotate-BridgeLog -Path $stderrLog
    if (Test-Path -LiteralPath $statusPath) {
        Remove-Item -LiteralPath $statusPath -Force
    }

    $argumentLine = '-u "' + $bridgeScript + '" --display-mode native --status-file "' + $statusPath + '"'
    $process = Start-Process -FilePath $venvPython `
        -ArgumentList $argumentLine `
        -WorkingDirectory $bridgeRoot `
        -WindowStyle Hidden `
        -RedirectStandardOutput $stdoutLog `
        -RedirectStandardError $stderrLog `
        -Wait `
        -PassThru
    exit $process.ExitCode
}
catch {
    $message = "[$(Get-Date -Format o)] bridge task failed: $($_.Exception.Message)"
    Add-Content -LiteralPath $stderrLog -Value $message -Encoding UTF8
    exit 1
}
