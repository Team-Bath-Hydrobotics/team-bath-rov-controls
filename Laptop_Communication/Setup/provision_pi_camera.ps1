<#
.SYNOPSIS
Provisions offline Raspberry Pi camera dependencies through Docker in WSL.
#>
[CmdletBinding()]
param(
    [string]$PiTarget = "tbhy@10.0.0.2",
    [string]$PiCacheDirectory = ".cache/rov-camera-debs"
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "WSL is required. Install it with: wsl --install"
}

$scriptPath = Join-Path $PSScriptRoot "provision_pi_camera.sh"
if (-not (Test-Path $scriptPath)) {
    throw "Could not find provision_pi_camera.sh next to this script."
}

$wslPathInput = $scriptPath -replace '\\', '/'
$wslScriptPath = wsl.exe wslpath -a -u $wslPathInput
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($wslScriptPath)) {
    throw "Could not convert the provisioning script path for WSL."
}
$wslScriptPath = $wslScriptPath.Trim()

Write-Host "Preparing the Pi camera package bundle through Docker..." -ForegroundColor Cyan
& wsl.exe env "PI_TARGET=$PiTarget" "PI_CACHE_DIR=$PiCacheDirectory" bash $wslScriptPath

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
