@echo off
cd /d "%~dp0"
echo ========================================================
echo Starting Threat Cascade on Webcam...
echo (Click camera window and press ESC to exit)
echo ========================================================
call .\venv\python.exe run_video.py --source 0
pause
