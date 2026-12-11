"""Run the cascade on a webcam (--source 0) or a video file.  Bangla text goes to the console and the JSONL log
(OpenCV cannot draw Bangla); pass --font <bangla.ttf> to also burn it into the preview."""
import argparse, json, time, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _pkg_alias  # noqa: F401  lets the folder have any name
import cv2, numpy as np
from threat_cascade import ThreatCascade, CascadeConfig, SessionTracker


def draw_text(img, text, org, font_path, size=26, color=(255, 255, 255)):
    from PIL import Image, ImageDraw, ImageFont
    im = Image.fromarray(cv2.cvtColor(img, cv2.COLOR_BGR2RGB))
    ImageDraw.Draw(im).text(org, text, font=ImageFont.truetype(font_path, size), fill=color[::-1])
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


# BGR colour per emotion for face boxes and labels
EMOTION_COLORS = {
    "Happy": (0, 200, 0), "Neutral": (200, 200, 200), "Sad": (220, 120, 0), "Angry": (0, 0, 230),
    "Disgust": (140, 40, 140), "Fear": (0, 140, 255), "Surprise": (0, 220, 255),
}
DARK_TEXT = {"Neutral", "Surprise"}            # light label backgrounds get black text
FONT = cv2.FONT_HERSHEY_SIMPLEX


def put(img, text, org, color, scale=0.6, thick=2):
    """Text with a dark outline so it stays readable on any background."""
    cv2.putText(img, text, org, FONT, scale, (0, 0, 0), thick + 2, cv2.LINE_AA)
    cv2.putText(img, text, org, FONT, scale, color, thick, cv2.LINE_AA)


