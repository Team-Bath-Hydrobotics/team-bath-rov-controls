## Connecting to the Raspberry Pi

![ROV Raspberry Pi connection diagram](pi-connection-diagram-usb-ports.svg)

The cameras and ESP32 are optional and do not need to be connected for setup.

**For testing:** Power the Raspberry Pi directly from a plug socket using a USB-C power supply. Do not use the buck converter or ROV power supply.

Plug the Raspberry Pi directly into your laptop via Ethernet, then run the setup script for your OS. This will configure a static IP for your machine (`10.0.0.1`), copy your SSH key to the Pi (`10.0.0.2`), and set up an `ssh rov` shortcut.

### macOS
Open Terminal in this repository folder and run:
```bash
cd Laptop_Communication/Setup
chmod +x configure_mac.sh
./configure_mac.sh
```

### Windows
1. Right-click the **Start Menu** and select **PowerShell (Admin)**.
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

### Flashing the ESP32 thruster controller

The deployment scripts compile the default thruster sketch
(`Thrusters/thruster_hydrorobotics_pid/thruster_hydrorobotics_pid.ino`) on the
laptop and transfer the resulting flash images to the Pi. To compile another
sketch, supply its path relative to `Rov/Software` (or an absolute path):

```bash
ESP32_SKETCH=Thrusters/my_controller/my_controller.ino ./deploy_to_pi.sh
```

```powershell
.\deploy_to_pi.ps1 -Esp32Sketch Thrusters/my_controller/my_controller.ino
```

`flash-esp` on the Pi then uses its bundled `esptool` dependency to flash the
USB-connected ESP32; the Pi does not need internet access or Arduino CLI.

On its first run, the deployment script installs Arduino CLI on the laptop
(using the Arduino installer on macOS/WSL or `winget` on Windows), then installs
the `arduino:esp32` board core and `ESP32Servo` library. This step needs laptop
internet access; it does not require internet access on the Pi.

Stop `run-software` first so it releases the ESP32 serial port, then run:

```bash
flash-esp
```

The command asks for confirmation before writing flash. Use `flash-esp --dry-run`
to display the `esptool` command without flashing. The deployment build defaults
to `arduino:esp32:nano_nora`; override it with `ESP32_FQBN=<fqbn>` when running
the deployment script for a different board.

`flash-esp` uses the configured ESP32 serial link when it is present. If it is
not, it discovers links in `/dev/serial/by-id`: it uses a single connected
device automatically, or lists multiple devices and asks which one to flash.
Pass `--port /dev/serial/by-id/<device>` to select a device explicitly.
When the Nano ESP32 switches from its Arduino USB interface to its USB-JTAG
bootloader interface during flashing, `flash-esp` waits for that interface and
retries automatically once.

The communications broker uses the same automatic discovery for Arduino Nano
ESP32 devices. It resumes after an ESP32 USB re-enumeration when exactly one is
connected. If several are connected, set `serial.device` in
`Rov/Software/Communicationv2/src/communicationv2/communication.json` to the
intended `/dev/serial/by-id/...` link.

**Via Mac Terminal:**

```bash
./deploy_to_pi.sh
```

**On Windows PowerShell:**

```powershell
cd Laptop_Communication\Setup
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\deploy_to_pi.ps1
```

The Windows script runs natively and does not require WSL. It needs the
Windows OpenSSH Client, `curl.exe`, `tar.exe`, and `uv` on the laptop. Current
Windows installations include the first three; install `uv` if it is missing.
The script uses a uv-managed Python interpreter for firmware preparation and
installs Arduino CLI through `winget` when needed.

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
cd Laptop_Communication\Setup
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
.\provision_pi_camera.ps1
```

The script asks for confirmation before the Pi system packages are installed,
then adds the Pi user to the `dialout` and `video` groups. Log out and back in
on the Pi before using its new group permissions.
