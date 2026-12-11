"""Face detection, the *exact* emotion-model preprocessing, and mouth localisation."""
from __future__ import annotations
import os
from dataclasses import dataclass
import cv2
import numpy as np
from PIL import Image


class FaceDetector:
    """Same OpenCV res10 SSD detector the emotion model was trained on."""
    def __init__(self, assets_dir, conf=0.5):
        self.net = cv2.dnn.readNetFromCaffe(os.path.join(assets_dir, "deploy.prototxt"),
                                            os.path.join(assets_dir, "res10_300x300_ssd_iter_140000.caffemodel"))
        self.conf = conf

    def detect_all(self, frame, max_faces=5):
        """All faces above the confidence threshold, most confident first: [(x1, y1, x2, y2), ...]."""
        h0, w0 = frame.shape[:2]
        blob = cv2.dnn.blobFromImage(cv2.resize(frame, (300, 300)), 1.0, (300, 300), (104.0, 177.0, 123.0))
        self.net.setInput(blob)
        det = self.net.forward()
        found = []
        for i in range(det.shape[2]):
            c = float(det[0, 0, i, 2])
            if c < self.conf:
                continue
            x1, y1, x2, y2 = (int(v) for v in det[0, 0, i, 3:7] * [w0, h0, w0, h0])
            x1, y1, x2, y2 = max(0, x1), max(0, y1), min(w0, x2), min(h0, y2)
            if x2 - x1 >= 20 and y2 - y1 >= 20:
                found.append((c, (x1, y1, x2, y2)))
        found.sort(key=lambda f: -f[0])
        return [b for _, b in found[:max_faces]]

    def detect(self, frame):
        """Most confident face or None (training fell back to a centre-crop; at inference "no face" is the honest answer)."""
        faces = self.detect_all(frame, 1)
        return faces[0] if faces else None


def emotion_input(frame, raw_box, margin=0.30, size=96):
    """Replicates the notebook: margin-padded face crop -> grayscale -> 96x96 -> /255.
    Resize uses NEAREST because Keras flow_from_directory (interpolation default) did at training time."""
    h0, w0 = frame.shape[:2]
    x1, y1, x2, y2 = raw_box
    pw, ph = int((x2 - x1) * margin), int((y2 - y1) * margin)
    x1, y1, x2, y2 = max(0, x1 - pw), max(0, y1 - ph), min(w0, x2 + pw), min(h0, y2 + ph)
    crop = frame[y1:y2, x1:x2]
    if crop.size == 0:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    img = Image.fromarray(gray).resize((size, size), Image.NEAREST)
    return (np.asarray(img, dtype=np.float32) / 255.0)[None, ..., None]


@dataclass
class RingItem:
    t: float
    crop: np.ndarray | None      # 256x256 BGR face-centred crop (None = no face this frame)
    rect: tuple | None           # face rect inside crop (x, y, w, h)
    side: float = 1.0            # source pixels covered by the crop side (for real mouth-size checks)
    loc: dict | None = None      # cached landmark result (computed once, only while the gate is open)
    loc_done: bool = False


def make_ring_item(frame, raw_box, t, out=256, expand=1.5):
    x1, y1, x2, y2 = raw_box
    cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
    side = max(x2 - x1, y2 - y1) * expand
    X0, Y0 = cx - side / 2.0, cy - side / 2.0
    s = out / side
    M = np.array([[s, 0, -X0 * s], [0, s, -Y0 * s]], dtype=np.float32)
    crop = cv2.warpAffine(frame, M, (out, out), flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
    rect = (int((x1 - X0) * s), int((y1 - Y0) * s), int((x2 - x1) * s), int((y2 - y1) * s))
    return RingItem(t, crop, rect, side)


class MouthLocator:
    """68-point LBF landmarks from OpenCV (no MediaPipe/protobuf clash with TensorFlow).
    Used ONLY to measure speech activity (lip aperture), head yaw and mouth size - not to crop the model input."""
    def __init__(self, assets_dir=None):
        self.fm = None
        path = os.path.join(assets_dir, "lbfmodel.yaml") if assets_dir else None
        if path and os.path.exists(path) and hasattr(cv2, "face"):
            self.fm = cv2.face.createFacemarkLBF()
            self.fm.loadModel(path)

    def locate(self, crop, rect):
        x, y, w, h = rect
        if self.fm is not None:
            gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
            ok, lm = self.fm.fit(gray, np.array([[x, y, w, h]], dtype=np.int32))
            if ok:
                p = lm[0][0]
                outer = p[48:60]
                yaw = abs((p[30, 0] - p[0, 0]) / (p[16, 0] - p[0, 0] + 1e-6) - 0.5)
                width = float(abs(p[54, 0] - p[48, 0])) + 1e-6
                gap = np.mean([p[67, 1] - p[61, 1], p[66, 1] - p[62, 1], p[65, 1] - p[63, 1]])
                return dict(cx=float(outer[:, 0].mean()), cy=float(outer[:, 1].mean()), w=width,
                            yaw=float(yaw), aperture=float(gap / width))
        return None            # no landmark model -> no speech-activity signal -> lip stage stays off


class HaarMouthBox:
    """Reproduces the training-time mouth crop: Haar frontal-face box -> fixed fractions of it (see config.CROP_RECIPES).
    Training ran Haar once per speaker on the full 1280x720 frame; here it runs on our face-centred crop and the
    median over a few frames of the word is used, which plays the same 'static box' role."""
    def __init__(self, recipe="80spk"):
        from .config import CROP_RECIPES
        self.cc = cv2.CascadeClassifier(cv2.data.haarcascades + "haarcascade_frontalface_default.xml")
        self.fr = CROP_RECIPES[recipe]

    def face_box(self, crop, rect):
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        ms = max(20, int(0.5 * min(rect[2], rect[3])))
        faces = self.cc.detectMultiScale(gray, scaleFactor=1.1, minNeighbors=4, minSize=(ms, ms))
        return None if len(faces) == 0 else max(faces, key=lambda b: b[2] * b[3])

    def mouth_box(self, face, shape):
        fx, fy, fw, fh = [float(v) for v in face]
        x0, x1, y0, y1 = self.fr
        H, W = shape[:2]
        return (max(0, int(fx + x0 * fw)), max(0, int(fy + y0 * fh)), min(W, int(fx + x1 * fw)), min(H, int(fy + y1 * fh)))
