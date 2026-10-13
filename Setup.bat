@echo off
rem One-off setup: Python packages, fpcalc (the Chromaprint fingerprint tool), slskd (the Soulseek
rem client the intake downloads with) and the Soulseek folders.
cd /d "%~dp0"
if not exist .venv python -m venv .venv
.venv\Scripts\python -m pip install -q -r requirements.txt
if not exist tools\fpcalc.exe (
    mkdir tools 2>nul
    curl -sL -o tools\fpcalc.zip https://github.com/acoustid/chromaprint/releases/download/v1.5.1/chromaprint-fpcalc-1.5.1-windows-x86_64.zip
    tar -xf tools\fpcalc.zip -C tools --strip-components=1
    del tools\fpcalc.zip
)
if not exist tools\slskd\slskd.exe (
    mkdir tools\slskd 2>nul
    curl -sL -o tools\slskd.zip https://github.com/slskd/slskd/releases/download/0.26.0/slskd-0.26.0-win-x64.zip
    tar -xf tools\slskd.zip -C tools\slskd
    del tools\slskd.zip
)
.venv\Scripts\python -m dj_intake.paths
.venv\Scripts\python -m dj_intake.rekordbox_settings
echo Setup done. Open DJ Intake, paste a playlist link and pick a Soulseek name and password.
