"""Mel-Band RoFormer lead-vocal separation for Relay Music Studio.

Runs in its own venv (<data_dir>/voice_engine/separator/venv) so the Seed-VC
venv and ComfyUI stay untouched.
Weights: KimberleyJSN/melbandroformer (MIT). Model code: ZFTurbo MSST (MIT).

Usage: python run.py <mix.wav> <vocals.wav>
Writes 44.1 kHz stereo float vocals with the same frame count as the input.
"""
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import config  # noqa: E402  (stdlib-only module of this repository)

MODEL = Path(os.environ.get("RELAY_SEPARATOR_MODEL")
             or config.DATA / "voice_engine" / "separator" / "models" / "MelBandRoformer.ckpt")
CONFIG = HERE / "config_vocals_mel_band_roformer_kj.yaml"
RATE = 44100


def load_model(torch, yaml):
    sys.path.insert(0, str(HERE))
    from roformer.mel_band_roformer import MelBandRoformer

    config = yaml.load(CONFIG.read_text(encoding="utf-8"), Loader=yaml.FullLoader)
    model = MelBandRoformer(**config["model"])
    state = torch.load(MODEL, map_location="cpu", weights_only=True)
    model.load_state_dict(state.get("state_dict", state) if isinstance(state, dict) else state)
    return model.eval().cuda(), config["inference"]


def demix(mix, model, chunk, overlap, torch):
    step = chunk // overlap
    fade = chunk // 10
    border = chunk - step
    length = mix.shape[1]
    padded = length > 2 * border
    if padded:
        mix = torch.nn.functional.pad(mix.unsqueeze(0), (border, border), mode="reflect")[0]
    window = torch.ones(chunk)
    window[:fade] = torch.linspace(0, 1, fade)
    window[-fade:] = torch.linspace(1, 0, fade)
    window = window.cuda()
    mix = mix.cuda()
    total = mix.shape[1]
    result = torch.zeros_like(mix)
    counter = torch.zeros_like(mix)
    start = 0
    while start < total:
        part = mix[:, start:start + chunk]
        size = part.shape[-1]
        if size < chunk:
            mode = "reflect" if size > chunk // 2 + 1 else "constant"
            part = torch.nn.functional.pad(part.unsqueeze(0), (0, chunk - size), mode=mode)[0]
        with torch.autocast("cuda", dtype=torch.float16):
            estimate = model(part.unsqueeze(0))[0].float()
        weight = window.clone()
        if start == 0:
            weight[:fade] = 1
        elif start + chunk >= total:
            weight[-fade:] = 1
        result[:, start:start + size] += estimate[:, :size] * weight[:size]
        counter[:, start:start + size] += weight[:size]
        start += step
    vocals = (result / counter.clamp_min(1e-8)).nan_to_num()
    if padded:
        vocals = vocals[:, border:-border]
    return vocals.cpu()


def main(source, target):
    import numpy as np
    import soundfile as sf
    import soxr
    import torch
    import yaml

    if not torch.cuda.is_available():
        raise RuntimeError("CUDA GPU is required for RoFormer separation")
    began = time.perf_counter()
    samples, rate = sf.read(source, dtype="float32", always_2d=True)
    if samples.shape[1] == 1:
        samples = np.repeat(samples, 2, axis=1)
    samples = samples[:, :2]
    if rate != RATE:
        samples = soxr.resample(samples, rate, RATE, quality="HQ").astype(np.float32)
    with torch.inference_mode():
        model, inference = load_model(torch, yaml)
        vocals = demix(torch.from_numpy(samples.T.copy()), model, int(inference.get("chunk_size", 352800)),
                       int(inference.get("num_overlap", 2)), torch)
        peak = torch.cuda.max_memory_allocated() / 2**30
    if not torch.isfinite(vocals).all():
        raise RuntimeError("RoFormer produced non-finite audio")
    target = Path(target)
    temporary = target.with_suffix(".tmp")
    sf.write(temporary, vocals.T.numpy(), RATE, format="WAV", subtype="FLOAT")
    temporary.replace(target)
    print(f"RoFormer vocals {samples.shape[0] / RATE:.1f}s in {time.perf_counter() - began:.1f}s; "
          f"peak CUDA {peak:.2f} GiB", flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: run.py <mix.wav> <vocals.wav>")
    main(Path(sys.argv[1]), Path(sys.argv[2]))
