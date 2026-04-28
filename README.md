# team-bath-rov-controls
Controls Software for TBHy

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
Run the camera streamer (locally or on the jetson)
`python3 -m system_launcher --camera`

Run the laptop server on a competition laptop
`poetry run python -m Communication.laptop_server`