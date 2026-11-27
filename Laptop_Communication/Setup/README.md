## Connecting to the Raspberry Pi

Plug the Raspberry Pi directly into your laptop via Ethernet, then run the setup script for your OS. This will configure a static IP for your machine (`10.0.0.1`), copy your SSH key to the Pi (`10.0.0.2`), and set up an `ssh pi` shortcut.

### macOS
Open Terminal in this repository folder and run:
```bash
chmod +x configure_mac.sh
./configure_mac.sh
```

### Windows
1. Right-click the **Start Menu** and select **Terminal (Admin)** or **PowerShell (Admin)**.
2. Navigate to this repository folder and run:
```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\configure_windows.ps1
```

### Connecting
Once setup finishes, connect without a password using:
```bash
ssh pi
```
*(Note: If multiple laptops are connected via a network switch at the same time, enter a unique IP like `10.0.0.3` when prompted instead of the default `10.0.0.1`.)*


### Uploading Control Code to Raspberry PI

These deployment scripts upload `Rov/Software`, the Pi-compatible `uv` binary,
and an offline Python environment. The Pi does not need internet access; the
computer running the script does. Surface and Float code are not deployed.

**Via Mac Terminal:**

```bash
./deploy_to_pi.sh
```

**On Windows PowerShell:**

```powershell
.\deploy_to_pi.ps1
```

The Windows script requires [Windows Subsystem for Linux (WSL)](https://learn.microsoft.com/windows/wsl/install). In WSL, install the required tools once:

```bash
sudo apt update
sudo apt install -y rsync curl tar openssh-client
```

Both scripts delete remote project files that are absent locally. Pass `-NoDelete` to `deploy_to_pi.ps1`, or set `DEPLOY_DELETE=0 ./deploy_to_pi.sh`, to keep such files on the Pi.

### Camera system dependencies

The deployment scripts bundle Python dependencies such as NumPy and pyserial.
The camera streamer additionally uses Raspberry Pi OS system libraries, which
cannot be cross-platform bundled with `uv`. Before running
`uv run python -m system_launcher --camera` on a Pi, install the required
packages on the Pi image:

```bash
sudo apt install -y python3-gi gir1.2-gstreamer-1.0 gir1.2-gst-rtsp-server-1.0 gstreamer1.0-tools gstreamer1.0-plugins-base gstreamer1.0-plugins-good gstreamer1.0-plugins-ugly gstreamer1.0-libcamera v4l-utils
```
