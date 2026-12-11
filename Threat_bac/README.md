# Threat Cascade: Team Setup & Replication Guide

This guide contains everything your team needs to replicate, set up, verify, and run the **Threat Cascade System** (Facial Emotion Recognition + Bengali Lip-Reading) from scratch.

---

## 1. System Overview

```
                                  [ Live Webcam / Video Feed ]
                                                │
                                                ▼
                                    Face Detection (Caffe SSD)
                                                │
                        ┌───────────────────────┴────────────────────────┐
                        ▼                                                ▼
           [ Rolling Ring Buffer ]                           [ Emotion Residual CNN ]
        (Caches last 4.5s face crops)                        (Runs every 3rd frame ~10Hz)
                        │                                                │
                        │                                                ▼
                        │                                   [ Threat Gate & Hysteresis ]
                        │                                 (Smoothed EMA on Angry/Fear/Disgust)
                        │                                                │
                        ▼                                                ▼
              Gate OPEN Trigger ─────────────────────────────────► [ Gate Condition ]
                        │
                        ▼
         [ Word Segmentation Engine ]
      (LBF 68-point landmarks: lip aperture)
                        │
                        ▼
          [ Bengali LipNet (3D-CNN + BiLSTM) ]
      (45 frames x 50h x 100w per-frame z-score)
                        │
                        ▼
      [ Vectorized Lexicon CTC Decoder ]
     (Exhaustive scoring over 503 Bengali words)
                        │
                        ▼
        Console Output + events.jsonl Log
```

---

## 2. Prerequisites

