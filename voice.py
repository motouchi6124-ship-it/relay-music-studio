from argparse import ArgumentParser, Namespace
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

import config


VOICE_DATA = config.DATA / "voice_engine"
MODELS = VOICE_DATA / "models"
DEMUCS = MODELS / "hdemucs_high_trained.pt"
SEED_MODEL = MODELS / "seed" / "DiT_seed_v2_uvit_whisper_base_f0_44k_bigvgan_pruned_ft_ema_v2.pth"
SEED_CONFIG = MODELS / "seed" / "config_dit_mel_seed_uvit_whisper_base_f0_44k.yml"
VOCODER = MODELS / "vocoder"
RMVPE = MODELS / "rmvpe" / "rmvpe.pt"
RATE = 44100
# Mel-Band RoFormer (KimberleyJSN, MIT) runs in its own venv; hdemucs stays as the fallback.
SEPARATOR_DATA = VOICE_DATA / "separator"
SEPARATOR_PYTHON = config.SEPARATOR_PYTHON
SEPARATOR_MODEL = SEPARATOR_DATA / "models" / "MelBandRoformer.ckpt"
SEPARATOR_SCRIPT = Path(__file__).resolve().parent / "separator" / "run.py"
ROFORMER = "Mel-Band RoFormer (KimberleyJSN/melbandroformer, MIT)"
HDEMUCS = "torchaudio HDemucs high (fallback)"
# Optional overrides for the Seed-VC settings below (JSON object with the same keys).
CONVERSION_DEFAULTS = VOICE_DATA / "conversion-defaults.json"


def conversion_defaults():
    defaults = {"fp16_diffusion": False, "diffusion_steps": 30, "inference_cfg_rate": .7,
                "max_source_chunk_seconds": 12.5, "combined_context_budget_seconds": 29.0}
    if CONVERSION_DEFAULTS.is_file():
        defaults.update(json.loads(CONVERSION_DEFAULTS.read_text(encoding="utf-8")))
    return defaults


def seed_install():
    """Optional external Seed-VC (GPL-3.0). Not bundled; configure it in config.py / config.json."""
    return config.SEED_VC_SOURCE, config.SEED_VC_PYTHON


def whisper_snapshot(source):
    snapshots = source / "checkpoints" / "hf_cache" / "models--openai--whisper-small" / "snapshots"
    return next((folder for folder in sorted(snapshots.glob("*"))
                 if all((folder / name).is_file() for name in (
                     "config.json", "model.safetensors", "preprocessor_config.json"))), None)


def voice_ready():
    source, python = seed_install()
    if source is None or python is None:
        return False
    paths = [python, source / "inference.py", source / "campplus_cn_common.bin", DEMUCS,
             SEED_MODEL, SEED_CONFIG, RMVPE, VOCODER / "config.json", VOCODER / "bigvgan_generator.pt"]
    return all(path.is_file() for path in paths) and whisper_snapshot(source) is not None


