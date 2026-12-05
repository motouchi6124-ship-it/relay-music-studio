"""Resumable, SHA256-verified download of the ACE-Step 1.5 XL files for ComfyUI.

Files land only under <data_dir>/models/ (see config.py). Chunks are kept on disk, so an
interrupted run continues where it stopped. Model weights: MIT (ACE-Step 1.5).
"""
from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import file_digest
from pathlib import Path
import shutil
import subprocess
import sys

import config

DATA = config.DATA
MODELS = DATA / "models"
CHUNK_ROOT = DATA / "model_download" / "ace15"
CHUNK_SIZE = 64 * 1024 * 1024
REVISION = "371bb1680f8c88d8c1083f6ffb6330d3d55bff76"
BASE = f"https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files/resolve/{REVISION}/split_files/"
FILES = [
    ("diffusion_models", "acestep_v1.5_xl_turbo_bf16.safetensors", 9974719892,
     "86a1afb0a1f711f0e3304ff65d874df3ae6783db683dcf982513fb9b6d14ae71"),
    ("diffusion_models", "acestep_v1.5_xl_sft_bf16.safetensors", 9974719930,
     "3c05ae268353b3540fb1fd7db4fd77ffbda9802ec641b624e15648e030ecf3ce"),
    ("text_encoders", "qwen_0.6b_ace15.safetensors", 1191588248,
     "fd4590c82153b8ddb67e15a2e7aaa8afa8b83a858c8a9b82a4831063156aa7a7"),
    ("text_encoders", "qwen_4b_ace15.safetensors", 8379154232,
     "ffe5ffb855086c2ab55e467e9859fb01894781020a0376484dd19de166b79873"),
    ("vae", "ace_1.5_vae.safetensors", 337431732,
     "6de92e3a862acd287e08b024ac90f0783a8635451b728721a33ff03565bcb2bb"),
]


def verify(path, size, sha):
    if not path.is_file() or path.stat().st_size != size:
        return False
    with path.open("rb") as handle:
        return file_digest(handle, "sha256").hexdigest() == sha


def fetch_chunk(url, chunks, size, start):
    count = min(CHUNK_SIZE, size - start)
    path = chunks / f"{start:012}.bin"
    if path.is_file() and path.stat().st_size == count:
        return path
    partial = path.with_suffix(".part")
    for _ in range(4):
        result = subprocess.run(
            ["curl.exe", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
             "--retry-delay", "2", "--connect-timeout", "15", "--max-time", "180",
             "--range", f"{start}-{start + count - 1}", "--output", str(partial),
             "--write-out", "%{http_code}", "--", url],
            capture_output=True, text=True,
        )
        if not result.returncode and result.stdout == "206" and partial.is_file() and partial.stat().st_size == count:
            partial.replace(path)
            return path
    raise RuntimeError(f"Download failed at byte {start}: {result.stderr.strip() or result.stdout}")


def install(folder, name, size, sha):
    target = MODELS / folder / name
    if verify(target, size, sha):
        print(f"OK (already verified) {target}", flush=True)
        return
    if target.exists():
        raise RuntimeError(f"Existing file failed verification, not overwritten: {target}")
    target.parent.mkdir(parents=True, exist_ok=True)
    chunks = CHUNK_ROOT / name
    chunks.mkdir(parents=True, exist_ok=True)
    url = BASE + folder + "/" + name
    done = 0
    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = [pool.submit(fetch_chunk, url, chunks, size, offset) for offset in range(0, size, CHUNK_SIZE)]
        for task in as_completed(tasks):
            done += task.result().stat().st_size
            print(f"{name}: {done / 1e9:.2f} / {size / 1e9:.2f} GB", flush=True)
    assembled = target.with_name(target.name + ".assembling")
    with assembled.open("wb") as output:
        for path in sorted(chunks.glob("*.bin")):
            with path.open("rb") as chunk:
                shutil.copyfileobj(chunk, output, 8 * 1024 * 1024)
    if not verify(assembled, size, sha):
        assembled.unlink()
        raise RuntimeError(f"SHA256/size verification failed: {name}")
    assembled.replace(target)
    shutil.rmtree(chunks)
    print(f"SHA256 verified: {target}", flush=True)


def main():
    for entry in FILES:
        install(*entry)
    print("ACE-Step 1.5 XL files ready", flush=True)


if __name__ == "__main__":
    sys.exit(main())
