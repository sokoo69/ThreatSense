"""WebSocket server for the ThreatSense dashboard (the Next.js app one folder up).

The browser sends each video frame as one binary JPEG message. For every frame it analyses, the server
replies with one JSON message in the dashboard's InferenceFrame format (see src/monitor/types.ts):

    {"timestamp": ms, "face": {"emotions": {...7 classes...}, "box": {x,y,w,h}} | null,
     "faces": [{"box", "emotion", "confidence"}, ...]   every face in view, faces[0] = the lip-read one,
     "lip": {"word", "translation", "confidence", "amplitude", "box"} | null}

Run (from this folder):  ./venv_mac/bin/python server.py            -> ws://localhost:8000/ws/stream
"""
import argparse, asyncio, json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _pkg_alias  # noqa: F401  lets the folder have any name
import cv2, numpy as np
import uvicorn
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from threat_cascade import ThreatCascade, CascadeConfig, EMOTION_CLASSES

DASHBOARD_EMOTIONS = ["angry", "disgust", "fear", "happy", "neutral", "sad", "surprise"]
WORD_HOLD_SECONDS = 2.5     # keep a decoded word on screen this long, since each word is reported only once

app = FastAPI()
args = None


def norm_box(box, w, h):
    if box is None:
        return None
    x1, y1, x2, y2 = (float(v) for v in box)
    return {"x": max(0.0, x1 / w), "y": max(0.0, y1 / h), "w": (x2 - x1) / w, "h": (y2 - y1) / h}


def to_emotions(probs):
    out = dict.fromkeys(DASHBOARD_EMOTIONS, 0.0)
    for name, p in zip(EMOTION_CLASSES, probs):
        out[name.lower()] = float(p)
    return out


class Session:
    """One browser connection = one cascade state (ring buffer, gate, lip stage)."""

    def __init__(self, cascade: ThreatCascade, always_lip: bool):
        self.cas, self.always_lip = cascade, always_lip
        self.t0 = time.monotonic()
        self.last_probs = None
        self.last_word = None       # (lip dict, expires_at)

    def step(self, frame_bgr):
        cas, t = self.cas, time.monotonic() - self.t0
        r = cas.process(frame_bgr, t)
        if self.always_lip and not cas._busy() and (cas._next_lip_t is None or t >= cas._next_lip_t):
            # Dashboard rule: lip reading is never switched off by the face emotion.
            cas._launch(final=False)
            cas._next_lip_t = t + cas.cfg.lip_interval

        h, w = frame_bgr.shape[:2]
        if r.probs is not None:
            self.last_probs = r.probs
        face = None
        if r.box is not None and self.last_probs is not None:
            face = {"emotions": to_emotions(self.last_probs), "box": norm_box(r.box, w, h)}
        elif r.box is None:
            self.last_probs = None

        faces = [{"box": norm_box(box, w, h), "emotion": label.lower() if label else None, "confidence": float(prob)}
                 for box, label, prob in r.faces]

        for word in r.words:
            line = f"[{word.t0:5.1f}-{word.t1:5.1f}s] {word.status:9s} {word.word} ({word.translation}) p={word.posterior:.2f} {word.reason}"
            print(line, flush=True)
            if word.status == "rejected" or not word.word:
                continue
            if word.status == "uncertain" and not args.show_uncertain:
                continue
            lip = {"word": word.word, "translation": word.translation or None, "confidence": float(word.posterior),
                   "amplitude": float(word.info.get("amplitude", 0.5)), "box": None}
            self.last_word = (lip, t + WORD_HOLD_SECONDS)

        lip = None
        if self.last_word and t < self.last_word[1]:
            lip = self.last_word[0]
        return {"timestamp": int(time.time() * 1000), "face": face, "faces": faces, "lip": lip}


@app.websocket("/ws/stream")
async def stream(ws: WebSocket):
    await ws.accept()
    print("[server] dashboard connected", flush=True)
    session = Session(ThreatCascade(CascadeConfig.load(args.config, async_lip=True)), not args.gated)
    latest = {"jpeg": None}
    got_frame = asyncio.Event()
    closed = False

    async def receive():
        nonlocal closed
        try:
            while True:
                msg = await ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes"):
                    latest["jpeg"] = msg["bytes"]      # if analysis is behind, older frames are dropped
                    got_frame.set()
        except WebSocketDisconnect:
            pass
        closed = True
        got_frame.set()

    async def analyse():
        loop = asyncio.get_running_loop()
        while True:
            await got_frame.wait()
            got_frame.clear()
            if closed:
                return
            jpeg, latest["jpeg"] = latest["jpeg"], None
            if jpeg is None:
                continue
            frame = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                continue
            result = await loop.run_in_executor(None, session.step, frame)
            try:
                await ws.send_text(json.dumps(result, ensure_ascii=False))
            except Exception:
                return

    await asyncio.gather(receive(), analyse())
    session.cas.close()
    print("[server] dashboard disconnected", flush=True)


@app.get("/health")
def health():
    return {"ok": True}


def main():
    global args
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--config", default=None, help="gate_config.json from calibrate_gate.py")
    ap.add_argument("--gated", action="store_true", help="only lip-read while the emotion gate is open (run_video.py behaviour)")
    ap.add_argument("--show_uncertain", action="store_true", help="also send words below lip_min_post")
    args = ap.parse_args()
    os.chdir(os.path.dirname(os.path.abspath(__file__)))     # model paths in config.py are relative to this folder
    print("[server] loading models once to check they work ...", flush=True)
    ThreatCascade(CascadeConfig.load(args.config)).close()
    print(f"[server] ready: ws://{args.host}:{args.port}/ws/stream", flush=True)
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
