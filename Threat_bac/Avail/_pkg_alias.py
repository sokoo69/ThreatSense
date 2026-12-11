"""Make `import threat_cascade` work no matter what this folder is called (e.g. 'Avail', 'threat_cascade-main').
Entry scripts (run_video.py, calibrate_gate.py, eval_lip_words.py, tests/*) import this before the package."""
import importlib.util
import os
import sys

PKG_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(PKG_DIR))

if "threat_cascade" not in sys.modules and os.path.basename(PKG_DIR) != "threat_cascade":
    _spec = importlib.util.spec_from_file_location(
        "threat_cascade", os.path.join(PKG_DIR, "__init__.py"), submodule_search_locations=[PKG_DIR])
    _mod = importlib.util.module_from_spec(_spec)
    sys.modules["threat_cascade"] = _mod
    _spec.loader.exec_module(_mod)
