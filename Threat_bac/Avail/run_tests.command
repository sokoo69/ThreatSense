#!/usr/bin/env bash
# Run the verification tests (macOS)
# Double-click in Finder, or run:  ./run_tests.command
cd "$(dirname "$0")" || exit 1

echo "========================================================"
echo "Running Verification Tests..."
echo "========================================================"

if [ ! -x ./venv_mac/bin/python ]; then
    echo "[ERROR] ./venv_mac not found. Run setup_env.command first."
else
    echo
    echo "[1/2] Testing Threat Gate Logic:"
    ./venv_mac/bin/python tests/test_gate.py
    echo
    echo "[2/2] Testing Segmenter and CTC Lexicon Decoder:"
    ./venv_mac/bin/python tests/test_segmenter_decode.py
fi

echo
read -n 1 -s -r -p "Press any key to close..."
echo
