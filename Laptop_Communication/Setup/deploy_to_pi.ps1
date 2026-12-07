<#!
.SYNOPSIS
Deploys the ROV software and an offline Linux ARM Python environment to the Pi.

.DESCRIPTION
Runs natively on Windows using Windows OpenSSH, tar, curl, and uv. WSL is not
required; the final Linux installation steps run on the Pi over SSH.
#>
[CmdletBinding()]
param(
    [string]$PiTarget = "tbhy@10.0.0.2",
    [string]$PiRemoteDirectory = "rov-software",
    [string]$Esp32Sketch = "Thrusters/thruster_hydrorobotics_pid/thruster_hydrorobotics_pid.ino",
    [switch]$NoDelete
)

$ErrorActionPreference = "Stop"

function Require-Command {
    param([string]$Name, [string]$Help)
    # Take only the first match: if the same exe is on PATH twice, Get-Command
    # returns several results and .Source becomes an array, which the call
    # operator would run as "exe exe <args>".
    $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $command) { throw "'$Name' is required. $Help" }
    return [string]$command.Source
}

function Find-ArduinoCli {
    $command = Get-Command "arduino-cli.exe" -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($command) { return [string]$command.Source }
    foreach ($candidate in @(
        (Join-Path $env:ProgramFiles "Arduino CLI\arduino-cli.exe"),
        (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links\arduino-cli.exe")
    )) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { return $candidate }
    }
    return $null
}

function Ensure-ArduinoCli {
    $existing = Find-ArduinoCli
    if ($existing) { return $existing }

    $winget = Get-Command "winget.exe" -ErrorAction SilentlyContinue
    if (-not $winget) {
        throw "Arduino CLI is required to compile the ESP32 firmware. Install it from https://arduino.github.io/arduino-cli/latest/installation/ and run this script again."
    }

    Write-Host "Installing Arduino CLI on this computer..." -ForegroundColor Cyan
    & $winget.Source install --id ArduinoSA.CLI --exact --silent --accept-package-agreements --accept-source-agreements | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "winget could not install Arduino CLI (exit code $LASTEXITCODE)." }

    # winget updates PATH in the registry, not in this running process, so
    # reload it before looking again (as well as checking the install folders).
    $env:Path = @(
        [Environment]::GetEnvironmentVariable("Path", "Machine"),
        [Environment]::GetEnvironmentVariable("Path", "User")
    ) -join ";"
    $installed = Find-ArduinoCli
    if ($installed) { return $installed }

    throw "Arduino CLI was installed, but this PowerShell session cannot find arduino-cli.exe. Open a new PowerShell window and run the script again."
}

function Invoke-ArduinoCli {
    param([string[]]$Arguments)
    & $script:ArduinoCliCommand @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Arduino CLI failed with exit code $LASTEXITCODE." }
}

function Invoke-Uv {
    param([string[]]$Arguments)
    & $script:UvCommand @Arguments
    if ($LASTEXITCODE -ne 0) { throw "uv failed with exit code $LASTEXITCODE." }
}

function Invoke-Tar {
    param([string[]]$Arguments)
    & $script:TarCommand @Arguments
    if ($LASTEXITCODE -ne 0) { throw "tar failed with exit code $LASTEXITCODE." }
}

function Test-RemoteDirectory {
    param([string]$Directory)
    if ([string]::IsNullOrWhiteSpace($Directory) -or $Directory.StartsWith("/") -or
        $Directory -match '(^|/)\.\.(/|$)' -or $Directory -notmatch '^[A-Za-z0-9._/-]+$') {
        throw "PiRemoteDirectory must be a safe relative path below the Pi user's home directory."
    }
}

Test-RemoteDirectory $PiRemoteDirectory

$sshCommand = Require-Command "ssh.exe" "Install the Windows OpenSSH Client optional feature and try again."
$scpCommand = Require-Command "scp.exe" "Install the Windows OpenSSH Client optional feature and try again."
$script:TarCommand = Require-Command "tar.exe" "Install a tar implementation and try again."
$curlCommand = Require-Command "curl.exe" "Install curl and try again."
$script:UvCommand = Require-Command "uv.exe" "Install uv from https://docs.astral.sh/uv/getting-started/installation/ and try again."
$script:ArduinoCliCommand = Ensure-ArduinoCli

