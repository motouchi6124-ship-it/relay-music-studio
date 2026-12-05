import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import config
from song import CHECKPOINT, ENGINES, build_workflow, engine_of


APP = config.APP
DATA = config.DATA
MODEL = DATA / "models" / "checkpoints" / CHECKPOINT
OUTPUT = DATA / "output"
ENGINE_LOG = DATA / "engine.log"
# --lowvram --cpu-vae stays the YuE2 setting. ACE-Step runs with ComfyUI's default memory
# management: measured on an RTX 5090 32 GB, about 20-24 GB peak and 4-14 s per 60 s song,
# versus 37 s with --lowvram --cpu-vae. On smaller GPUs set RELAY_ACE_FLAGS="--lowvram"
# (or "--lowvram --cpu-vae"); RELAY_YUE2_FLAGS overrides the YuE2 flags the same way.
ENGINE_FLAGS = {"yue2": os.environ.get("RELAY_YUE2_FLAGS", "--lowvram --cpu-vae").split()}
ACE_FLAGS = os.environ.get("RELAY_ACE_FLAGS", "").split()


def engine_files(engine):
    return [DATA / "models" / folder / name for folder, name in ENGINES[engine]["files"]]


def engine_ready(engine):
    return engine in ENGINES and all(path.is_file() for path in engine_files(engine))


def engine_status():
    return {name: {"label": item["label"], "short": item["short"], "ready": engine_ready(name),
                   "score": item["score"], "license": item["model_license"]}
            for name, item in ENGINES.items()}


def find_comfy():
    candidates = [config.COMFY_PATH] if config.COMFY_PATH else []
    candidates.extend(
        folder / "ComfyUI_windows_portable" / "ComfyUI"
        for folder in [APP, *APP.parent.iterdir()]
        if folder.is_dir()
    )
    for path in candidates:
        if (path / "main.py").is_file() and (path / "comfy_extras" / "nodes_yue2.py").is_file():
            return path
    raise RuntimeError("YuE2가 지원되는 ComfyUI 설치를 찾지 못했어요.")


def request_json(base_url, path, payload=None, timeout=5):
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    request = Request(base_url + path, data=data, headers={"Content-Type": "application/json"})
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        detail = error.read(1600).decode("utf-8", errors="replace")
        raise RuntimeError(f"ComfyUI 요청 오류 ({error.code}). {detail}") from error


def free_port():
    with socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        return listener.getsockname()[1]


def write_wav(source, target):
    import av

    with av.open(str(source)) as media:
        audio = media.streams.audio[0]
        rate = audio.codec_context.sample_rate
        layout = audio.codec_context.layout.name
        resample = av.AudioResampler(format="s16", layout=layout, rate=rate)
        samples = 0
        with av.open(str(target), "w", format="wav") as output:
            stream = output.add_stream("pcm_s16le", rate=rate)
            stream.layout = layout
            for source_frame in media.decode(audio=0):
                for frame in resample.resample(source_frame):
                    samples += frame.samples
                    output.mux(stream.encode(frame))
            for frame in resample.resample(None):
                samples += frame.samples
                output.mux(stream.encode(frame))
            output.mux(stream.encode())
    if not samples:
        raise RuntimeError("생성 결과에 오디오가 없어요.")
    return round(samples / rate, 2)


def render_song(song, song_id, folder, progress, *, preview=False):
    engine = engine_of(song)
    label = ENGINES[engine]["short"]
    if not engine_ready(engine):
        raise RuntimeError(f"{label} 모델 파일 준비가 끝나면 생성할 수 있어요.")
    comfy = find_comfy()
    port = free_port()
    base_url = f"http://127.0.0.1:{port}"
    progress("loading", f"{label} 엔진을 준비하고 있어요.")
    env = os.environ.copy()
    env.pop("OPENAI_API_KEY", None)
    with ENGINE_LOG.open("ab") as log:
        process = subprocess.Popen(
            [sys.executable, "-s", "-B", str(comfy / "main.py"), "--listen", "127.0.0.1",
             "--port", str(port), "--base-directory", str(DATA), "--disable-auto-launch",
             "--disable-all-custom-nodes", "--offline", *ENGINE_FLAGS.get(engine, ACE_FLAGS)],
            cwd=comfy, env=env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            for _ in range(100):
                if process.poll() is not None:
                    raise RuntimeError("ComfyUI 엔진을 시작하지 못했어요. engine.log를 확인해 주세요.")
                try:
                    request_json(base_url, "/object_info/" + ENGINES[engine]["probe"], timeout=2)
                    break
                except (URLError, TimeoutError, ConnectionError):
                    time.sleep(1)
            else:
                raise RuntimeError("ComfyUI 엔진이 준비되기까지 시간이 너무 오래 걸렸어요.")
            progress("running", "현재 가사로 짧은 샘플을 만들고 있어요." if preview
                     else "악보와 음원을 생성하고 있어요. 긴 곡은 몇 분 걸릴 수 있어요." if engine == "yue2"
                     else f"{label}로 음원을 생성하고 있어요.")
            prompt = request_json(base_url, "/prompt", {"prompt": build_workflow(song, song_id, preview=preview)})
            prompt_id = prompt["prompt_id"]
            deadline = time.monotonic() + 7200
            while time.monotonic() < deadline:
                if process.poll() is not None:
                    raise RuntimeError("생성 중 엔진이 종료됐어요. engine.log를 확인해 주세요.")
                result = request_json(base_url, f"/history/{prompt_id}").get(prompt_id)
                if result:
                    break
                time.sleep(1.5)
            else:
                raise RuntimeError("음원 생성 시간이 2시간을 초과했어요.")
            if result.get("status", {}).get("status_str") != "success":
                messages = result.get("status", {}).get("messages", [])
                detail = next((data.get("exception_message", "") for event, data in messages
                               if event == "execution_error"), "")
                raise RuntimeError(detail[:600] or "음원 생성에 실패했어요. engine.log를 확인해 주세요.")
            progress("saving", "가사 샘플을 저장하고 있어요." if preview else "음원과 악보를 저장하고 있어요.")
            outputs = result["outputs"]
            audio_name = outputs["8"]["audio"][0]["filename"]
            if Path(audio_name).name != audio_name:
                raise RuntimeError("예상하지 못한 음원 파일 이름이에요.")
            audio_file = OUTPUT / "relay" / song_id / audio_name
            duration = write_wav(audio_file, folder / "song.wav")
            abc = song["abc"] or outputs.get("9", {}).get("text", [""])[0]
            if not preview and abc:
                (folder / "score.abc").write_text(abc, encoding="utf-8")
            audio_file.unlink()
            if preview:
                try:
                    audio_file.parent.rmdir()
                except OSError:
                    pass
            return duration
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
