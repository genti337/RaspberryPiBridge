#!/bin/sh
# Raspberry Pi OS Bookworm armhf. Run as the normal user.
set -eu
cd "$(dirname "$0")"
test "$(dpkg --print-architecture)" = armhf
mkdir -p runtime
(
  cd runtime
  apt-get download shairport-sync libconfig9 libmosquitto1
  for package in shairport-sync_*.deb libconfig9_*.deb libmosquitto1_*.deb; do
    dpkg-deb -x "$package" .
  done
)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m unittest
