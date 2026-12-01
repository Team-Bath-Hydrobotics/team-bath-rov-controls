## Connecting to the Raspberry Pi

Plug the Raspberry Pi directly into your laptop via Ethernet, then run the setup script for your OS. This will configure a static IP for your machine (`10.0.0.1`), copy your SSH key to the Pi (`10.0.0.2`), and set up an `ssh rov` shortcut.

### macOS
Open Terminal in this repository folder and run:
```bash
cd Laptop_Communication/Setup
chmod +x configure_mac.sh
./configure_mac.sh
```

### Windows
1. Right-click the **Start Menu** and select **Terminal (Admin)** or **PowerShell (Admin)**.
2. Navigate to the setup directory and run:
```powershell
cd Laptop_Communication\Setup
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\configure_windows.ps1
```

### Connecting
Once setup finishes, connect without a password using:
```bash
ssh rov
```
*(Note: If multiple laptops are connected via a network switch at the same time, enter a unique IP like `10.0.0.3` when prompted instead of the default `10.0.0.1`.)*


### Uploading Control Code to Raspberry PI

These deployment scripts upload `Rov/Software`, the Pi-compatible `uv` binary,
and an offline Python environment. The Pi does not need internet access; the
computer running the script does. Surface and Float code are not deployed.
By default, the code is installed at `/home/tbhy/rov-software` on the Pi.
Run the communications broker without internet access with:

```bash
~/rov-software/.venv/bin/communicationv2
```

After deployment, the same command is available as `run-software`.

### Starting the ROV software

Start the laptop control server first:

```bash
cd Laptop_Communication
python3 laptop_server.py
```

Then, in another terminal, connect to the Pi and start the communications broker:

```bash
ssh rov
run-software
```

**Via Mac Terminal:**

```bash
./deploy_to_pi.sh
```

**On Windows PowerShell:**

```powershell
.\deploy_to_pi.ps1
```

The Windows script runs natively and does not require WSL. It needs the
Windows OpenSSH Client, `curl.exe`, `tar.exe`, and `uv` on the laptop. Current
Windows installations include the first three; install `uv` if it is missing.

Both scripts delete remote project files that are absent locally. Pass `-NoDelete` to `deploy_to_pi.ps1`, or set `DEPLOY_DELETE=0 ./deploy_to_pi.sh`, to keep such files on the Pi.

### Camera system dependencies

The deployment scripts bundle Python dependencies such as NumPy and pyserial.
The camera streamer additionally uses Raspberry Pi OS system libraries. Run the
following one-time provisioning script from a computer with Docker and internet
access; it downloads matching packages on the computer and installs them on the
Pi without the Pi requiring internet access:

```bash
./provision_pi_camera.sh
```

On Windows PowerShell, with Docker Desktop's WSL integration enabled:

```powershell
.\provision_pi_camera.ps1
```

The script asks for confirmation before the Pi system packages are installed,
then adds the Pi user to the `dialout` and `video` groups. Log out and back in
on the Pi before using its new group permissions.
