Set-StrictMode -Version 2.0
$ErrorActionPreference = "Stop"

function Write-Step {
    param([string]$Message)
    Write-Host "`n== $Message ==" -ForegroundColor Cyan
}

function Write-Ok {
    param([string]$Message)
    Write-Host "[OK]   $Message" -ForegroundColor Green
}

function Write-Warn {
    param([string]$Message)
    Write-Host "[WARN] $Message" -ForegroundColor Yellow
}

function Test-NativeCommand {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @()
    )
    $previousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $FilePath $Arguments 2>$null | Out-Null
        $exitCode = $LASTEXITCODE
    }
    catch {
        $exitCode = 1
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    return ($exitCode -eq 0)
}

function Invoke-NativeCommand {
    param(
        [Parameter(Mandatory = $true)][string]$FilePath,
        [string[]]$Arguments = @(),
        [string]$FailureMessage = "Native command failed."
    )
    $previousPreference = $ErrorActionPreference
    try {
        $ErrorActionPreference = "Continue"
        & $FilePath $Arguments 2>&1 | ForEach-Object { Write-Host $_ }
        $exitCode = $LASTEXITCODE
    }
    catch {
        throw "$FailureMessage $($_.Exception.Message)"
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    if ($exitCode -ne 0) {
        throw "$FailureMessage Exit code: $exitCode."
    }
}

function Find-PythonLauncher {
    $launcher = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($launcher) {
        if (Test-NativeCommand -FilePath $launcher.Source -Arguments @(
            "-3", "-c", "import sys; assert sys.version_info >= (3, 9)"
        )) {
            return [pscustomobject]@{
                Executable = $launcher.Source
                PrefixArguments = [string[]]@("-3")
            }
        }
    }

    $python = Get-Command python.exe -ErrorAction SilentlyContinue
    if ($python) {
        if (Test-NativeCommand -FilePath $python.Source -Arguments @(
            "-c", "import sys; assert sys.version_info >= (3, 9)"
        )) {
            return [pscustomobject]@{
                Executable = $python.Source
                PrefixArguments = [string[]]@()
            }
        }
    }

    $searchRoots = @(
        (Join-Path $env:LOCALAPPDATA "Programs\Python"),
        $env:ProgramFiles
    )
    foreach ($searchRoot in $searchRoots) {
        if (-not (Test-Path $searchRoot)) { continue }
        $candidate = Get-ChildItem -Path $searchRoot -Filter python.exe -Recurse -ErrorAction SilentlyContinue |
            Sort-Object LastWriteTime -Descending |
            Select-Object -First 1
        if ($candidate) {
            if (Test-NativeCommand -FilePath $candidate.FullName -Arguments @(
                "-c", "import sys; assert sys.version_info >= (3, 9)"
            )) {
                return [pscustomobject]@{
                    Executable = $candidate.FullName
                    PrefixArguments = [string[]]@()
                }
            }
        }
    }
    return $null
}

function Invoke-PythonCommand {
    param(
        [Parameter(Mandatory = $true)]$Python,
        [Parameter(Mandatory = $true)][string[]]$Arguments
    )
    $allArguments = @($Python.PrefixArguments) + $Arguments
    Invoke-NativeCommand -FilePath $Python.Executable -Arguments $allArguments `
        -FailureMessage "Python command failed."
}

function Initialize-BridgeEnvironment {
    param(
        [Parameter(Mandatory = $true)][string]$RepoRoot,
        $Python = $null
    )
    $bridgeRoot = Join-Path $RepoRoot "tools\codex_muse_bridge"
    $venvRoot = Join-Path $bridgeRoot ".venv"
    $venvPython = Join-Path $venvRoot "Scripts\python.exe"

    if (-not (Test-Path $venvPython)) {
        if (-not $Python) { $Python = Find-PythonLauncher }
        if (-not $Python) {
            throw "Python 3.9 or newer was not found. Run INSTALL_WINDOWS.cmd first."
        }
        Write-Host "Creating the local bridge environment..."
        Invoke-PythonCommand -Python $Python -Arguments @("-m", "venv", $venvRoot)
    }

    $dependencyProbe = "import PIL; import winrt.windows.foundation; import winrt.windows.foundation.collections; import winrt.windows.media.control"
    if (-not (Test-NativeCommand -FilePath $venvPython -Arguments @("-c", $dependencyProbe))) {
        Write-Host "Installing the bridge dependencies..."
        Invoke-NativeCommand -FilePath $venvPython -Arguments @(
            "-m", "pip", "install", "--disable-pip-version-check", "-r",
            (Join-Path $bridgeRoot "requirements.txt")
        ) -FailureMessage "The bridge dependencies could not be installed."
    }
    return $venvPython
}

function Get-PnpDevicesSafe {
    try {
        return @(Get-PnpDevice -PresentOnly -ErrorAction Stop)
    }
    catch {
        return @(Get-CimInstance Win32_PnPEntity -ErrorAction Stop |
            Where-Object { $_.Status -eq "OK" })
    }
}

function Get-DeviceText {
    param([Parameter(Mandatory = $true)]$Device)
    $values = foreach ($propertyName in @(
        "InstanceId", "PNPDeviceID", "FriendlyName", "Name", "Class", "PNPClass", "Status"
    )) {
        $property = $Device.PSObject.Properties[$propertyName]
        if ($property -and $property.Value) { [string]$property.Value }
    }
    return ($values -join " ")
}

function Test-MuseApplicationDevice {
    param([object[]]$Devices = $(Get-PnpDevicesSafe))
    return [bool](@($Devices | Where-Object {
        (Get-DeviceText $_) -match "VID_303A&PID_2986"
    }).Count)
}

function Test-MuseDisplayDevice {
    param([object[]]$Devices = $(Get-PnpDevicesSafe))
    return [bool](@($Devices | Where-Object {
        $text = Get-DeviceText $_
        $text -match "(Display|Monitor)" -and
            $text -match "(xfz1986|USB Graphic|USB Display|Muse Radio|VID_303A&PID_2986)"
    }).Count)
}
