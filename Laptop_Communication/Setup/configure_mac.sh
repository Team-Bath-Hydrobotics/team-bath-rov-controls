#!/usr/bin/env bash
set -e

PI_USER="tbhy"
PI_IP="10.0.0.2"
SUBNET_MASK="255.255.255.0"
DEFAULT_LOCAL_IP="10.0.0.1"

echo "=========================================="
echo "   Raspberry Pi Direct Connection Setup   "
echo "=========================================="
echo ""

# 1. Select the Ethernet / USB LAN adapter on macOS
echo "Available network services on your Mac:"
networksetup -listallnetworkservices | tail -n +2 | nl -w2 -s'. '
echo ""
read -p "Enter the exact name of your Ethernet/USB adapter: " ADAPTER_NAME

if ! networksetup -listallnetworkservices | grep -Fxq "$ADAPTER_NAME"; then
    echo "Error: Network service '$ADAPTER_NAME' not found. Please check the exact spelling."
    exit 1
fi

# 2. Configure Static IP on the Mac

echo "Note: the ROV is configured to communicate to 10.0.0.1. You most likely want the default."

read -p "Enter static IP for your Mac [default: $DEFAULT_LOCAL_IP]: " LOCAL_IP
LOCAL_IP=${LOCAL_IP:-$DEFAULT_LOCAL_IP}

echo ""
echo "Configuring '$ADAPTER_NAME' with static IP $LOCAL_IP (requires Mac admin password)..."
sudo networksetup -setmanual "$ADAPTER_NAME" "$LOCAL_IP" "$SUBNET_MASK" ""
echo "Static IP configured!"
echo ""

echo "macOS Network Sharing may also be required for the Ethernet link."
echo "If the Pi cannot reach this Mac, open System Settings > General > Sharing"
echo "and enable Internet Sharing: share your active connection (for example Wi-Fi)"
echo "with computers using '$ADAPTER_NAME'."
echo ""

# 3. Check for existing SSH key or generate a new one
mkdir -p ~/.ssh
chmod 700 ~/.ssh

if [ -f ~/.ssh/id_ed25519.pub ]; then
    KEY_PATH="$HOME/.ssh/id_ed25519.pub"
    echo "Found existing ed25519 SSH key: $KEY_PATH"
elif [ -f ~/.ssh/id_rsa.pub ]; then
    KEY_PATH="$HOME/.ssh/id_rsa.pub"
    echo "Found existing RSA SSH key: $KEY_PATH"
else
    echo "No SSH key found. Generating a new ed25519 key..."
    ssh-keygen -t ed25519 -f ~/.ssh/id_ed25519 -N ""
    KEY_PATH="$HOME/.ssh/id_ed25519.pub"
fi
echo ""

# 4. Copy SSH public key to the Raspberry Pi
echo "Copying SSH key to $PI_USER@$PI_IP..."
echo "Enter the Raspberry Pi password when prompted:"
ssh-copy-id -i "$KEY_PATH" "$PI_USER@$PI_IP"
echo ""

# 5. Add 'ssh rov' shortcut and keepalive settings to ~/.ssh/config
CONFIG_FILE="$HOME/.ssh/config"
touch "$CONFIG_FILE"
chmod 600 "$CONFIG_FILE"

if ! grep -q "Host rov" "$CONFIG_FILE"; then
    cat <<EOF >> "$CONFIG_FILE"

Host rov
    HostName $PI_IP
    User $PI_USER
    ServerAliveInterval 30
    ServerAliveCountMax 3
EOF
    echo "Added 'Host rov' shortcut to ~/.ssh/config"
else
    echo "'Host rov' already exists in ~/.ssh/config (skipping)"
fi

echo ""
echo "=========================================="
echo "Setup complete! You can now connect using:"
echo "  ssh rov"
echo "=========================================="
