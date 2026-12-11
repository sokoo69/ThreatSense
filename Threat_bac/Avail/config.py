"""All tunables in one place. Values marked FROM CODE were read from your LipBengal training scripts;
values marked UNCALIBRATED are sensible defaults that need your data (see eval_lip_words.py)."""
from __future__ import annotations
import json
from dataclasses import dataclass, field, asdict

EMOTION_CLASSES = ["Angry", "Disgust", "Fear", "Happy", "Neutral", "Sad"]   # FER notebook output order

# Mouth box as fractions of the Haar face box: (x0, x1, y0, y1).
CROP_RECIPES = {
    "80spk":   (0.15, 0.85, 0.65, 0.98),   # 03_train_80speakers.py  <- the script documented to produce your weights
    "03train": (0.18, 0.82, 0.62, 0.98),   # 03_train.py (later fine-tuning family)
}

_LEGACY_KEYS = {"threat_weights", "thr_on", "thr_off"}     # old weighted-sum gate (pre per-emotion thresholds)


@dataclass
class CascadeConfig:
    # ---- files ---------------------------------------------------------------------------
    emotion_model: str = "models/best_fold_model.keras"   # or models/ensemble_model.keras (3.5x slower)
    lip_weights: str = "models/lipbengal_model.keras"
    assets_dir: str = "assets"
    vocab_path: str = "models/vocab.json"        # [''] + the 73 symbols of 03_train.py (index 0 = OOV), blank = last
    lexicon_path: str = "models/lexicon.json"    # 503 words from annotation_data.xlsx, with English glosses

    # ---- stage 1: face emotion gate -------------------------------------------------------
    # Lip reading switches ON when the (smoothed) intensity of ANY of these emotions reaches its threshold.
    # Emotions the model does not output are ignored (the current FER model has no "Surprise" class).
    trigger_thresholds: dict = field(default_factory=lambda: {
        "Happy": 0.20,
        "Sad": 0.40, "Surprise": 0.40, "Angry": 0.40, "Disgust": 0.40,
        "Fear": 0.50,
    })
    off_ratio: float = 0.80          # starts the hold timer once every emotion is below 80% of its threshold
    temperature: float = 1.0
    face_conf: float = 0.5
    face_margin: float = 0.30
    max_faces: int = 5               # faces labelled on screen; lip reading follows the most confident one
    emotion_stride: int = 3          # ~10 Hz at 30 fps
    ema_alpha: float = 0.35
    min_on_samples: int = 3          # consecutive emotion samples above threshold before opening (~0.3 s)
    hold_seconds: float = 2.0

    # ---- stage 2: word-level lip reading (FROM CODE unless noted) --------------------------
    lip_frames: int = 45             # clips are <=45 native frames, zero-padded at the END
    lip_hw: tuple = (50, 100)
    lip_fps: float = 30.0            # recordings are 1280x720 @ 30 fps; clips use native frames, no resampling
    norm: str = "per_frame"          # (gray-mean)/(std+1e-6) PER FRAME. alternatives: "per_clip", "unit"
    crop_recipe: str = "80spk"
    ring_seconds: float = 4.5        # look-back buffer
    lip_interval: float = 0.5        # how often the lip stage scans the buffer while the gate is open
    blank_index: int = -1            # last class (ctc_batch_cost convention) - confirmed by vocab size 74 + 1

    # word segmentation from lip motion (UNCALIBRATED)
    seg_min_frames: int = 6          # training kept clips of 5..45 frames
    seg_max_frames: int = 45
    seg_pad: int = 2
    seg_merge_gap: int = 4           # bridge brief closures inside a word (bilabials)
    seg_act_floor: float = 0.015     # min lip-aperture movement (fraction of mouth width) to count as speech
    seg_act_rel: float = 0.35

    # quality gates: the model was trained on frontal studio video
    min_face_frac: float = 0.75
    max_yaw: float = 0.25
    min_mouth_px: float = 24.0

    # decoding / confidence (UNCALIBRATED)
    lip_top_k: int = 5
    lip_temperature: float = 1.0
    lip_min_post: float = 0.5        # posterior of the best word required to call it "ok"
    lip_max_gap: float = 1e9         # optional out-of-vocabulary guard (nats); calibrate with eval_lip_words.py
    async_lip: bool = False

    def save(self, path):
        with open(path, "w", encoding="utf-8") as f:
            json.dump(asdict(self), f, indent=2, ensure_ascii=False)

    @classmethod
    def load(cls, path=None, **overrides):
        cfg = cls()
        if path:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            for k, v in data.items():
                if k in _LEGACY_KEYS:
                    print(f"[config] ignoring old setting '{k}' (replaced by trigger_thresholds)")
                    continue
                if not hasattr(cfg, k):
                    raise KeyError(f"unknown config key: {k}")
                setattr(cfg, k, tuple(v) if k == "lip_hw" else v)
        for k, v in overrides.items():
            setattr(cfg, k, v)
        return cfg
