# Threshold cascade: face-emotion gate -> Bengali word lip reading (no retraining)

```
camera -> face detect -+-> ring buffer: last 4.5 s of face crops (cheap, always on)
                       |
                       +-> every 3rd frame: Emotion CNN -> threat score -> EMA -> hysteresis gate
                                                                                      |
                                    gate OPEN: scan the buffer every 0.5 s  <---------+   (one final scan when it closes)
                                                |
   lip aperture (LBF landmarks) -> word segmentation (5-45 frames, like your training clips)
                                                |
   per word: Haar mouth box (your recipe) -> 45x50x100 clip, per-frame z-score, zero-padded at the end
                                                |
   LipNet -> exhaustive CTC scoring of all 503 lexicon words -> top-5 + posterior -> ok / uncertain / rejected
```

## Why it looks like this (read from your LipBengal code)
* The model is a **word** recogniser: one annotated word (5-45 native frames, 1280x720 @ 30 fps) per clip, so
  continuous video must be **segmented into words** first.
* It knows exactly the **503 words** in annotation_data.xlsx (models/lexicon.json). Anything else gets mapped to
  the nearest of those words - there is no way around that without retraining.
* Preprocessing reproduced from `03_train_80speakers.py`: Haar face box -> x 15-85 %, y 65-98 % -> 100x50 ->
  gray -> **per-frame** z-score -> zeros after the last frame. CTC blank = last class (74).

## Setup
```
pip install -r requirements.txt
python fetch_assets.py                         # face detector + landmark model (~67 MB)
put in models/ :  best_fold_model.keras (or ensemble_model.keras) + class_labels.json   lipbengal_model.keras   (vocab.json + lexicon.json are included)
python tests/test_gate.py && python tests/test_segmenter_decode.py
```

## Do these before trusting any output
1. **Measure the lip stage on speakers it never saw** (s81-s100 are in your Dataset but not in the s1-s80 run):
   `python eval_lip_words.py --dataset <Dataset folder> --speakers s81-s100 --n 400`
   It prints top-1/top-5, and an accuracy-vs-coverage table -> pick `lip_min_post` from it. It runs your exact
   training preprocessing ('train') and the cascade's ('deploy'); they should agree, otherwise tell me the gap.
2. **Calibrate the gate** (1 temperature + 2 thresholds; no network training):
   `python calibrate_gate.py --data_dir <FER test folder> --target_recall 0.90 --out gate_config.json`
3. **Record yourself** saying a few lexicon words at 30 fps and check `events.jsonl`: the word-segmentation
   thresholds (`seg_*` in config.py) are the least validated part.

## Run
```
python run_video.py --source 0 --config gate_config.json                       # webcam
python run_video.py --source clip.mp4 --config gate_config.json --out annotated.mp4 --no_show
```
Output: console + `events.jsonl` (gate open/close; every word with status, top-5, posterior, English gloss).
