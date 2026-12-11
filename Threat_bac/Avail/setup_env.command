#!/usr/bin/env bash
# Threat Cascade: Automated Team Environment Setup (macOS)
# Double-click in Finder, or run:  ./setup_env.command
cd "$(dirname "$0")" || exit 1

pause() { echo; read -n 1 -s -r -p "Press any key to close..."; echo; }
fail()  { echo "[ERROR] $1"; pause; exit 1; }

echo "========================================================"
echo "Threat Cascade: Automated Team Environment Setup (macOS)"
echo "========================================================"
echo

PY=./venv_mac/bin/python

echo "[1/4] Checking Conda / Python..."
# Finder-launched scripts don't load ~/.zshrc, so conda may not be on PATH.
# Look in the usual install locations as well.
CONDA=""
if command -v conda >/dev/null 2>&1; then
    CONDA="$(command -v conda)"
else
    for c in "$HOME/miniconda3/bin/conda" "$HOME/anaconda3/bin/conda" \
             "$HOME/miniforge3/bin/conda" "$HOME/mambaforge/bin/conda" \
             "/opt/miniconda3/bin/conda" "/opt/anaconda3/bin/conda" \
             "/opt/homebrew/Caskroom/miniconda/base/bin/conda" \
             "/opt/homebrew/Caskroom/miniforge/base/bin/conda" \
             "/usr/local/Caskroom/miniconda/base/bin/conda"; do
        if [ -x "$c" ]; then CONDA="$c"; break; fi
    done
fi

# Fallback when conda is missing: a system Python 3.11 / 3.12 (e.g. from Homebrew or python.org)
SYS_PY=""
if [ -z "$CONDA" ]; then
    for p in python3.11 python3.12 /opt/homebrew/bin/python3.11 /opt/homebrew/bin/python3.12 \
             /usr/local/bin/python3.11 /usr/local/bin/python3.12; do
        if command -v "$p" >/dev/null 2>&1; then SYS_PY="$(command -v "$p")"; break; fi
    done
    if [ -z "$SYS_PY" ]; then
        echo "[ERROR] Neither conda nor Python 3.11/3.12 was found."
        echo "Install Miniconda (https://docs.conda.io/en/latest/miniconda.html)"
        echo "or run:  brew install python@3.11"
        pause; exit 1
    fi
    echo "    conda not found - using $SYS_PY"
else
    echo "    using conda at $CONDA"
fi

echo "[2/4] Creating Python 3.11 environment in ./venv_mac ..."
if [ -x "$PY" ]; then
    echo "    ./venv_mac already exists - reusing it (delete the venv_mac folder to rebuild)."
elif [ -n "$CONDA" ]; then
    "$CONDA" create -p ./venv_mac python=3.11 pip -y || fail "Failed to create conda environment."
else
    "$SYS_PY" -m venv ./venv_mac || fail "Failed to create virtual environment."
fi

echo "[3/4] Installing dependencies from requirements.txt ..."
"$PY" -m pip install --upgrade pip
"$PY" -m pip install -r requirements.txt || fail "pip install failed."

echo "[4/4] Downloading face detector and landmark assets..."
"$PY" fetch_assets.py || fail "Asset download failed."

echo
echo "========================================================"
echo "Setup Complete! Running verification tests..."
echo "========================================================"
"$PY" tests/test_gate.py
"$PY" tests/test_segmenter_decode.py
echo
echo "You can now run the system using: run_webcam.command"
pause
