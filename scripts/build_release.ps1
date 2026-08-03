Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$repoRoot = Split-Path $PSScriptRoot -Parent
$buildVenv = Join-Path $repoRoot ".venv-build"
$buildPython = Join-Path $buildVenv "Scripts\python.exe"
$environment = "chatg_pet_muse"

try {
    Write-Step "Preparing PlatformIO"
    $pioPath = $null
    $pioCandidates = @()
    $pioCommand = Get-Command pio.exe -ErrorAction SilentlyContinue
    if ($pioCommand) { $pioCandidates += $pioCommand.Source }
    $platformioCommand = Get-Command platformio.exe -ErrorAction SilentlyContinue
    if ($platformioCommand) { $pioCandidates += $platformioCommand.Source }
    $userProfile = [Environment]::GetFolderPath("UserProfile")
    $officialPio = Join-Path $userProfile ".platformio\penv\Scripts\platformio.exe"
    if (Test-Path -LiteralPath $officialPio) { $pioCandidates += $officialPio }

    foreach ($candidate in ($pioCandidates | Select-Object -Unique)) {
        try {
            $version = (& $candidate --version 2>$null | Out-String).Trim()
            if ($LASTEXITCODE -eq 0 -and $version -match "\b6\.1\.19\b") {
                $pioPath = $candidate
                break
            }
        }
        catch {
            continue
        }
    }

    if (-not $pioPath) {
        if (-not (Test-Path $buildPython)) {
            $python = Find-PythonLauncher
            if (-not $python) { throw "Python 3.9 or newer is required to install PlatformIO." }
            Invoke-PythonCommand -Python $python -Arguments @("-m", "venv", $buildVenv)
        }
        if (-not (Test-NativeCommand -FilePath $buildPython -Arguments @(
            "-c", "import importlib.metadata as m; raise SystemExit(m.version('platformio') != '6.1.19')"
        ))) {
            Invoke-NativeCommand -FilePath $buildPython -Arguments @(
                "-m", "pip", "install", "--disable-pip-version-check", "platformio==6.1.19"
            ) -FailureMessage "PlatformIO could not be installed."
        }
    }

    Write-Step "Building $environment"
    Push-Location $repoRoot
    try {
        if ($pioPath) {
            Invoke-NativeCommand -FilePath $pioPath -Arguments @("run", "-e", $environment) `
                -FailureMessage "PlatformIO build failed."
        }
        else {
            Invoke-NativeCommand -FilePath $buildPython -Arguments @(
                "-m", "platformio", "run", "-e", $environment
            ) -FailureMessage "PlatformIO build failed."
        }
    }
    finally {
        Pop-Location
    }

    $builtFirmware = Join-Path $repoRoot ".pio\build\$environment\firmware.factory.bin"
    if (-not (Test-Path $builtFirmware)) {
        throw "PlatformIO did not generate firmware.factory.bin."
    }
    $releaseDirectory = Join-Path $repoRoot "firmware"
    $releaseFirmware = Join-Path $releaseDirectory "chatg-pet-muse.factory.bin"
    $checksumFile = Join-Path $releaseDirectory "chatg-pet-muse.factory.sha256"
    New-Item -ItemType Directory -Force -Path $releaseDirectory | Out-Null
    Copy-Item -Force $builtFirmware $releaseFirmware
    $hash = (Get-FileHash -Algorithm SHA256 $releaseFirmware).Hash.ToUpperInvariant()
    Set-Content -Encoding ASCII -Path $checksumFile -Value "$hash  chatg-pet-muse.factory.bin"

    Write-Ok "Factory firmware: $releaseFirmware"
    Write-Ok "SHA-256: $hash"
    exit 0
}
catch {
    Write-Host "`n[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
