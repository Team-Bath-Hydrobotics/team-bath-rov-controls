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

# 5. Copy SSH public key to the Raspberry Pi (Windows equivalent of ssh-copy-id)
Write-Host "Copying SSH key to $PI_USER@$PI_IP..."
Write-Host "Enter the Raspberry Pi password when prompted:" -ForegroundColor Yellow

$PUB_KEY_CONTENT = (Get-Content $KEY_PATH -Raw).Trim()
$REMOTE_CMD = "mkdir -p ~/.ssh && chmod 700 ~/.ssh && grep -qxF '$PUB_KEY_CONTENT' ~/.ssh/authorized_keys 2>/dev/null || echo '$PUB_KEY_CONTENT' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"

ssh "$PI_USER@$PI_IP" $REMOTE_CMD
Write-Host ""

# 6. Add 'ssh pi' shortcut and keepalive settings to ~/.ssh/config
$CONFIG_FILE = "$SSH_DIR\config"
if (-not (Test-Path $CONFIG_FILE)) {
    New-Item -ItemType File -Path $CONFIG_FILE -Force | Out-Null
}

$configContent = Get-Content $CONFIG_FILE -Raw -ErrorAction SilentlyContinue
if ($configContent -notmatch "(?m)^Host\s+pi\s*$") {
    $hostEntry = @"

Host pi
    HostName $PI_IP
    User $PI_USER
    ServerAliveInterval 30
    ServerAliveCountMax 3
"@
    Add-Content -Path $CONFIG_FILE -Value $hostEntry
    Write-Host "Added 'Host pi' shortcut to ~/.ssh/config" -ForegroundColor Green
} else {
    Write-Host "'Host pi' already exists in ~/.ssh/config (skipping)"
}

Write-Host ""
Write-Host "==========================================" -ForegroundColor Cyan
Write-Host "Setup complete! You can now connect using:" -ForegroundColor Cyan
Write-Host "  ssh pi" -ForegroundColor Green
Write-Host "==========================================" -ForegroundColor Cyan