def draw_overlay(frame, r, cfg, last_lip, font_path=None):
    H, W = frame.shape[:2]
    k = max(0.6, W / 960)                       # scale text/lines with the frame size
    lw = max(2, int(round(2 * k)))
    # 1) every face: coloured box + "Emotion 80.8%" tag
    for i, (box, label, prob) in enumerate(r.faces):
        x1, y1, x2, y2 = box
        color = EMOTION_COLORS.get(label, (160, 160, 160))
        cv2.rectangle(frame, (x1, y1), (x2, y2), color, lw)
        if label:
            text, fs = f"{label} {prob * 100:.1f}%", 0.7 * k
            (tw, th), base = cv2.getTextSize(text, FONT, fs, lw)
            pad = int(4 * k)
            ty = y1 - 2 * pad if y1 - th - 3 * pad >= 0 else y2 + th + 2 * pad     # above the box, or below if no room
            tx = min(max(0, x1), max(0, W - tw - 2 * pad))
            cv2.rectangle(frame, (tx, ty - th - pad), (tx + tw + 2 * pad, ty + base), color, -1)
            cv2.putText(frame, text, (tx + pad, ty), FONT, fs, (0, 0, 0) if label in DARK_TEXT else (255, 255, 255), lw, cv2.LINE_AA)
        if i == 0 and r.gate_open:                                    # the face being lip-read
            o = lw + 2
            cv2.rectangle(frame, (x1 - o, y1 - o), (x2 + o, y2 + o), (0, 0, 255), lw)
            put(frame, "LIP READING", (x1, min(H - 6, y2 + int(26 * k))), (0, 0, 255), 0.55 * k, lw)

    # 2) header: face count, lip-reading switch, trigger gauge
    y = int(30 * k)
    put(frame, f"Faces detected: {len(r.faces)}", (10, y), (0, 255, 0), 0.8 * k, lw)
    trig, thr = r.trigger, cfg.trigger_thresholds.get(r.trigger or "", 0)
    if r.gate_open and trig:
        status, col = f"Lip reading: ON  ({trig} {r.intensity * 100:.0f}% >= {thr * 100:.0f}%)", (0, 0, 255)
    elif r.gate_open:
        status, col = "Lip reading: ON", (0, 0, 255)
    elif trig and r.faces:
        status, col = f"Lip reading: off  (closest: {trig} {r.intensity * 100:.0f}% / needs {thr * 100:.0f}%)", (255, 255, 255)
    else:
        status, col = "Lip reading: off", (255, 255, 255)
    y += int(28 * k)
    put(frame, status, (10, y), col, 0.6 * k, lw)
    y += int(10 * k)
    gw, gh = int(220 * k), int(10 * k)
    bar = int(gw * min(1.0, r.ema / 2))                               # gauge: centre line = threshold
    cv2.rectangle(frame, (10, y), (10 + gw, y + gh), (60, 60, 60), -1)
    cv2.rectangle(frame, (10, y), (10 + bar, y + gh), (0, 0, 255) if r.gate_open else (0, 200, 0), -1)
    cv2.line(frame, (10 + gw // 2, y - 3), (10 + gw // 2, y + gh + 3), (255, 255, 255), 1)

    # 3) last lip-reading result
    if last_lip:
        y += gh + int(26 * k)
        put(frame, f"LIP {last_lip.status} {last_lip.translation or last_lip.reason} p={last_lip.posterior:.2f}",
            (10, y), (0, 255, 255), 0.65 * k, lw)
        if font_path and last_lip.word:
            frame = draw_text(frame, last_lip.word, (10, y + int(8 * k)), font_path, size=int(26 * k))
    return frame


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", default="0")
    ap.add_argument("--config", default=None)
    ap.add_argument("--out", default=None, help="annotated mp4")
    ap.add_argument("--log", default="events.jsonl")
    ap.add_argument("--font", default=None)
    ap.add_argument("--no_show", action="store_true")
    ap.add_argument("--reports_dir", default="reports", help="directory to save session reports and plots")
    ap.add_argument("--duration", type=float, default=None, help="auto-stop session after N seconds")
    a = ap.parse_args()
    live = a.source.isdigit()
    cfg = CascadeConfig.load(a.config, async_lip=live)       # async for webcam so the preview never stalls
    cas = ThreatCascade(cfg)
    if live and sys.platform == "darwin":
        # macOS: ask for AVFoundation directly (the default probe also tries the Orbbec/OBSENSOR backend and prints errors)
        cap = cv2.VideoCapture(int(a.source), cv2.CAP_AVFOUNDATION)
    else:
        cap = cv2.VideoCapture(int(a.source) if live else a.source)
    if not cap.isOpened():
        print(f"[ERROR] Could not open video source {a.source!r}.")
        if live and sys.platform == "darwin":
            print("  - Allow camera access: System Settings > Privacy & Security > Camera > enable Terminal / Visual Studio Code, then restart it.")
            print("  - Try another camera index, e.g. --source 1 (an iPhone Continuity Camera can take index 0 or 1).")
        sys.exit(1)
    if live:                      # 1280x720: the lip model's training resolution, and a preview that fits a laptop screen
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 1280); cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 720)
    fps = cap.get(cv2.CAP_PROP_FPS) or 25.0
    fails = 0                     # webcams (especially on macOS) return a few empty frames while warming up
    writer, last_lip, i, t_start = None, None, 0, time.monotonic()
    log = open(a.log, "w", encoding="utf-8")
    tracker = SessionTracker(models_dir=os.path.dirname(cfg.emotion_model) or "models", off_ratio=cfg.off_ratio)
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                fails += 1
                if live and fails < 150:          # ~5 s of grace for camera start-up / dropped frames
                    time.sleep(0.03)
                    continue
                if live:
                    print("[ERROR] Camera opened but sent no frames. Check camera permission or try --source 1.")
                break
            fails = 0
            t = (time.monotonic() - t_start) if live else i / fps
            if a.duration is not None and t >= a.duration:
                break
            r = cas.process(frame, t); i += 1
            tracker.record_frame(t, r.label, r.score, r.ema, r.gate_open, r.box is not None)
            if r.opened or r.closed:
                log.write(json.dumps({"t": round(t, 2), "event": "gate_open" if r.opened else "gate_close", "level": round(r.ema, 3), "trigger": r.trigger, "intensity": round(r.intensity, 3)}) + "\n")
            for w in r.words:
                last_lip = w
                d = {"t0": round(w.t0, 2), "t1": round(w.t1, 2), "status": w.status, "word": w.word, "english": w.translation,
                     "posterior": round(w.posterior, 3), "gap": round(w.gap, 2), "top": [[a, b, round(p, 3)] for a, b, p in w.top],
                     "greedy": w.greedy, "n_frames": w.n_frames, "reason": w.reason, "latency_ms": round(w.latency_ms)}
                tracker.record_word(d)
                log.write(json.dumps(d, ensure_ascii=False) + "\n"); log.flush()
                alts = ", ".join(f"{a} {p:.2f}" for a, _, p in w.top[1:3])
                print(f"[{w.t0:5.1f}-{w.t1:5.1f}s] {w.status:9s} {w.word} ({w.translation}) p={w.posterior:.2f}  alt: {alts} {w.reason}")
            frame = draw_overlay(frame, r, cfg, last_lip, a.font)
            if a.out:
                if writer is None:
                    writer = cv2.VideoWriter(a.out, cv2.VideoWriter_fourcc(*"mp4v"), fps, (frame.shape[1], frame.shape[0]))
                writer.write(frame)
            if not a.no_show:
                cv2.imshow("threat cascade", frame)
                if cv2.waitKey(1) & 0xFF == 27:
                    break
    except KeyboardInterrupt:
        print("\nSession interrupted by user.")
    finally:
        for w in cas.close():
            d = {"t0": round(w.t0, 2), "t1": round(w.t1, 2), "status": w.status, "word": w.word, "english": w.translation,
                 "posterior": round(w.posterior, 3), "gap": round(w.gap, 2), "top": [[a, b, round(p, 3)] for a, b, p in w.top],
                 "greedy": w.greedy, "n_frames": w.n_frames, "reason": w.reason, "latency_ms": round(w.latency_ms)}
            tracker.record_word(d)
            print(f"[{w.t0:5.1f}-{w.t1:5.1f}s] {w.status:9s} {w.word} ({w.translation}) p={w.posterior:.2f}")
        if writer: writer.release()
        cap.release()
        cv2.destroyAllWindows()
        log.close()
        # Generate session completion report with accuracy, training curves, and confusion matrix
        tracker.generate_report(a.reports_dir)


if __name__ == "__main__":
    main()
