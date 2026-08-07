param(
    [switch]$SkipDriver,
    [switch]$SkipFlash,
    [switch]$NoShortcut,
    [string]$Port = ""
)

Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"
. (Join-Path $PSScriptRoot "common.ps1")

$repoRoot = Split-Path $PSScriptRoot -Parent
$driverUrl = "https://dl.espressif.com/AE/esp-iot-solution/xfz1986_usb_graphic_250224_rc_sign.exe"
$driverCache = Join-Path $repoRoot ".cache\xfz1986_usb_graphic_250224_rc_sign.exe"

try {
    if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
        throw "This installer supports Windows 10 and Windows 11 only."
    }

    Write-Step "Checking Python"
    $python = Find-PythonLauncher
    if (-not $python) {
        $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
        if (-not $winget) {
            throw "Python is missing and winget is unavailable. Install Python 3 from python.org, then run this installer again."
        }
        Write-Host "Installing Python 3 for the current Windows user..."
        Invoke-NativeCommand -FilePath $winget.Source -Arguments @(
            "install", "--exact", "--id", "Python.Python.3.13", "--scope", "user",
            "--accept-package-agreements", "--accept-source-agreements"
        ) -FailureMessage "winget could not install Python 3."
        $python = Find-PythonLauncher
        if (-not $python) { throw "Python was installed but could not be started. Reopen this folder and run INSTALL_WINDOWS.cmd again." }
    }
    Write-Ok "Python is available."

    Write-Step "Installing the Windows bridge"
    $venvPython = Initialize-BridgeEnvironment -RepoRoot $repoRoot -Python $python
    Write-Ok "Bridge environment: $venvPython"

    $devices = @(Get-PnpDevicesSafe)
    $firmwarePresent = Test-MuseApplicationDevice -Devices $devices
    if (-not $firmwarePresent -and -not $SkipFlash) {
        Write-Step "Putting the Muse Radio in bootloader mode"
        Write-Host "1. Keep the Muse connected through its application USB port."
        Write-Host "2. Hold BOOT."
        Write-Host "3. Tap RESET, release RESET, then release BOOT."
        Write-Host "4. Wait for the Windows connection sound."
        [void](Read-Host "Press Enter when a COM port is visible")
        $flashScript = Join-Path $PSScriptRoot "flash_firmware.ps1"
        if ($Port) {
            & $flashScript -Port $Port
        }
        else {
            & $flashScript
        }
        if ($LASTEXITCODE -ne 0) { throw "Firmware installation failed." }

        Write-Host "Waiting for the Muse Radio to restart..."
        for ($attempt = 0; $attempt -lt 20; $attempt++) {
            Start-Sleep -Milliseconds 750
            $devices = @(Get-PnpDevicesSafe)
            if (Test-MuseApplicationDevice -Devices $devices) {
                $firmwarePresent = $true
                break
            }
        }
    }
    elseif ($firmwarePresent) {
        Write-Ok "ChatPET firmware is already connected."
    }
    else {
        Write-Warn "Firmware flashing was skipped."
    }

    if (-not $SkipDriver) {
        Write-Step "Checking the USB display driver"
        $devices = @(Get-PnpDevicesSafe)
        if (Test-MuseDisplayDevice -Devices $devices) {
            Write-Ok "Muse USB display driver is already active."
        }
        else {
            $driverDirectory = Split-Path $driverCache -Parent
            New-Item -ItemType Directory -Force -Path $driverDirectory | Out-Null
            if (-not (Test-Path $driverCache)) {
                Write-Host "Downloading the official Espressif signed display driver..."
                Invoke-WebRequest -UseBasicParsing -Uri $driverUrl -OutFile $driverCache
            }
            $signature = Get-AuthenticodeSignature $driverCache
            if ($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
                throw "The downloaded display driver does not have a valid Windows signature. It was not started."
            }
            if (-not $signature.SignerCertificate -or
                $signature.SignerCertificate.Subject -notmatch "(Espressif|Airspace Intelligent Technology)") {
                throw "The display driver signature is valid but its signer is not on the expected allowlist. It was not started."
            }
            Write-Ok "Driver signature: $($signature.SignerCertificate.Subject)"
            Write-Host "Windows will request administrator permission for the driver installer."
            Start-Process -FilePath $driverCache -Verb RunAs -Wait
        }
    }
    else {
        Write-Warn "Display driver installation was skipped."
    }

    Write-Step "Configuring Windows"
    $displaySwitch = Join-Path $env:SystemRoot "System32\DisplaySwitch.exe"
    if (Test-Path $displaySwitch) {
        Start-Process -FilePath $displaySwitch -ArgumentList "/extend" -Wait
        Write-Ok "Windows display mode set to Extend."
    }

    if (-not $NoShortcut) {
        $desktop = [Environment]::GetFolderPath("Desktop")
        $legacyShortcutPath = Join-Path $desktop "Start ChatG-PET Muse.lnk"
        $shell = New-Object -ComObject WScript.Shell
        if (Test-Path -LiteralPath $legacyShortcutPath) {
            $legacyShortcut = $shell.CreateShortcut($legacyShortcutPath)
            $expectedLegacyTarget = Join-Path $repoRoot "START_CHATG_PET.cmd"
            if ([string]::Equals(
                [string]$legacyShortcut.TargetPath,
                $expectedLegacyTarget,
                [StringComparison]::OrdinalIgnoreCase
            )) {
                Remove-Item -LiteralPath $legacyShortcutPath -Force
                Write-Ok "Legacy Desktop shortcut removed."
            }
            else {
                Write-Warn "A legacy shortcut from another checkout was left unchanged: $legacyShortcutPath"
            }
        }

        $shortcutPath = Join-Path $desktop "Start ChatPET.lnk"
        $shortcut = $shell.CreateShortcut($shortcutPath)
        $shortcut.TargetPath = Join-Path $repoRoot "START_CHATPET.cmd"
        $shortcut.WorkingDirectory = $repoRoot
        $shortcut.Description = "Start the ChatPET Windows bridge"
        $shortcut.Save()
        Write-Ok "Desktop shortcut created."
    }

    & (Join-Path $PSScriptRoot "start_bridge.ps1") -Quiet -Restart
    if ($LASTEXITCODE -ne 0) { throw "The bridge could not be started." }
    Write-Ok "ChatPET bridge autostart installed for the interactive Windows session."

    Write-Host "`nInstallation complete." -ForegroundColor Green
    Write-Host "In Windows Sound settings, select Muse Radio for both Output and Input."
    Write-Host "Keep Codex Desktop open. Hold the volume encoder to dictate; release it to submit."
    Write-Host "Run DIAGNOSTIC.cmd if the screen, microphone, or buttons do not work."
    exit 0
}
catch {
    Write-Host "`n[FAIL] $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
