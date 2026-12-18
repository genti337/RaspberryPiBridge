# Sonos Bridge

Select **Sonos Bridge** in the iPhone or Mac AirPlay audio menu. Start with the sender volume low. Shairport Sync 3.3.8 receives classic AirPlay on Wi-Fi and writes 44.1 kHz stereo PCM to a private process pipe. The active service runs native.py. FFmpeg encodes 256 kbps MP3 and the Amp plays it as a local radio stream. The HTTP listener binds to the Pi’s LAN address on TCP 8765 only during playback and accepts requests from AMP_IP. The bridge logs peak levels every three seconds without recording music. Expect several seconds of delay. The bridge leaves the Amp volume alone. The older pyatv sender in bridge.py is experimental and produced silent playback on Sonos.

This prototype has no receiver password. Anyone who can reach the receiver can send audio and interrupt existing playback. Use only on a trusted LAN. Do not forward ports. Audio is buffered in memory. Stopping playback drains the audio buffer before releasing the Amp.

## Install

Tested on a Pi Zero 2 W running Raspberry Pi OS Bookworm armhf with Avahi, FFmpeg with libmp3lame, Python 3.11 and python3-venv. Use a normal account. The setup script extracts distro packages locally. Check for missing shared libraries if your installation differs.

Clone this repository into `~/apps/sonos-bridge`. Replace the example IP below with your speaker’s LAN IPv4 address before starting the service.

```sh
git clone https://github.com/genti337/RaspberryPiBridge.git ~/apps/sonos-bridge
cd ~/apps/sonos-bridge
./setup.sh
systemctl --user link "$PWD/sonos-bridge.service"
mkdir -p ~/.config/systemd/user/sonos-bridge.service.d
printf '[Service]\nEnvironment=AMP_IP=192.0.2.1\n' > ~/.config/systemd/user/sonos-bridge.service.d/local.conf
systemctl --user daemon-reload
systemctl --user start sonos-bridge
```

The default address 192.0.2.1 is a documentation placeholder. Keep the actual AMP_IP in the systemd override outside this repository. Reserve the Amp address. Set the advertised name and interface in receiver.conf. The receiver listens on TCP 5000 and uses dynamic UDP ports. The interface setting controls discovery. It is not a firewall.

## Operation

```sh
systemctl --user status sonos-bridge
systemctl --user restart sonos-bridge
systemctl --user stop sonos-bridge
```

For automatic boot without a login, enable the service and run `sudo loginctl enable-linger "$USER"` to start your user service manager at boot. Optional auto-start at user login is available with `systemctl --user enable sonos-bridge`. A user session must exist for this service to run unless lingering is configured. The service does not depend on the scoreboard. The legacy PCM and volume adapters depend on pyatv 0.18 internals. Retest after any upgrade. If the Amp becomes unavailable, end playback and reconnect after it returns.