def run_voice_worker(operation, *paths):
    if not voice_ready():
        raise RuntimeError("로컬 보컬 변환 모델을 준비하는 중이에요.")
    _, python = seed_install()
    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    env.update(HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1",
               NUMBA_CACHE_DIR=str(VOICE_DATA / "numba_cache"))
    with (VOICE_DATA / "voice.log").open("ab") as log:
        result = subprocess.run(
            [str(python), "-X", "utf8", "-B", "-u", str(Path(__file__).resolve()), operation,
             *map(str, paths)],
            cwd=VOICE_DATA, env=env, stdout=log, stderr=subprocess.STDOUT, timeout=1800,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    return result.returncode == 0 and paths[-1].is_file()


def separator_note(output):
    return output.with_name(output.name + ".separator")


def run_conversion(song, reference, cached_reference, output):
    note = separator_note(output)
    note.unlink(missing_ok=True)
    if not run_voice_worker("convert", song, reference, cached_reference, output):
        note.unlink(missing_ok=True)
        raise RuntimeError("기준 음색을 적용하지 못했어요.")
    try:
        return note.read_text(encoding="utf-8").strip() or None
    except OSError:
        return None
    finally:
        note.unlink(missing_ok=True)


def run_reference(source, output, *, uploaded=False):
    if not run_voice_worker("import" if uploaded else "extract", source, output):
        if uploaded:
            raise ValueError("목소리가 담긴 1~30초 WAV 파일을 골라 주세요.")
        raise RuntimeError("샘플에서 사용할 보컬을 분리하지 못했어요. 다른 후보를 만들어 주세요.")


def windows(length, size, overlap):
    for start in range(0, length, size - overlap):
        end = min(start + size, length)
        yield start, end
        if end == length:
            break


def weights(start, end, length, overlap, np):
    fade = np.ones(end - start, dtype=np.float32)
    if start:
        fade[:overlap] = np.linspace(0, 1, overlap, dtype=np.float32)
    if end < length:
        fade[-overlap:] = np.linspace(1, 0, overlap, dtype=np.float32)
    return fade


def load_mix(path, torch, torchaudio, sf):
    samples, rate = sf.read(path, dtype="float32", always_2d=True)
    mix = torch.from_numpy(samples.T.copy())
    if mix.size(0) == 1:
        mix = mix.repeat(2, 1)
    return torchaudio.functional.resample(mix[:2], rate, RATE), rate, len(samples)


def isolate_voice(mix, model, torch, np):
    length = mix.size(1)
    center = mix.mean(0)
    mean = center.mean()
    deviation = center.std().clamp_min(1e-5)
    voice = torch.zeros_like(mix)
    overlap = RATE
    for start, end in windows(length, 8 * RATE, overlap):
        chunk = (mix[:, start:end] - mean) / deviation
        estimated = model(chunk.unsqueeze(0).cuda())[0, -1].cpu() * deviation
        fade = torch.from_numpy(weights(start, end, length, overlap, np))
        voice[:, start:end] += estimated * fade
    return voice


def reference_clip(vocals, np):
    mono = vocals.mean(0).numpy()
    if not np.isfinite(mono).all():
        raise ValueError("보컬 파일의 오디오를 읽을 수 없어요.")
    hop = RATE // 5
    block_count = len(mono) // hop
    count = min(50, block_count)
    if count < 5:
        raise ValueError("기준 보컬이 너무 짧아요.")
    energy = np.square(mono[:block_count * hop].reshape(-1, hop)).mean(1)
    start = int(np.argmax(np.convolve(energy, np.ones(count), mode="valid"))) * hop
    clip = mono[start:start + count * hop]
    peak = np.abs(clip).max()
    if peak < .007:
        raise ValueError("기준 곡에서 사용할 보컬을 찾지 못했어요.")
    return clip * (.85 / peak)


def roformer_ready():
    return SEPARATOR_PYTHON.is_file() and SEPARATOR_MODEL.is_file() and SEPARATOR_SCRIPT.is_file()


def roformer_voice(mix, torch, sf):
    """Separate the lead vocal with Mel-Band RoFormer in its own venv; None on any failure."""
    if os.environ.get("RELAY_SEPARATOR", "roformer") != "roformer" or not roformer_ready():
        return None
    with TemporaryDirectory(dir=VOICE_DATA) as scratch:
        source = Path(scratch) / "mix.wav"
        target = Path(scratch) / "vocals.wav"
        sf.write(source, mix.T.numpy(), RATE, format="WAV", subtype="FLOAT")
        env = os.environ.copy()
        env.pop("OPENAI_API_KEY", None)
        for name in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV"):
            env.pop(name, None)
        try:
            result = subprocess.run(
                [str(SEPARATOR_PYTHON), "-X", "utf8", "-B", "-u", str(SEPARATOR_SCRIPT), str(source), str(target)],
                cwd=SEPARATOR_DATA, env=env, stdout=sys.stdout, stderr=subprocess.STDOUT, timeout=900,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if result.returncode or not target.is_file():
                raise RuntimeError(f"exit {result.returncode}")
            vocals, rate = sf.read(target, dtype="float32", always_2d=True)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            print(f"RoFormer separation failed ({error}); falling back to hdemucs", flush=True)
            return None
    voice = torch.from_numpy(vocals.T.copy())
    if rate != RATE or voice.size(0) != mix.size(0) or abs(voice.size(1) - mix.size(1)) > RATE // 10:
        print("RoFormer output shape mismatch; falling back to hdemucs", flush=True)
        return None
    voice = voice[:, :mix.size(1)]
    return torch.nn.functional.pad(voice, (0, mix.size(1) - voice.size(1)))


class VocalSeparator:
    """RoFormer first, hdemucs (loaded only when needed) as the fallback."""

    def __init__(self, torch, torchaudio, np, sf):
        self.torch, self.torchaudio, self.np, self.sf = torch, torchaudio, np, sf
        self.hdemucs = None
        self.used = set()

    def __call__(self, mix):
        voice = roformer_voice(mix, self.torch, self.sf)
        if voice is not None:
            self.used.add(ROFORMER)
            print("Separator: Mel-Band RoFormer", flush=True)
            return voice
        if self.hdemucs is None:
            self.hdemucs = load_separator(self.torch, self.torchaudio)
        self.used.add(HDEMUCS)
        print("Separator: hdemucs", flush=True)
        return isolate_voice(mix, self.hdemucs, self.torch, self.np)

    def release(self):
        self.hdemucs = None
        if self.torch.cuda.is_available():
            self.torch.cuda.empty_cache()

    def label(self):
        return " + ".join(sorted(self.used))


def load_separator(torch, torchaudio):
    if not torch.cuda.is_available():
        raise RuntimeError("보컬 분리에 사용할 CUDA GPU를 찾지 못했어요.")
    model = torchaudio.models.hdemucs_high(sources=["drums", "bass", "other", "vocals"])
    model.load_state_dict(torch.load(DEMUCS, map_location="cpu", weights_only=True))
    return model.eval().cuda()


def write_reference(vocals, output, np, sf):
    clip = reference_clip(vocals, np)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    sf.write(temporary, clip, RATE, format="WAV", subtype="PCM_16")
    temporary.replace(output)


def render_reference(source, output, *, uploaded):
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio

    torch.set_num_threads(6)
    with torch.inference_mode():
        if uploaded:
            with sf.SoundFile(source) as audio:
                if (audio.format not in {"WAV", "WAVEX", "RF64"} or audio.channels not in (1, 2)
                        or not 8000 <= audio.samplerate <= 192000
                        or not audio.samplerate <= audio.frames <= 30 * audio.samplerate):
                    raise ValueError("1~30초의 모노 또는 스테레오 WAV가 필요해요.")
                rate = audio.samplerate
                samples = audio.read(dtype="float32", always_2d=True)
            vocals = torchaudio.functional.resample(torch.from_numpy(samples.T.copy()), rate, RATE)
        else:
            mix, _, _ = load_mix(source, torch, torchaudio, sf)
            vocals = VocalSeparator(torch, torchaudio, np, sf)(mix)
        write_reference(vocals, output, np, sf)


def convert_vocals(source, reference, temp, np, sf, yaml):
    seed, _ = seed_install()
    sys.path.insert(0, str(seed))
    import inference
    settings = conversion_defaults()

    config = yaml.safe_load(SEED_CONFIG.read_text(encoding="utf-8"))
    config["model_params"]["vocoder"]["name"] = str(VOCODER)
    config["model_params"]["speech_tokenizer"]["name"] = str(whisper_snapshot(seed))
    config_path = temp / "seed.yml"
    config_path.write_text(yaml.safe_dump(config), encoding="utf-8")
    local_models = {"rmvpe.pt": RMVPE, "campplus_cn_common.bin": seed / "campplus_cn_common.bin"}
    inference.load_custom_model_from_hf = lambda repo, filename, config_filename=None: str(local_models[filename])
    source_path = temp / "source.wav"
    args = Namespace(source=str(source_path), target=str(reference), output=str(temp),
                     checkpoint=str(SEED_MODEL), config=str(config_path),
                     diffusion_steps=int(settings["diffusion_steps"]),
                     length_adjust=1.0, inference_cfg_rate=float(settings["inference_cfg_rate"]), f0_condition=True,
                     auto_f0_adjust=False, semi_tone_shift=0, fp16=bool(settings["fp16_diffusion"]))
    print("Loading Seed-VC singing models", flush=True)
    loaded = inference.load_models(args)
    print("Seed-VC models loaded", flush=True)
    inference.load_models = lambda settings: loaded

    overlap = RATE // 3
    # The official engine clips references to 25 s and shares a ~30 s context.
    reference_seconds = min(25.0, sf.info(reference).duration)
    chunk_seconds = min(float(settings["max_source_chunk_seconds"]),
                        float(settings["combined_context_budget_seconds"]) - reference_seconds)
    chunk_size = round(RATE * chunk_seconds)
    if chunk_size <= overlap:
        raise ValueError("기준 음성과 보컬 변환 구간의 문맥 길이를 확인해 주세요.")
    print(f"Conversion precision: {'FP16' if args.fp16 else 'FP32'} diffusion; max source {chunk_seconds:.2f}s", flush=True)
    converted = np.zeros(len(source), dtype=np.float32)
    for start, end in windows(len(source), chunk_size, overlap):
        clip = source[start:end]
        if np.abs(clip).max() < .007:
            continue
        sf.write(source_path, clip, RATE, subtype="FLOAT")
        print(f"Converting {start / RATE:.1f}–{end / RATE:.1f}s", flush=True)
        inference.main(args)
        result = temp / f"vc_source_{reference.stem}_{args.length_adjust}_{args.diffusion_steps}_{args.inference_cfg_rate}.wav"
        voice, rate = sf.read(result, dtype="float32")
        if rate != RATE or not np.isfinite(voice).all() or abs(len(voice) - len(clip)) > RATE // 4:
            raise ValueError("변환된 보컬 길이가 원래 보컬과 맞지 않아요.")
        voice = np.pad(voice[:len(clip)], (0, max(0, len(clip) - len(voice))))
        converted[start:end] += voice * weights(start, end, len(source), overlap, np)
    return converted


def render_conversion(song, reference, cached_reference, output):
    import numpy as np
    import soundfile as sf
    import torch
    import torchaudio
    import yaml
    from scipy.ndimage import uniform_filter1d

    torch.set_num_threads(6)
    print("Separating the lead vocal", flush=True)
    with torch.inference_mode():
        separator = VocalSeparator(torch, torchaudio, np, sf)
        mix, sample_rate, frames = load_mix(song, torch, torchaudio, sf)
        vocals = separator(mix)
        if not cached_reference.is_file():
            ref_mix, _, _ = load_mix(reference, torch, torchaudio, sf)
            write_reference(separator(ref_mix), cached_reference, np, sf)
        separator.release()

    mono = vocals.mean(0).numpy()
    envelope = np.sqrt(np.maximum(uniform_filter1d(np.square(mono), size=4096), 0))
    threshold = max(.0015, float(np.percentile(envelope, 90)) * .07)
    gate = np.clip((envelope - threshold * .5) / threshold, 0, 1)
    if np.abs(mono).max() < .007 or not np.any(gate > .5):
        raise ValueError("곡에서 변환할 보컬을 찾지 못했어요.")
    with TemporaryDirectory(dir=VOICE_DATA) as scratch:
        converted = convert_vocals(mono, cached_reference, Path(scratch), np, sf, yaml) * gate

    active = gate > .5
    source_rms = np.sqrt(np.square(mono[active]).mean())
    converted_rms = np.sqrt(np.square(converted[active]).mean())
    if converted_rms < 1e-5:
        raise ValueError("변환된 보컬을 확인하지 못했어요.")
    gain = np.clip(source_rms / converted_rms, .4, 2.5)
    remixed = mix - vocals + torch.from_numpy(converted * gain)
    remixed = torchaudio.functional.resample(remixed, RATE, sample_rate)[:, :frames]
    remixed = torch.nn.functional.pad(remixed, (0, frames - remixed.size(1)))
    remixed /= max(1, float(remixed.abs().max()) / .99)
    temp_output = output.with_suffix(".tmp")
    sf.write(temp_output, remixed.T.numpy(), sample_rate, format="WAV", subtype="PCM_16")
    separator_note(output).write_text(separator.label(), encoding="utf-8")
    temp_output.replace(output)


if __name__ == "__main__":
    parser = ArgumentParser()
    commands = parser.add_subparsers(dest="operation", required=True)
    convert = commands.add_parser("convert")
    for name in ("song", "reference", "cached_reference", "output"):
        convert.add_argument(name, type=Path)
    for operation in ("import", "extract"):
        reference = commands.add_parser(operation)
        reference.add_argument("source", type=Path)
        reference.add_argument("output", type=Path)
    args = parser.parse_args()
    if args.operation == "convert":
        render_conversion(args.song, args.reference, args.cached_reference, args.output)
    else:
        render_reference(args.source, args.output, uploaded=args.operation == "import")
