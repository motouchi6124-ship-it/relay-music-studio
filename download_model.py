from concurrent.futures import ThreadPoolExecutor, as_completed
from hashlib import file_digest
from pathlib import Path

import config
import shutil
import subprocess


DATA = config.DATA
TARGET = DATA / "models" / "checkpoints" / "yue2_3b_bf16.safetensors"
CHUNKS = DATA / "model_download"
SIZE = 7_799_983_228
CHUNK_SIZE = 64 * 1024 * 1024
PREFIX = TARGET.with_name(TARGET.name + ".partial")
SHA256 = "33765adbf9813c9a50318218760b2fd819a319862460a04884607581961c6fee"
URL = (
    "https://huggingface.co/Comfy-Org/YuE2/resolve/2f76ca75e6ee094169de899cc7fc99d6887e2196/"
    "checkpoints/yue2_3b_bf16.safetensors"
)


def verify(path):
    with path.open("rb") as model:
        return path.stat().st_size == SIZE and file_digest(model, "sha256").hexdigest() == SHA256


def reusable_prefix():
    first_chunk = CHUNKS / "00000000000.bin"
    if not PREFIX.is_file() or not first_chunk.is_file() or PREFIX.stat().st_size < CHUNK_SIZE:
        return 0
    with PREFIX.open("rb") as source, first_chunk.open("rb") as expected:
        if source.read(CHUNK_SIZE) != expected.read():
            return 0
    return min(PREFIX.stat().st_size, SIZE) // CHUNK_SIZE * CHUNK_SIZE


def fetch_chunk(start):
    count = min(CHUNK_SIZE, SIZE - start)
    path = CHUNKS / f"{start:011}.bin"
    if path.is_file() and path.stat().st_size == count:
        return path
    partial = path.with_suffix(".part")
    result = subprocess.run(
        ["curl.exe", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
         "--retry-delay", "2", "--connect-timeout", "15", "--max-time", "120",
         "--max-filesize", str(count), "--range", f"{start}-{start + count - 1}",
         "--output", str(partial), "--write-out", "%{http_code}", "--", URL],
        capture_output=True, text=True,
    )
    if result.returncode or result.stdout != "206" or not partial.is_file() or partial.stat().st_size != count:
        raise RuntimeError(f"Download failed at byte {start}: {result.stderr.strip() or result.stdout}")
    partial.replace(path)
    return path


def main():
    if TARGET.is_file():
        if not verify(TARGET):
            raise RuntimeError("Existing YuE2 file failed verification.")
        print(TARGET, flush=True)
        return
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    CHUNKS.mkdir(parents=True, exist_ok=True)
    prefix = reusable_prefix()
    downloaded = prefix
    print(f"{downloaded / 1e9:.2f} / {SIZE / 1e9:.2f} GB", flush=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = [pool.submit(fetch_chunk, offset) for offset in range(prefix, SIZE, CHUNK_SIZE)]
        paths = []
        for task in as_completed(tasks):
            path = task.result()
            paths.append(path)
            downloaded += path.stat().st_size
            print(f"{downloaded / 1e9:.2f} / {SIZE / 1e9:.2f} GB", flush=True)
    assembled = TARGET.with_suffix(".assembling")
    with assembled.open("wb") as output:
        if prefix:
            with PREFIX.open("rb") as source:
                remaining = prefix
                while remaining:
                    block = source.read(min(remaining, 4 * 1024 * 1024))
                    if not block:
                        raise RuntimeError("The partial checkpoint ended before its recorded size.")
                    output.write(block)
                    remaining -= len(block)
        for path in sorted(paths):
            with path.open("rb") as chunk:
                shutil.copyfileobj(chunk, output, 4 * 1024 * 1024)
    if not verify(assembled):
        raise RuntimeError("YuE2 SHA256 verification failed. The model was not installed.")
    if not TARGET.is_file():
        assembled.replace(TARGET)
    else:
        if not verify(TARGET):
            raise RuntimeError("An existing YuE2 checkpoint failed verification.")
        assembled.unlink()
    for path in CHUNKS.iterdir():
        if path.is_file() and path.stem.isdigit() and path.suffix in {".bin", ".part"}:
            path.unlink()
    if prefix:
        PREFIX.unlink()
    print(f"SHA256 verified: {TARGET}", flush=True)


if __name__ == "__main__":
    main()
