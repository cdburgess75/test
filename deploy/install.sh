#!/usr/bin/env bash
# Install the G90 web portal on Raspberry Pi OS (Bookworm or newer).
# Run from the repo root:  sudo ./deploy/install.sh
set -euo pipefail

[ "$(id -u)" -eq 0 ] || { echo "run with sudo"; exit 1; }
REPO="$(cd "$(dirname "$0")/.." && pwd)"
DEST=/opt/g90-portal
SVC_USER=g90portal

apt-get update
apt-get install -y python3-aiohttp libhamlib-utils alsa-utils openssl

id "$SVC_USER" &>/dev/null || useradd --system --home "$DEST" --shell /usr/sbin/nologin "$SVC_USER"
usermod -aG dialout,audio "$SVC_USER"

mkdir -p "$DEST"
cp -r "$REPO/portal/." "$DEST/"

if [ ! -f /etc/default/g90-portal ]; then
  cp "$REPO/deploy/g90-portal.env" /etc/default/g90-portal
fi

# Self-signed cert so the browser allows microphone access (needed for TX).
if [ ! -f "$DEST/tls/cert.pem" ]; then
  mkdir -p "$DEST/tls"
  openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$(hostname).local" \
    -addext "subjectAltName=DNS:$(hostname).local,DNS:$(hostname)" \
    -keyout "$DEST/tls/key.pem" -out "$DEST/tls/cert.pem"
fi
chown -R "$SVC_USER:$SVC_USER" "$DEST"
chmod 600 "$DEST/tls/key.pem"

cp "$REPO/deploy/rigctld.service" "$REPO/deploy/g90-portal.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now rigctld.service g90-portal.service

echo
echo "Installed. Edit /etc/default/g90-portal (set PORTAL_PASSWORD!) then:"
echo "  sudo systemctl restart rigctld g90-portal"
echo "Open https://$(hostname).local:8073/"
