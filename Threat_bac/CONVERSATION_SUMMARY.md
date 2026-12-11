# Conversation Summary & Decision Log

This document records the exact steps, context, and solutions resolved during the setup of the Threat Cascade repository.

---

## Background & Problem Statement
* The project combines:
  1. **Facial Emotion Recognition (FER)**: Trained on an Indian FER dataset with a Custom Residual CNN (5 residual blocks, Keras 3.13+).
  2. **Bengali Lip-Reading (LipNet / LipBengal)**: Trained on 80 speakers (503 Bengali words) using Keras 2.10 (3D-CNN + 2x BiLSTM).
* A single deployment environment is required to load both models simultaneously without retraining either model.

---

## Key Technical Decisions & Solutions

### 1. Unified Keras 3 / TensorFlow 2.x Environment
* **Challenge:** The LipNet model was saved in Keras 2.10 (mixed float16 HDF5 format), which cannot be deserialized directly by Keras 3.
* **Solution in `models.py`:** Rather than loading the legacy file via `tf.keras.models.load_model()`, the LipNet computational graph is rebuilt dynamically in Keras 3, and the trained weights are injected directly layer-by-layer by layer name from the H5 file.
* **Python Version:** Windows TensorFlow requires Python 3.11 or 3.12 (Python 3.13 is not supported yet on native Windows). Python 3.11 was selected and deployed.

### 2. Resolving Nested Directory Unpack
* When `threat_cascade.zip` was extracted on Windows, it created `threat_cascade/threat_cascade/`.
* The inner directory was moved up so that `threat_cascade` is the top-level package with `models/`, `assets/`, `tests/`, and `run_video.py`.

### 3. Model Weight Relocation
* `best_fold_model.keras` was copied from `FER_keras_models/final_export/best_fold_model.keras` into `threat_cascade/models/`.
* `ensemble_model.keras` was also copied into `threat_cascade/models/` for optional ensemble testing.
* `lipbengal_model.keras` was copied from the root folder into `threat_cascade/models/`.

### 4. PowerShell Virtualenv Script Restriction Fix
* PowerShell threw:
  ```
  .\venv\Scripts\activate : The term '.\venv\Scripts\activate' is not recognized
  ```
  and `PSSecurityException: File cannot be loaded because running scripts is disabled on this system`.
* **Fixes provided:**
  1. Direct execution: `.\venv\python.exe run_video.py --source 0` (bypasses script policies entirely).
  2. Added custom `Activate.ps1` and `activate.bat` to `venv/Scripts/`.
  3. Added `run_webcam.bat` for one-click startup.

---

## Verification Summary
* `python tests/test_gate.py`: **All 5 tests passed.**
* `python tests/test_segmenter_decode.py`: **All 7 tests passed.**
* Full model warm-up (`ThreatCascade`): Both models initialized, weights loaded, and synthetic test frames processed with 0 errors.
