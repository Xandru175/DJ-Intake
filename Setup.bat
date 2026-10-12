@echo off
rem One-off setup: Python packages, fpcalc (the Chromaprint fingerprint tool), the Soulseek folders,
rem and Nicotine+ installed and pointed at them.
cd /d "%~dp0"
if not exist .venv python -m venv .venv
.venv\Scripts\python -m pip install -q -r requirements.txt
if not exist tools\fpcalc.exe (
    mkdir tools 2>nul
    curl -sL -o tools\fpcalc.zip https://github.com/acoustid/chromaprint/releases/download/v1.5.1/chromaprint-fpcalc-1.5.1-windows-x86_64.zip
    tar -xf tools\fpcalc.zip -C tools --strip-components=1
    del tools\fpcalc.zip
)
.venv\Scripts\python -m dj_intake.paths
if not exist "%ProgramFiles%\Nicotine+\Nicotine+.exe" winget install --exact --id Nicotine+.Nicotine+
.venv\Scripts\python -m dj_intake.nicotine
echo Setup done. Open Nicotine+ and sign in with a Soulseek username and password of your choice.