# The laptop has internet access and prepares the compiled images. The Pi only
# receives those images and uses esptool to flash them offline.
Write-Host "Ensuring the Arduino ESP32 core and ESP32Servo library are installed..." -ForegroundColor Cyan
Invoke-ArduinoCli @("core", "update-index")
Invoke-ArduinoCli @("core", "install", "arduino:esp32")
Invoke-ArduinoCli @("lib", "install", "ESP32Servo")

$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot "../..")).Path
$softwareDir = Join-Path $repoRoot "Rov\Software"
$communicationDir = Join-Path $softwareDir "Communicationv2"
foreach ($requiredFile in @(
    (Join-Path $softwareDir "pyproject.toml"), (Join-Path $softwareDir "uv.lock"),
    (Join-Path $communicationDir "pyproject.toml"), (Join-Path $communicationDir "uv.lock")
)) {
    if (-not (Test-Path -LiteralPath $requiredFile -PathType Leaf)) {
        throw "Required deployment file is missing: $requiredFile"
    }
}

Write-Host "Checking the Pi's architecture and Python version..." -ForegroundColor Cyan
$piArch = (& $sshCommand $PiTarget "uname -m" | Out-String).Trim()
if ($LASTEXITCODE -ne 0) { throw "Could not connect to $PiTarget over SSH." }
$pythonCommand = "python3 -c 'import sys; print(sys.version_info.major, sys.version_info.minor, sep=chr(46))'"
$piPython = (& $sshCommand $PiTarget $pythonCommand | Out-String).Trim()
if ($LASTEXITCODE -ne 0) { throw "Could not determine Python's version on $PiTarget." }

switch ($piArch) {
    "aarch64" { $uvTarget = "aarch64-unknown-linux-gnu" }
    "armv7l" { $uvTarget = "armv7-unknown-linux-gnueabihf" }
    default { throw "Unsupported Pi architecture '$piArch'. Supported architectures are aarch64 and armv7l." }
}
if ($piPython -notmatch '^3\.(\d+)$' -or [int]$Matches[1] -lt 9) {
    throw "The control software requires Python 3.9 or newer; the Pi has Python $piPython."
}

$uvVersionText = (& $script:UvCommand --version | Out-String).Trim()
if ($LASTEXITCODE -ne 0 -or $uvVersionText -notmatch '^uv\s+(\S+)') { throw "Could not determine the installed uv version." }
$uvVersion = $Matches[1]

$stageDir = Join-Path ([System.IO.Path]::GetTempPath()) ("rov-deploy-" + [guid]::NewGuid().ToString("N"))
$remoteScriptPath = Join-Path ([System.IO.Path]::GetTempPath()) ("rov-pi-install-" + [guid]::NewGuid().ToString("N") + ".sh")
$remoteStage = ".cache/rov-deploy-" + [guid]::NewGuid().ToString("N")
$deleteValue = if ($NoDelete) { "0" } else { "1" }

