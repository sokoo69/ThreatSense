@echo off
cd /d "%~dp0"
echo ========================================================
echo Threat Cascade: Automated Team Environment Setup
echo ========================================================
echo.

echo [1/4] Checking Conda / Python...
where conda >nul 2>nul
if %errorlevel% neq 0 (
    echo [ERROR] conda was not found in PATH.
    echo Please install Anaconda/Miniconda or add it to PATH.
    pause
    exit /b 1
)

echo [2/4] Creating Python 3.11 environment in .\venv ...
call conda create -p .\venv python=3.11 pip -y
if %errorlevel% neq 0 (
    echo [ERROR] Failed to create conda environment.
    pause
    exit /b 1
)

echo [3/4] Installing dependencies from requirements.txt ...
call .\venv\python.exe -m pip install -r requirements.txt
if %errorlevel% neq 0 (
    echo [ERROR] pip install failed.
    pause
    exit /b 1
)

echo [4/4] Downloading face detector and landmark assets...
call .\venv\python.exe fetch_assets.py
if %errorlevel% neq 0 (
    echo [ERROR] Asset download failed.
    pause
    exit /b 1
)

echo.
echo ========================================================
echo Setup Complete! Running verification tests...
echo ========================================================
call .\venv\python.exe tests/test_gate.py
call .\venv\python.exe tests/test_segmenter_decode.py
echo.
echo You can now run the system using: run_webcam.bat
pause
