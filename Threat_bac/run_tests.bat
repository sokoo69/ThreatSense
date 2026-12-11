@echo off
cd /d "%~dp0"
echo ========================================================
echo Running Verification Tests...
echo ========================================================
echo.
echo [1/2] Testing Threat Gate Logic:
call .\venv\python.exe tests/test_gate.py
echo.
echo [2/2] Testing Segmenter and CTC Lexicon Decoder:
call .\venv\python.exe tests/test_segmenter_decode.py
echo.
pause
