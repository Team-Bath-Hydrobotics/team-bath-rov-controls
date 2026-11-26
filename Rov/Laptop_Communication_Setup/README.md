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

From the repository root, run the command for your operating system to upload its contents to the Raspberry Pi:

**Via Mac Terminal:**

```bash
rsync -avz ./ tbhy@10.0.0.2:~/dev/team-bath-rov-controls/ --delete
```

**On Windows PowerShell:**

```powershell
$repo = (wsl.exe wslpath -a $PWD.Path).Trim()
wsl.exe rsync -avz --delete "$repo/" tbhy@10.0.0.2:~/dev/team-bath-rov-controls/
```

This requires [Windows Subsystem for Linux (WSL)](https://learn.microsoft.com/windows/wsl/install) with `rsync` installed (for example, `sudo apt install rsync`). The command automatically converts the current PowerShell directory to its WSL path and removes files on the Pi that have been deleted locally.
