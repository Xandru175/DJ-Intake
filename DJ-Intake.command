#!/bin/bash
# Opens DJ Intake on macOS. Double-click it in Finder.
cd "$(dirname "$0")" || exit 1
nohup .venv/bin/python -m dj_intake.app >/dev/null 2>&1 &
