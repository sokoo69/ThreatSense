#!/usr/bin/env bash
# Start Threat Cascade on the webcam (macOS)
# Double-click in Finder, or run:  ./run_webcam.command
cd "$(dirname "$0")" || exit 1

echo "========================================================"
echo "Starting Threat Cascade on Webcam..."
echo "(Click camera window and press ESC to exit)"
echo "========================================================"

if [ ! -x ./venv_mac/bin/python ]; then
    echo "[ERROR] ./venv_mac not found. Run setup_env.command first."
else
    ./venv_mac/bin/python run_video.py --source 0
fi

echo
read -n 1 -s -r -p "Press any key to close..."
echo