* **Operating System:** Windows 10 or 11 (64-bit), or macOS (Intel or Apple Silicon). For macOS, see [Section 7](#7-running-on-macos).
* **Python Version:** **Python 3.11 or 3.12** *(DO NOT use Python 3.13, as TensorFlow native wheels on Windows do not support 3.13 yet).*
* **Hardware:** Webcam (built-in or USB) and CPU or GPU.
* **Tools:** PowerShell or Command Prompt, and Anaconda/Miniconda (recommended).

---

## 3. Directory Layout

Ensure your `threat_cascade` folder is arranged exactly as shown below:

```
threat_cascade/
├── assets/                                 # Populated automatically by fetch_assets.py
│   ├── deploy.prototxt
│   ├── res10_300x300_ssd_iter_140000.caffemodel
│   └── lbfmodel.yaml
├── models/
│   ├── best_fold_model.keras               # Copied from FER_keras_models/final_export/
│   ├── ensemble_model.keras                # Copied from FER_keras_models/final_export/ (optional)
│   ├── lipbengal_model.keras               # Copied from root folder (Lip bengal model)
│   ├── class_labels.json                   # ["Angry", "Disgust", "Fear", "Happy", "Neutral", "Sad"]
│   ├── vocab.json                          # 75 CTC symbols
│   └── lexicon.json                        # 503 Bengali words with English translations
├── tests/
│   ├── test_gate.py
│   └── test_segmenter_decode.py
├── venv/                                   # Python 3.11 virtual environment
├── calibrate_gate.py                       # Gate calibration tool
├── cascade.py                              # Core pipeline coordinator
├── config.py                               # Global tunables & thresholds
├── decode.py                               # Fast NumPy CTC forward decoder
├── eval_lip_words.py                       # Unseen-speaker evaluation script
├── face.py                                 # Face detection, landmarks & mouth crop
├── fetch_assets.py                         # Asset download script
├── gate.py                                 # Temporal threat gate logic
├── lip.py                                  # Lip preprocessing & recognition stage
├── models.py                               # Model architecture & weight loader bridge
├── requirements.txt                        # Python dependencies
├── run_video.py                            # Main execution script
├── run_webcam.bat                          # Double-click launcher
└── segmenter.py                            # Lip-motion word segmentation
```

> [!IMPORTANT]
> **Avoid Nested Unzipping:** When extracting `threat_cascade.zip`, Windows often extracts to `threat_cascade/threat_cascade/`. Flatten it so that `models/`, `assets/`, and `run_video.py` sit directly inside `threat_cascade/`.

---

## 4. Step-by-Step Setup Instructions

### Step 1: Place the Model Weights
Copy the models into `threat_cascade/models/`:
1. Copy `best_fold_model.keras` from `FER_keras_models/final_export/best_fold_model.keras`.
2. Copy `lipbengal_model.keras` from the root directory into `threat_cascade/models/lipbengal_model.keras`. *(Do not rename or re-save it; the loader expects this specific Keras 2 HDF5 format).*

### Step 2: Create a Fresh Python 3.11 Environment
Open PowerShell or Command Prompt, navigate to `threat_cascade`:

```powershell
cd path\to\threat_cascade
```

Using Conda:
```powershell
conda create -p .\venv python=3.11 pip -y
```

*(Note: If Conda prompts for Terms of Service, run `conda tos accept --all` or accept the displayed channel URLs).*

### Step 3: Install Required Packages
Install dependencies using the virtual environment's pip:

```powershell
.\venv\python.exe -m pip install -r requirements.txt
```

*Key pinned packages in `requirements.txt`:*
* `tensorflow>=2.18`
* `keras>=3.13`
* `opencv-contrib-python==4.10.0.84`
* `h5py`, `numpy`, `pandas`, `pillow`

### Step 4: Download Face & Landmark Models
Run the asset downloader (downloads ~67 MB of Caffe SSD face detection weights and 68-point LBF landmark model):

```powershell
.\venv\python.exe fetch_assets.py
```
*Expected output: `assets ready`.*

### Step 5: Run Verification Unit Tests
Validate that the gate logic, segmenter, and CTC forward decoder pass all tests:

```powershell
.\venv\python.exe tests/test_gate.py
.\venv\python.exe tests/test_segmenter_decode.py
```
*Expected output:*
```
PASS test_calm_never_opens
PASS test_sustained_anger_opens_and_closes_with_hold
PASS test_single_frame_blip_is_ignored
PASS test_noisy_per_frame_errors_rarely_fire
PASS test_no_face_never_opens

PASS test_finds_three_words
PASS test_silence_gives_nothing
PASS test_missing_face_gives_nothing
PASS test_overlong_run_is_split_to_max_45
PASS test_short_closure_does_not_split_a_word
PASS test_ctc_matches_keras
   planted-word top-5 recovery 40/40 under heavy noise; decode 88 ms
PASS test_decoder_recovers_planted_word_and_is_fast
```

---

## 5. How to Run the Cascade

### A. Live Webcam
```powershell
.\venv\python.exe run_video.py --source 0
```
*Or double-click `run_webcam.bat`.*

### B. Pre-recorded Video File
```powershell
.\venv\python.exe run_video.py --source "path\to\clip.mp4" --out annotated.mp4 --no_show
```

### C. How to Close/Exit
* **From the camera window:** Click on the preview window and press the **`Esc`** key.
* **From the terminal:** Press **`Ctrl` + `C`**.

---

## 6. Output & Logs

* **Visual GUI Overlay:**
  * Face bounding box: **Green** = Calm/Neutral, **Red** = Threat Gate OPEN.
  * Top status bar: Current detected emotion + Gate status (OPEN/closed).
  * Threat gauge: Live indicator showing EMA threat level and trigger threshold.
  * Lip-reading indicator: Displays status (`ok` / `uncertain` / `rejected`), English translation, and posterior confidence.
* **Console & Log File:**
  * Every finished word is saved to `events.jsonl` with full timestamps, top-5 candidates, posterior probabilities, and raw greedy CTC output.

---

## 7. Running on macOS

The `.bat` launchers have macOS equivalents. They are in the code folder (`Avail/`, next to `run_video.py`). The Mac environment is `venv_mac/`, so the Windows `venv/` stays untouched and the folder still works on both systems. The folder can have any name: `_pkg_alias.py` makes `import threat_cascade` work anyway.

| Windows            | macOS                  | What it does                                         |
|--------------------|------------------------|------------------------------------------------------|
| `setup_env.bat`    | `setup_env.command`    | Creates `venv_mac`, installs requirements, fetches assets, runs tests |
| `run_webcam.bat`   | `run_webcam.command`   | Starts the cascade on the webcam                     |
| `run_tests.bat`    | `run_tests.command`    | Runs the two verification test files                |

**First-time setup:**
```bash
cd path/to/Avail
chmod +x *.command          # needed if the files came from a zip or from Windows
./setup_env.command
```
After that, you can double-click any `.command` file in Finder.

**Mac-specific notes:**
* **Python:** Use Python 3.11 or 3.12. `setup_env.command` uses conda if it finds it (including the usual `~/miniconda3`, `~/anaconda3`, `~/miniforge3` and Homebrew locations). Otherwise it creates a normal venv with `python3.11`/`python3.12`. You can install one with `brew install python@3.11`.
* **Interpreter path:** On macOS the venv's Python is `./venv_mac/bin/python`, not `.\venv\python.exe`. Change the manual commands in this guide to match, for example:
  ```bash
  ./venv_mac/bin/python run_video.py --source 0
  ./venv_mac/bin/python run_video.py --source "path/to/clip.mp4" --out annotated.mp4 --no_show
  source venv_mac/bin/activate        # optional: activation works without any policy changes
  ```
* **Camera permission:** The first time you run it, macOS asks whether Terminal can use the camera. If you denied it, or no frames arrive, enable **System Settings → Privacy & Security → Camera → Terminal** (or iTerm/VS Code) and then restart the app.
* **"Cannot be opened because it is from an unidentified developer":** Right-click the `.command` file, choose **Open**, then click **Open** again. Or run `xattr -d com.apple.quarantine *.command`.
* **Apple Silicon (M1–M4):** The standard `tensorflow` package installs and runs on the CPU. If you want GPU acceleration, you can also run `./venv_mac/bin/python -m pip install tensorflow-metal` (optional).

---

## 8. Common Troubleshooting FAQ

#### Q1: `.\venv\Scripts\activate` fails with "cannot be loaded because running scripts is disabled on this system"
* **Reason:** Windows PowerShell restricts unsigned script execution by default.
* **Fix:** You don't need to activate! Run directly with `.\venv\python.exe run_video.py --source 0`. Or, if you want activation in PowerShell, run:
  ```powershell
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
  . .\venv\Scripts\Activate.ps1
  ```

#### Q2: `ModuleNotFoundError: No module named 'threat_cascade'`
* **Reason:** Commands must be executed from inside the `threat_cascade` folder so that relative imports resolve correctly.
* **Fix:** Make sure your working directory is `threat_cascade` (`cd threat_cascade`).

#### Q3: OpenCV GUI does not render Bengali script
* **Reason:** OpenCV's default `cv2.putText` only supports basic ASCII characters.
* **Fix:** Pass a Bengali TrueType font via the `--font` flag:
  ```powershell
  .\venv\python.exe run_video.py --source 0 --font "path\to\kalpurush.ttf"
  ```
  *(Even without `--font`, English translations print to the screen, and Bengali text is fully printed to the console and `events.jsonl`).*
