#!/bin/bash
# One-off setup on macOS: Python packages, fpcalc (the Chromaprint fingerprint tool), slskd (the
# Soulseek client the intake downloads with) and the Soulseek folders. Double-click it in Finder.
cd "$(dirname "$0")" || exit 1
set -e
PYTHON=$(command -v python3.12 || command -v python3)
if [ ! -d .venv ]; then "$PYTHON" -m venv .venv; fi
.venv/bin/python -m pip install -q -r requirements.txt
if [ ! -f tools/fpcalc ]; then
    mkdir -p tools
    curl -sL https://github.com/acoustid/chromaprint/releases/download/v1.5.1/chromaprint-fpcalc-1.5.1-macos-universal.tar.gz \
        | tar -xz -C tools --strip-components=1
fi
if [ ! -f tools/slskd/slskd ]; then
    mkdir -p tools/slskd
    if [ "$(uname -m)" = "arm64" ]; then ARCH=arm64; else ARCH=x64; fi
    curl -sL -o tools/slskd.zip "https://github.com/slskd/slskd/releases/download/0.26.0/slskd-0.26.0-osx-$ARCH.zip"
    unzip -qo tools/slskd.zip -d tools/slskd
    rm tools/slskd.zip
fi
chmod +x tools/fpcalc tools/slskd/slskd DJ-Intake.command Setup.command
xattr -dr com.apple.quarantine . 2>/dev/null || true  # downloaded files are blocked until this is cleared
.venv/bin/python -m dj_intake.paths
.venv/bin/python -m dj_intake.rekordbox_settings
echo "Setup done. Open DJ-Intake.command, paste a playlist link and pick a Soulseek name and password."
