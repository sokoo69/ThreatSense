"""Loads both trained networks into ONE modern Keras/TensorFlow environment (no retraining)."""
from __future__ import annotations
import json, os, shutil, tempfile
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "2")
import h5py
import keras
from keras import layers as L


def check_class_order(model_path: str, expected):
    """Fail loudly if the model's class order differs from EMOTION_CLASSES (a silent mix-up would swap Angry/Fear...)."""
    f = os.path.join(os.path.dirname(os.path.abspath(model_path)), "class_labels.json")
    if os.path.exists(f):
        with open(f, encoding="utf-8") as fh:
            labels = json.load(fh)
        if list(labels) != list(expected):
            raise ValueError(f"class order mismatch: model={labels} vs code={list(expected)}")


def load_emotion_model(path: str):
    if path.lower().endswith(".zip"):          # Keras only opens ".keras" names
        tmp = os.path.join(tempfile.gettempdir(), "emotion_model_tmp.keras")
        shutil.copy(path, tmp)
        path = tmp
    return keras.models.load_model(path, compile=False)   # focal loss not needed for inference


def build_lip_architecture(frames=45, h=50, w=100):
    """Exact architecture recovered from the model_config stored in lipbengal_model.keras."""
    return keras.Sequential([
        L.Input((frames, h, w, 1)),
        L.Conv3D(64, 3, padding="same", name="conv3d"), L.Activation("relu"), L.MaxPool3D((1, 2, 2)),
        L.Conv3D(128, 3, padding="same", name="conv3d_1"), L.Activation("relu"), L.MaxPool3D((1, 2, 2)),
        L.Conv3D(75, 3, padding="same", name="conv3d_2"), L.Activation("relu"), L.MaxPool3D((1, 2, 2)),
        L.TimeDistributed(L.Flatten()),
        L.Dense(256, activation="relu", name="dense"), L.Dropout(0.3),
        L.Bidirectional(L.LSTM(128, return_sequences=True), name="bidirectional"), L.Dropout(0.3),
        L.Bidirectional(L.LSTM(128, return_sequences=True), name="bidirectional_1"), L.Dropout(0.3),
        L.Dense(75, name="dense_1"), L.Activation("softmax"),
    ])


def load_lip_model(path: str, frames=45, h=50, w=100):
    """The file was written by Keras 2.10 (mixed-float16) and cannot be deserialised by Keras 3,
    so we rebuild the graph and inject the trained weights layer-by-layer by name.
    Works with lipbengal_model.keras *and* latest/checkpoint .weights.h5."""
    model = build_lip_architecture(frames, h, w)
    with h5py.File(path, "r") as f:
        root = f["model_weights"] if "model_weights" in f else f

        def grab(name):
            out = {}
            root[name].visititems(lambda n, o: out.__setitem__(n, o[()]) if isinstance(o, h5py.Dataset) else None)
            return out

        for lyr in model.layers:
            if isinstance(lyr, (L.Conv3D, L.Dense)):
                d = grab(lyr.name)
                k = next(x for x in d if x.endswith("kernel:0")); b = next(x for x in d if x.endswith("bias:0"))
                lyr.set_weights([d[k], d[b]])
            elif isinstance(lyr, L.Bidirectional):
                d, ws = grab(lyr.name), []
                for direction in ("forward", "backward"):
                    for part in ("kernel", "recurrent_kernel", "bias"):
                        ws.append(d[next(x for x in d if direction in x and x.endswith(f"/{part}:0"))])
                lyr.set_weights(ws)
    return model


def load_vocab(path):
    """vocab.json = list mapping model-output index -> symbol (e.g. list(char_to_num.get_vocabulary()))."""
    if not path or not os.path.exists(path):
        return None
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def load_lexicon(path):
    """[{word, translation, variants:[spellings as the model's alphabet sees them]}] - built from annotation_data.xlsx."""
    with open(path, encoding="utf-8") as f:
        return json.load(f)