try {
    New-Item -ItemType Directory -Path $stageDir | Out-Null
    if (-not [System.IO.Path]::IsPathRooted($Esp32Sketch)) {
        $Esp32Sketch = Join-Path $softwareDir $Esp32Sketch
    }
    if (-not (Test-Path -LiteralPath $Esp32Sketch -PathType Leaf)) {
        throw "ESP32 sketch does not exist: $Esp32Sketch"
    }
    $esp32Sketch = (Resolve-Path -LiteralPath $Esp32Sketch).Path
    if ([System.IO.Path]::GetExtension($esp32Sketch) -ne ".ino") {
        throw "ESP32 sketch must be an .ino file: $esp32Sketch"
    }
    $esp32FirmwareDir = Join-Path $stageDir "esp32-firmware"
    $prepareFirmwareScript = Join-Path $PSScriptRoot "prepare_esp_firmware.py"
    Write-Host "Preparing offline ESP32 firmware bundle from $esp32Sketch..." -ForegroundColor Cyan
    Invoke-Uv @("run", "--no-project", "--managed-python", "--python", "3", "--script", $prepareFirmwareScript, "--sketch", $esp32Sketch, "--output", $esp32FirmwareDir, "--arduino-cli", $script:ArduinoCliCommand)

    $requirementsFile = Join-Path $stageDir "requirements.txt"
    $communicationRequirementsFile = Join-Path $stageDir "communicationv2-requirements.txt"
    Invoke-Uv @("export", "--directory", $softwareDir, "--locked", "--format", "requirements-txt", "--no-hashes", "--output-file", $requirementsFile)
    Invoke-Uv @("export", "--directory", $communicationDir, "--locked", "--format", "requirements-txt", "--no-hashes", "--no-emit-project", "--output-file", $communicationRequirementsFile)

    $uvArchive = Join-Path $stageDir "uv.tar.gz"
    $uvUrl = "https://github.com/astral-sh/uv/releases/download/$uvVersion/uv-$uvTarget.tar.gz"
    Write-Host "Downloading uv $uvVersion for Linux $piArch..." -ForegroundColor Cyan
    & $curlCommand "--fail" "--location" "--silent" "--show-error" $uvUrl "--output" $uvArchive
    if ($LASTEXITCODE -ne 0) { throw "Could not download the Linux ARM uv binary." }
    Invoke-Tar @("-xzf", $uvArchive, "-C", $stageDir)
    if (-not (Test-Path -LiteralPath (Join-Path (Join-Path $stageDir "uv-$uvTarget") "uv") -PathType Leaf)) {
        throw "The uv archive did not contain the expected Linux ARM binary."
    }

    $previousUvCache = $env:UV_CACHE_DIR
    try {
        $env:UV_CACHE_DIR = Join-Path $stageDir "uv-cache"
        Write-Host "Preparing Linux ARM wheels for Python $piPython..." -ForegroundColor Cyan
        Invoke-Uv @("pip", "install", "--target", (Join-Path $stageDir "site-packages"), "--python-platform", $uvTarget, "--python-version", $piPython, "--only-binary", ":all:", "--requirement", $requirementsFile)
        # communicationv2 depends on the pure-Python `common` package from
        # Git. Build that package on the connected laptop and copy its Python
        # files into the offline bundle; binary-only mode would reject it.
        Invoke-Uv @("pip", "install", "--target", (Join-Path $stageDir "site-packages"), "--python-platform", $uvTarget, "--python-version", $piPython, "--requirement", $communicationRequirementsFile)
    } finally {
        $env:UV_CACHE_DIR = $previousUvCache
    }
    Invoke-Uv @("build", "--directory", $communicationDir, "--wheel", "--out-dir", (Join-Path $stageDir "wheels"))

    $sourceArchive = Join-Path $stageDir "software.tar.gz"
    $bundleArchive = Join-Path $stageDir "bundle.tar.gz"
    Write-Host "Packaging project files and the offline Python bundle..." -ForegroundColor Cyan
    Invoke-Tar @("-czf", $sourceArchive, "-C", $softwareDir, "--exclude=.git", "--exclude=.idea", "--exclude=.venv", "--exclude=.deploy_bundle", "--exclude=__pycache__", "--exclude=*.pyc", "--exclude=.env", ".")
    Invoke-Tar @("-czf", $bundleArchive, "-C", $stageDir, "--exclude=uv-cache", "--exclude=uv.tar.gz", "--exclude=software.tar.gz", "--exclude=bundle.tar.gz", ".")

    & $sshCommand $PiTarget "mkdir -p -- ~/$remoteStage"
    if ($LASTEXITCODE -ne 0) { throw "Could not create a temporary deployment directory on $PiTarget." }
    Write-Host "Uploading project files and the offline Python bundle..." -ForegroundColor Cyan
    & $scpCommand $sourceArchive $bundleArchive "${PiTarget}:~/$remoteStage/"
    if ($LASTEXITCODE -ne 0) { throw "Could not upload the deployment archives to $PiTarget." }

    $remoteInstallScript = @'
set -euo pipefail
software="$HOME/$PI_REMOTE_DIR"
stage="$HOME/$REMOTE_STAGE"
bundle="$software/.deploy_bundle"

if [ "$DEPLOY_DELETE" = "1" ]; then
    rm -rf -- "$software"
fi
mkdir -p -- "$software"
tar -xzf "$stage/software.tar.gz" -C "$software"
rm -rf -- "$bundle"
mkdir -p -- "$bundle"
tar -xzf "$stage/bundle.tar.gz" -C "$bundle"
rm -rf -- "$stage"

install -d -m 755 "$HOME/.local/bin"
install -m 755 "$bundle/uv-aarch64-unknown-linux-gnu/uv" "$HOME/.local/bin/uv" 2>/dev/null || \
    install -m 755 "$bundle/uv-armv7-unknown-linux-gnueabihf/uv" "$HOME/.local/bin/uv"
rm -rf -- "$software/.venv"
"$HOME/.local/bin/uv" venv --python "$(command -v python3)" --no-python-downloads --system-site-packages "$software/.venv"
site_packages=$("$software/.venv/bin/python" -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')
cp -a "$bundle/site-packages/." "$site_packages/"
"$HOME/.local/bin/uv" pip install --python "$software/.venv/bin/python" --no-deps "$bundle/wheels"/*.whl
rm -rf "$software/.esp32-firmware"
mv "$bundle/esp32-firmware" "$software/.esp32-firmware"
ln -sfn "$software/.venv/bin/communicationv2" "$HOME/.local/bin/run-software"
alias_line="alias run-software=\"$software/.venv/bin/communicationv2\""
if ! grep -Fqx "$alias_line" "$HOME/.bashrc" 2>/dev/null; then
    printf '\n%s\n' "$alias_line" >> "$HOME/.bashrc"
fi
cat > "$HOME/.local/bin/flash-esp" <<EOF
#!/bin/sh
exec "$software/.venv/bin/flash-esp" --firmware-dir "$software/.esp32-firmware" "\$@"
EOF
chmod 755 "$HOME/.local/bin/flash-esp"
"$software/.venv/bin/python" -c 'import communicationv2, common, esptool, numpy, serial; print("Offline dependencies installed successfully")'
"$software/.venv/bin/python" -c 'import gi; print("PyGObject is available")' || {
    echo "PyGObject is unavailable. Run ./provision_pi_camera.sh from the laptop, then deploy again." >&2
    exit 1
}
# Keep this harmless final line: PowerShell appends a CRLF when it streams the
# script to ssh, and that carriage return must not be attached to `}` above.
'@
    # Bash treats a carriage return as part of an argument. Normalize the
    # generated remote script to Unix line endings before streaming it to SSH.
    $remoteInstallScript = $remoteInstallScript -replace "`r`n", "`n"
    [System.IO.File]::WriteAllText($remoteScriptPath, $remoteInstallScript, [System.Text.UTF8Encoding]::new($false))
    $remoteCommand = "PI_REMOTE_DIR='$PiRemoteDirectory' REMOTE_STAGE='$remoteStage' DEPLOY_DELETE='$deleteValue' bash -s"
    Write-Host "Installing the offline bundle on the Pi..." -ForegroundColor Cyan
    Get-Content -LiteralPath $remoteScriptPath -Raw | & $sshCommand $PiTarget $remoteCommand
    if ($LASTEXITCODE -ne 0) { throw "The Pi could not install the offline bundle." }

    Write-Host "`nDeployment complete." -ForegroundColor Green
    Write-Host "Pi uv: ~/.local/bin/uv"
    Write-Host "Control environment: ~/$PiRemoteDirectory/.venv"
    Write-Host "Communications broker: ~/$PiRemoteDirectory/.venv/bin/communicationv2"
    Write-Host "Shortcut: run-software"
    Write-Host "ESP32 flasher: flash-esp"
} finally {
    if (Test-Path -LiteralPath $stageDir) { Remove-Item -LiteralPath $stageDir -Recurse -Force }
    if (Test-Path -LiteralPath $remoteScriptPath) { Remove-Item -LiteralPath $remoteScriptPath -Force }
}
