# team-bath-rov-controls
Controls Software for TBHy

## ROV laptop-to-Pi workflow

The scripts in [Laptop_Communication/Setup](Laptop_Communication/Setup) prepare
a macOS or Windows laptop for a direct Ethernet connection to the Raspberry Pi.
They configure the laptop network connection, install the `ssh rov` shortcut,
and provide deployment scripts for the ROV software.

1. Follow the [laptop and Raspberry Pi setup instructions](Laptop_Communication/Setup/README.md).
2. Deploy `Rov/Software` to `/home/tbhy/rov-software` on the Pi using the
   deployment script for your operating system.
3. On the laptop, start the control server:

   ```bash
   cd Laptop_Communication
   python3 laptop_server.py
   ```

4. In another terminal, connect to the Pi and start its communications broker:

   ```bash
   ssh rov
   run-software
   ```

The Pi connects to the laptop server over Ethernet and passes received control
input to the ROV broker.

## Structure
This repo contains two seperate segments:
1 - Controls code for the ROV
2- Controls code for the Float

Within each folder there are subfolders for:
- Software: e.g clients, control loops etc
- Electronics: e.g. PcbLib files etc

Sub folders contain readme's on how to use the code within them.

## Camera test
ffplay -rtsp_transport udp \
-analyzeduration 0 \
-probesize 32 \
-fflags nobuffer \
-flags low_delay \
-framedrop \
-sync ext \
rtsp://138.38.246.166:8554/csi_0

get mac address
ipconfig getifaddr en0

## Enabling execution on boot on the pi
Create the service file
`sudo nano /etc/systemd/system/rov.service`
Fill with content of .ini
Enabled and start the file

sudo systemctl daemon-reexec
`sudo systemctl daemon-reload`
`sudo systemctl enable rov.service`
`sudo systemctl start rov.service`
Check it is running
`sudo systemctl status rov.service`
`journalctl -u rov.service -f` live logs


sudo systemctl start rov.service
sudo systemctl stop rov.service

