@echo off
cd /d "%~dp0"
echo ========================================================
echo Starting Threat Cascade on Webcam (Press Esc to exit)...
echo ========================================================
.\venv\python.exe run_video.py --source 0
pause
