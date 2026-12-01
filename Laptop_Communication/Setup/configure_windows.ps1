#Requires -RunAsAdministrator
$ErrorActionPreference = "Stop"

$PI_USER = "tbhy"
$PI_IP = "10.0.0.2"
$PREFIX_LENGTH = 24
$DEFAULT_LOCAL_IP = "10.0.0.1"
$CONTROL_PORT = 5005
$FIREWALL_RULE_NAME = "TBHy ROV control TCP $CONTROL_PORT"

Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "   Raspberry Pi Direct Connection Setup   " -ForegroundColor Cyan
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host ""

# 1. List network adapters and prompt user to select the Ethernet/USB adapter
Write-Host "Available network adapters on your PC:"
Get-NetAdapter | Select-Object Name, InterfaceDescription, Status | Format-Table -AutoSize

Write-Host ""
$ADAPTER_NAME = Read-Host "Enter the exact name of your Ethernet/USB adapter"

$adapter = Get-NetAdapter -Name $ADAPTER_NAME -ErrorAction SilentlyContinue
if (-not $adapter) {
    Write-Host "Error: Network adapter '$ADAPTER_NAME' not found. Please check the exact spelling." -ForegroundColor Red
    exit 1
}

# 2. Configure Static IP on the Windows adapter
Write-Host ""
Write-Host "Note: the ROV is configured to communicate to 10.0.0.1. You most likely want the default."
Write-Host ""
$LOCAL_IP = Read-Host "Enter static IP for your PC [default: $DEFAULT_LOCAL_IP]"
if ([string]::IsNullOrWhiteSpace($LOCAL_IP)) {
    $LOCAL_IP = $DEFAULT_LOCAL_IP
}

Write-Host ""
Write-Host "Configuring '$ADAPTER_NAME' with static IP $LOCAL_IP (requires Administrator privileges)..."

# Remove existing IPv4 addresses on this adapter to avoid conflicts, then set the static IP
Get-NetIPAddress -InterfaceAlias $ADAPTER_NAME -AddressFamily IPv4 -ErrorAction SilentlyContinue | Remove-NetIPAddress -Confirm:$false -ErrorAction SilentlyContinue
Set-NetIPInterface -InterfaceAlias $ADAPTER_NAME -Dhcp Disabled | Out-Null
New-NetIPAddress -InterfaceAlias $ADAPTER_NAME -IPAddress $LOCAL_IP -PrefixLength $PREFIX_LENGTH | Out-Null

Write-Host "Static IP configured!" -ForegroundColor Green
Write-Host ""

# 3. Allow the Pi to connect to the laptop control server over the direct link.
# Direct Ethernet connections are often classified as Public by Windows, whose
# default firewall policy blocks this incoming TCP connection.
$firewallRule = Get-NetFirewallRule -DisplayName $FIREWALL_RULE_NAME -ErrorAction SilentlyContinue
if ($firewallRule) {
    Set-NetFirewallRule -InputObject $firewallRule -Enabled True -Direction Inbound -Action Allow -Profile Any | Out-Null
    Write-Host "Existing control-server firewall rule enabled." -ForegroundColor Green
} else {
    New-NetFirewallRule `
        -DisplayName $FIREWALL_RULE_NAME `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort $CONTROL_PORT `
        -Profile Any | Out-Null
    Write-Host "Firewall rule added for incoming TCP port $CONTROL_PORT." -ForegroundColor Green
}
Write-Host ""

# 4. Check for existing SSH key or generate a new one
$SSH_DIR = "$env:USERPROFILE\.ssh"
if (-not (Test-Path $SSH_DIR)) {
    New-Item -ItemType Directory -Path $SSH_DIR -Force | Out-Null
}

$ED25519_PUB = "$SSH_DIR\id_ed25519.pub"
$RSA_PUB = "$SSH_DIR\id_rsa.pub"

if (Test-Path $ED25519_PUB) {
    $KEY_PATH = $ED25519_PUB
    Write-Host "Found existing ed25519 SSH key: $KEY_PATH"
} elseif (Test-Path $RSA_PUB) {
    $KEY_PATH = $RSA_PUB
    Write-Host "Found existing RSA SSH key: $KEY_PATH"
} else {
    Write-Host "No SSH key found. Generating a new ed25519 key..."
    ssh-keygen -t ed25519 -f "$SSH_DIR\id_ed25519" -N '""'
    $KEY_PATH = $ED25519_PUB
}
Write-Host ""

# 5. Copy the SSH public key only when key-based login has not already been set up.
# This avoids rerunning the remote key-copy command on every execution.
Write-Host "Checking SSH key access to $PI_USER@$PI_IP..."
ssh -o BatchMode=yes -o ConnectTimeout=10 "$PI_USER@$PI_IP" "true"

if ($LASTEXITCODE -eq 0) {
    Write-Host "Existing SSH key authentication works; skipping key copy." -ForegroundColor Green
} else {
    Write-Host "Copying SSH key to $PI_USER@$PI_IP..."
    Write-Host "Enter the Raspberry Pi password when prompted:" -ForegroundColor Yellow

    $PUB_KEY_CONTENT = (Get-Content $KEY_PATH -Raw).Trim()
    $REMOTE_CMD = "mkdir -p ~/.ssh && chmod 700 ~/.ssh && grep -qxF '$PUB_KEY_CONTENT' ~/.ssh/authorized_keys 2>/dev/null || echo '$PUB_KEY_CONTENT' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"

    ssh -o ConnectTimeout=10 "$PI_USER@$PI_IP" $REMOTE_CMD
    if ($LASTEXITCODE -ne 0) {
        throw "Unable to install the SSH key on $PI_USER@$PI_IP. Verify the connection and password, then try again."
    }
}
Write-Host ""

# 6. Add or update the ROV SSH shortcut in ~/.ssh/config.
$sshConfig = Join-Path $env:USERPROFILE ".ssh\config"
$rovConfig = @"

Host rov
    HostName 10.0.0.2
    User tbhy
    IdentityFile ~/.ssh/id_ed25519
    IdentitiesOnly yes
"@

$configText = if (Test-Path $sshConfig) {
    [string](Get-Content -Raw $sshConfig)
} else {
    ""
}

# A Host entry extends to the next Host line (or the end of the file). Check the
# first matching entry because SSH uses the first value it finds for each option.
$rovEntries = [regex]::Matches($configText, '(?ms)^Host\s+rov\s*$.*?(?=^Host\s+|\z)')
$hasCorrectRov = $rovEntries.Count -gt 0 -and $rovEntries[0].Value -match '(?m)^\s*HostName\s+10\.0\.0\.2\s*$'

if (-not $hasCorrectRov) {
    # Remove existing rov entries so an earlier, incorrect HostName cannot take precedence.
    $updatedConfig = [regex]::Replace($configText, '(?ms)^Host\s+rov\s*$.*?(?=^Host\s+|\z)', '')
    Set-Content -LiteralPath $sshConfig -Value ($updatedConfig.TrimEnd() + $rovConfig)
    Write-Host "Added SSH alias: ssh rov" -ForegroundColor Green
} else {
    Write-Host "SSH alias 'rov' already points to 10.0.0.2."
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Setup complete! You can now connect using:" -ForegroundColor Cyan
Write-Host "  ssh rov" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Cyan
