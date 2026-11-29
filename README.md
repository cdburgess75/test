# G90 Remote: web portal for a Xiegu G90 + Digirig + Raspberry Pi

This is a small web app that runs on a Raspberry Pi. It lets you control a Xiegu G90 from any browser on your network, and you can listen and talk through the radio from the same page.

```
 Browser (phone/PC) ──HTTPS/WebSocket──► Raspberry Pi ──USB──► Digirig ──cable──► Xiegu G90
                                          ├─ rigctld (Hamlib)  ◄── CAT serial (CP2102)
                                          └─ g90-portal (aiohttp) ◄── USB audio (CM108)
```

## What it does

- Shows frequency, mode, passband, S-meter and TX state, updated twice a second.
- Tuning: type a frequency in kHz, use the step buttons, scroll the mouse wheel over the frequency, or press the arrow keys.
- Band buttons from 160 m to 10 m, and mode buttons (USB/LSB/CW/AM/FM/PKT).
- Receive audio: the Digirig's sound card is streamed to the browser.
- Transmit audio: hold the button or the space bar to talk. Your browser mic goes to the Digirig and PTT is keyed over CAT.
- TX safety:
  - Only one user can transmit at a time.
  - It unkeys if the browser disconnects or the window loses focus.
  - A hard TX timeout applies (`TX_TIMEOUT`, 180 s by default).
  - `ALLOW_TX=0` makes the portal listen-only.
- Optional password (HTTP Basic auth) and HTTPS with a self-signed cert. Browsers only allow the microphone over HTTPS.

## Hardware

| Part | Notes |
|---|---|
| Raspberry Pi 3B+/4/5 (Zero 2 W works too) | Raspberry Pi OS Bookworm or newer |
| Digirig Mobile | Use Digirig's **Xiegu G90 cable** (from Digirig) for CAT and audio |
| Xiegu G90 | CAT baud rate must match `RIG_BAUD` (19200 by default) |

Follow Digirig's G90 wiring and radio-menu notes for your cable revision. Set the G90 audio levels so that TX audio produces no ALC.

## Install on the Pi

```bash
git clone <this repo> && cd <repo>
sudo ./deploy/install.sh
sudo nano /etc/default/g90-portal     # set RIG_DEVICE and PORTAL_PASSWORD
sudo systemctl restart rigctld g90-portal
```

Find the values to put in the config:

```bash
ls -l /dev/serial/by-id/      # Digirig CAT port -> RIG_DEVICE
arecord -l                    # Digirig sound card name -> AUDIO_DEVICE
rigctl -l | grep -i xiegu     # confirm the G90 model number -> RIG_MODEL
```

Quick CAT check before you use the portal: `rigctl -m 3088 -r /dev/ttyUSB0 -s 19200 f` should print the frequency.

Then open **https://<pi-hostname>.local:8073/**. Accept the self-signed certificate warning once.

## Run without installing (development)

```bash
pip install aiohttp
rigctld -m 3088 -r /dev/ttyUSB0 -s 19200 &
cd portal && python3 app.py        # http://localhost:8073
```

## Remote access from outside your home

Don't port-forward this to the internet. Use Tailscale or WireGuard to reach the Pi. Also keep your license's rules on remote control of a station in mind.

## Layout

```
portal/app.py        web server, WebSocket, TX lock + watchdog
portal/rig.py        async rigctld client
portal/audio.py      arecord/aplay bridge to the Digirig sound card
portal/static/       UI (no build step)
deploy/              install script, systemd units, config template
```
