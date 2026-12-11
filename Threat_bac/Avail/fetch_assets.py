"""One-time download of the two OpenCV helper models (same detector your FER notebook used)."""
import os, urllib.request
BASE = {
    "deploy.prototxt": "https://raw.githubusercontent.com/opencv/opencv/master/samples/dnn/face_detector/deploy.prototxt",
    "res10_300x300_ssd_iter_140000.caffemodel": "https://raw.githubusercontent.com/opencv/opencv_3rdparty/dnn_samples_face_detector_20170830/res10_300x300_ssd_iter_140000.caffemodel",
    "lbfmodel.yaml": "https://raw.githubusercontent.com/kurnianggoro/GSOC2017/master/data/lbfmodel.yaml",
}
os.makedirs("assets", exist_ok=True)
for name, url in BASE.items():
    dst = os.path.join("assets", name)
    if not os.path.exists(dst):
        print("downloading", name); urllib.request.urlretrieve(url, dst)
print("assets ready")
