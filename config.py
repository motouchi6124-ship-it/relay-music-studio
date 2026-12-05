"""Central configuration for Relay Music Studio.

Every machine-specific path can be set with an environment variable or in a
``config.json`` next to this file (copy ``config.example.json``). Environment
variables win over ``config.json``. Defaults are Windows-first and keep all
data inside the repository folder (``.relay_music``, git-ignored).
"""
import json
import os
from pathlib import Path

APP = Path(__file__).resolve().parent


def _load():
    path = Path(os.environ.get("RELAY_CONFIG") or APP / "config.json")
    if path.is_file():
        try:
            value = json.loads(path.read_text(encoding="utf-8-sig"))
            return value if isinstance(value, dict) else {}
        except (OSError, ValueError):
            return {}
    return {}


_CONFIG = _load()


def _value(env, key, default=None):
    value = os.environ.get(env)
    if value not in (None, ""):
        return value
    value = _CONFIG.get(key)
    return default if value in (None, "") else value


def _path(env, key, default=None):
    value = _value(env, key)
    if value is None:
        return default
    path = Path(os.path.expandvars(os.path.expanduser(str(value))))
    return path if path.is_absolute() else (APP / path).resolve()


# All generated songs, previews, voice profiles and downloaded weights live here.
DATA = _path("RELAY_DATA_DIR", "data_dir", APP / ".relay_music")
# ComfyUI folder (the one that contains main.py), e.g. C:\ComfyUI_windows_portable\ComfyUI.
# When unset, the studio looks for ComfyUI_windows_portable\ComfyUI inside and next to this folder.
COMFY_PATH = _path("RELAY_COMFY_PATH", "comfy_path")
# Optional Seed-VC install (GPL-3.0, not bundled). Expected layout:
#   <seed_vc_dir>\seed-vc-main\inference.py  and  <seed_vc_dir>\venv\Scripts\python.exe
SEED_VC_DIR = _path("RELAY_SEED_VC_DIR", "seed_vc_dir")
SEED_VC_SOURCE = _path("RELAY_SEED_VC_SOURCE", "seed_vc_source",
                       SEED_VC_DIR / "seed-vc-main" if SEED_VC_DIR else None)
SEED_VC_PYTHON = _path("RELAY_SEED_VC_PYTHON", "seed_vc_python",
                       SEED_VC_DIR / "venv" / "Scripts" / "python.exe" if SEED_VC_DIR else None)
# Python of the separate Mel-Band RoFormer venv.
SEPARATOR_PYTHON = _path("RELAY_SEPARATOR_PYTHON", "separator_python",
                         DATA / "voice_engine" / "separator" / "venv" / "Scripts" / "python.exe")
# Optional .env-style file with OPENAI_API_KEY / OPENAI_MODEL.
OPENAI_ENV = _path("RELAY_OPENAI_ENV", "openai_env", APP / ".env.local")
# Optional image used as the visual identity for thumbnails and the header background.
THUMBNAIL_REFERENCE = _path("RELAY_THUMBNAIL_REFERENCE", "thumbnail_reference")
ARTIST = str(_value("RELAY_ARTIST", "artist_name", "Relay Music Studio"))[:80]
PORT = int(_value("RELAY_STUDIO_PORT", "port", 8780))
