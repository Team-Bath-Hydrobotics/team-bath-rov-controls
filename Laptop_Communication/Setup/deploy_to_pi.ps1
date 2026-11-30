<#!
.SYNOPSIS
Deploys the ROV repository and an offline Linux ARM Python environment to the Pi.

.DESCRIPTION
Runs deploy_to_pi.sh in WSL so Windows users get the same deployment behaviour
as macOS users. WSL needs rsync, curl, tar, and an internet connection; the Pi
does not need internet access.
#>
[CmdletBinding()]
param(
    [string]$PiTarget = "tbhy@10.0.0.2",
    [string]$PiRemoteDirectory = "rov-software",
    [switch]$NoDelete
)

$ErrorActionPreference = "Stop"

if (-not (Get-Command wsl.exe -ErrorAction SilentlyContinue)) {
    throw "WSL is required. Install it with: wsl --install"
}

$scriptPath = Join-Path $PSScriptRoot "deploy_to_pi.sh"
if (-not (Test-Path $scriptPath)) {
    throw "Could not find deploy_to_pi.sh next to this script."
}

$wslPathInput = $scriptPath -replace '\\', '/'
$wslScriptPath = wsl.exe wslpath -a -u $wslPathInput
if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($wslScriptPath)) {
    throw "Could not convert the deployment script path for WSL."
}
$wslScriptPath = $wslScriptPath.Trim()

# Git for Windows may have converted this Bash file to CRLF. WSL's Bash treats
# the carriage return as part of `pipefail`, so normalize it before execution.
& wsl.exe sed -i 's/\r$//' $wslScriptPath
if ($LASTEXITCODE -ne 0) {
    throw "Could not normalize the deployment script's line endings for WSL."
}

$deleteValue = if ($NoDelete) { "0" } else { "1" }
Write-Host "Preparing and deploying an offline bundle through WSL..." -ForegroundColor Cyan
& wsl.exe env "PI_TARGET=$PiTarget" "PI_REMOTE_DIR=$PiRemoteDirectory" "DEPLOY_DELETE=$deleteValue" bash $wslScriptPath

if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}
