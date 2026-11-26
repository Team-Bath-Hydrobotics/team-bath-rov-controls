# team-bath-rov-controls
Controls Software for TBHy

If you wish to develop code that needs communication between your laptop and the Raspberry Pi, please follow the setup instructions [here](Rov/Laptop_Communication_Setup/README.md)

## Structure
This repo contains two seperate segments:
1 - Controls code for the ROV
2- Controls code for the Float

Within each folder there are subfolders for:
- Software: e.g clients, control loops etc
- Electronics: e.g. PcbLib files etc

Sub folders contain readme's on how to use the code within them.

## Running thrusters

Run the bridge (locally or on the jetson), runs without camera streaming
`python3 -m system_launcher --bridge`
or
`poetry run python -m system_launcher --bridge`
Run the camera streamer (locally or on the jetson)
`python3 -m system_launcher --camera`
or
`poetry run python -m system_launcher --camera`

Run the laptop server on a competition laptop
`poetry run python -m Communication.laptop_server`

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

