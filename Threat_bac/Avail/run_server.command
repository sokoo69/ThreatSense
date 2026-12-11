#!/bin/bash
# Starts the backend for the ThreatSense dashboard: ws://localhost:8000/ws/stream
cd "$(dirname "$0")"
./venv_mac/bin/python server.py "$@"
