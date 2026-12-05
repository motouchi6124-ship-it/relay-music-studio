import json
from itertools import count
import mimetypes
import os
from pathlib import Path
from queue import PriorityQueue
import re
from shutil import copyfile
from subprocess import TimeoutExpired
import sys
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

APP = Path(__file__).resolve().parent
# The Windows portable runtime omits the script directory from sys.path.
sys.path.insert(0, str(APP))

import config
from director import proposal, settings
from download_model import CHUNKS, CHUNK_SIZE, PREFIX, SIZE
from engine import DATA, MODEL, engine_ready, engine_status, render_song
from release import IMAGE_MODEL, create_release, create_thumbnail
from song import CHECKPOINT, DEFAULT_SONG, ENGINES, INSTRUMENTS, engine_of, normalize_song, preview_song
from voice import VOICE_DATA, run_conversion, run_reference, voice_ready


SONGS = DATA / "songs"
PREVIEWS = DATA / "previews"
VOICE_AUDITIONS = VOICE_DATA / "auditions"
VOICE_PROFILES = VOICE_DATA / "profiles"
CONCEPT = config.THUMBNAIL_REFERENCE
PORT = config.PORT
ORIGIN = f"http://127.0.0.1:{PORT}"
ACTIVE = {"queued", "loading", "running", "saving"}
JOBS = PriorityQueue()
ORDER = count()
RECORD_LOCK = Lock()
PREVIEW_LOCK = Lock()
AUDITION_LOCK = Lock()
PREVIEW_RECORDS = {}
pending_preview = None
ASSET_LOCK = Lock()
ACTIVE_ASSETS = set()
MAX_VOICE_UPLOAD = 24 * 1024 * 1024
AUDITION_LYRICS = {
    "Japanese": "[Verse]\n夜明けの前に 声が届く\n静かな街に 灯りがともる\n\n[Chorus]\nここで歌うよ 光の方へ\n遠くまで この声を",
    "English": "[Verse]\nBefore the morning, I hear your voice\nOne little light in the quiet street\n\n[Chorus]\nI'll sing toward the open sky\nLet this voice carry through the night",
    "Korean": "[Verse]\n새벽이 오기 전 네 소리가 들려\n고요한 거리 작은 불이 켜져\n\n[Chorus]\n빛이 오는 쪽으로 노래할게\n이 목소리를 저 멀리 보내",
}


def read_record(path):
    with RECORD_LOCK:
        data = path.read_text(encoding="utf-8")
    return json.loads(data)


def write_record(path, record):
    data = json.dumps(record, ensure_ascii=False, indent=2)
    temporary = path.with_suffix(".tmp")
    with RECORD_LOCK:
        temporary.write_text(data, encoding="utf-8")
        # Windows readers can briefly block replacement of an open record.
        for attempt in range(7):
            try:
                temporary.replace(path)
                return
            except OSError as error:
                if getattr(error, "winerror", None) not in {5, 32, 33} or attempt == 6:
                    raise
                time.sleep(.05 * (attempt + 1))


def song_record(song_id):
    folder = SONGS / song_id
    record = read_record(folder / "job.json")
    record["has_thumbnail"] = (folder / "thumbnail.png").is_file()
    record["has_release"] = (folder / "release.zip").is_file()
    if record["has_release"]:
        record["release_path"] = str(folder / "release.zip")
    return record


def records():
    paths = sorted(SONGS.glob("*/job.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    return [song_record(path.parent.name) for path in paths[:50]]


def voice_records(folder, filename, limit=None):
    paths = sorted(folder.glob(f"*/{filename}"), key=lambda path: path.stat().st_mtime, reverse=True)
    return [read_record(path) for path in paths[:limit]]


def voice_name(name):
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60 or any(ord(char) < 32 for char in name):
        raise ValueError("보컬 이름을 1~60자로 적어 주세요.")
    return name.strip()


def save_voice_profile(source, title, origin, **details):
    profile_id = uuid4().hex
    folder = VOICE_PROFILES / profile_id
    profile = {"id": profile_id, "title": title, "origin": origin, **details}
    with TemporaryDirectory(dir=VOICE_DATA) as scratch:
        staged = Path(scratch)
        copyfile(source, staged / "reference.wav")
        write_record(staged / "profile.json", profile)
        staged.replace(folder)
    return profile


def enqueue_voice_audition(tone, language):
    if not voice_ready():
        raise ValueError("로컬 보컬 모델이 준비되면 샘플을 만들 수 있어요.")
    if not isinstance(language, str) or language not in AUDITION_LYRICS:
        raise ValueError("샘플에서 부를 언어를 골라 주세요.")
    if not isinstance(tone, str) or not tone.strip():
        raise ValueError("보컬 톤에 만들고 싶은 목소리를 적어 주세요.")
    song = normalize_song({
        "title": "보컬 후보", "genre": "Dry solo a cappella vocal audition", "language": language,
        "voice": tone, "lyrics": AUDITION_LYRICS[language], "duration": 20, "instruments": [],
        "arrangement": "Start singing immediately. One solo singer, no accompaniment, harmonies, or vocal doubling. "
                       "Begin with a quiet phrase and rise into a clear sustained note.",
    }, new_seed=True)
    with AUDITION_LOCK:
        if any(item["status"] in ACTIVE for item in voice_records(VOICE_AUDITIONS, "job.json")):
            raise ValueError("지금 보컬 후보를 만들고 있어요. 완료되면 다음 후보를 만들 수 있어요.")
        audition_id = uuid4().hex
        folder = VOICE_AUDITIONS / audition_id
        folder.mkdir()
        record = {"id": audition_id, "status": "queued", "message": "보컬 후보 생성 대기 중", "song": song}
        write_record(folder / "job.json", record)
        JOBS.put((0, next(ORDER), "voice", audition_id))
    return record


def voice_reference_for(song, reference_id):
    if reference_id in (None, ""):
        return None
    if song["language"] == "Instrumental":
        raise ValueError("가창곡에서 기준 보컬을 선택할 수 있어요.")
    if not isinstance(reference_id, str) or not re.fullmatch(r"(?:voice:)?[0-9a-f]{32}", reference_id):
        raise ValueError("목록에서 기준 보컬을 골라 주세요.")
    if not voice_ready():
        raise ValueError("로컬 음색 변환 모델이 준비되면 기준 보컬을 적용할 수 있어요.")
    if reference_id.startswith("voice:"):
        folder = VOICE_PROFILES / reference_id.removeprefix("voice:")
        try:
            profile = read_record(folder / "profile.json")
        except FileNotFoundError:
            raise ValueError("저장한 기준 보컬을 찾지 못했어요.") from None
        if not (folder / "reference.wav").is_file():
            raise ValueError("저장한 기준 보컬의 음원 파일을 찾지 못했어요.")
        return {"id": reference_id, "title": profile["title"]}
    try:
        record = song_record(reference_id)
    except FileNotFoundError:
        raise ValueError("기준 보컬 곡을 찾지 못했어요.") from None
    audio = SONGS / reference_id / "song.wav"
    if record["status"] != "done" or record["song"]["language"] == "Instrumental" or not audio.is_file():
        raise ValueError("생성이 끝난 가창곡을 기준 보컬로 골라 주세요.")
    return {"id": reference_id, "title": record["song"]["title"]}


def preview_status(record):
    return {name: value for name, value in record.items() if name not in {"song", "signature"}}


def enqueue_preview(data, previous):
    global pending_preview
    song, excerpt = preview_song(data, previous)
    signature = json.dumps(song, ensure_ascii=False, sort_keys=True)
    with PREVIEW_LOCK:
        latest = PREVIEW_RECORDS.get(next(reversed(PREVIEW_RECORDS), ""))
        if latest and latest["signature"] == signature and latest["status"] != "failed":
            return preview_status(latest)
        song_id = uuid4().hex
        record = {"id": song_id, "song": normalize_song(song, new_seed=True), "signature": signature,
                  "status": "queued", "message": "가사 샘플 생성 대기 중", "excerpt": excerpt}
        PREVIEW_RECORDS[song_id] = record
        if pending_preview is None:
            JOBS.put((1, next(ORDER), "preview", None))
        else:
            PREVIEW_RECORDS[pending_preview].update(status="superseded", message="더 새 가사 샘플을 요청했어요.")
        pending_preview = song_id
        settled = [key for key, item in PREVIEW_RECORDS.items() if item["status"] not in ACTIVE]
        for key in settled[:-5]:
            del PREVIEW_RECORDS[key]
        return preview_status(record)


def render_preview():
    global pending_preview
    with PREVIEW_LOCK:
        song_id, pending_preview = pending_preview, None
        record = PREVIEW_RECORDS[song_id]
        record.update(status="loading", message="가사 샘플을 준비하고 있어요.")
    folder = PREVIEWS / song_id

    def progress(status, message, **fields):
        with PREVIEW_LOCK:
            record.update(status=status, message=message, **fields)

    try:
        folder.mkdir()
        duration = render_song(record["song"], song_id, folder, progress, preview=True)
        progress("done", "새 가사 샘플이 준비됐어요.", actual_duration=duration)
    except Exception as error:
        progress("failed", str(error)[:700] or error.__class__.__name__)
        try:
            (folder / "song.wav").unlink(missing_ok=True)
            folder.rmdir()
        except OSError:
            pass
    for path in sorted(PREVIEWS.glob("*/song.wav"), key=lambda wav: wav.stat().st_mtime, reverse=True)[6:]:
        try:
            path.unlink(missing_ok=True)
            path.parent.rmdir()
        except OSError:
            pass


def downloaded_bytes():
    try:
        prefix_size = 0
        if PREFIX.is_file():
            with PREFIX.open("rb") as model_part:
                prefix_size = model_part.seek(0, os.SEEK_END)
        prefix = prefix_size // CHUNK_SIZE * CHUNK_SIZE
        complete = sum(file.stat().st_size for file in CHUNKS.glob("*.bin")
                       if file.stem.isdigit() and int(file.stem) >= prefix)
        return min(max(prefix_size, prefix + complete), SIZE)
    except OSError:
        return 0


def worker():
    while True:
        _, _, kind, item_id = JOBS.get()
        try:
            if kind == "preview":
                render_preview()
            elif kind == "voice":
                render_voice_audition(item_id)
            else:
                render_record(item_id)
        finally:
            JOBS.task_done()


def render_voice_audition(audition_id):
    folder = VOICE_AUDITIONS / audition_id
    path = folder / "job.json"
    record = read_record(path)

    def progress(status, message):
        if status == "running":
            message = "입력한 보컬 톤으로 가창 후보를 만들고 있어요."
        record.update(status=status, message=message)
        write_record(path, record)

    try:
        render_song(record["song"], audition_id, folder, progress, preview=True)
        progress("saving", "가창 후보의 보컬을 분리하고 있어요.")
        run_reference(folder / "song.wav", folder / "reference.wav")
        progress("done", "보컬 후보가 준비됐어요. 들어보고 원하는 목소리를 저장하세요.")
    except (OSError, ValueError, RuntimeError, TimeoutExpired) as error:
        progress("failed", str(error)[:600] or "보컬 후보를 만들지 못했어요.")
    finally:
        (folder / "song.wav").unlink(missing_ok=True)


def render_record(song_id):
    folder = SONGS / song_id
    job_file = folder / "job.json"
    record = song_record(song_id)

    def progress(status, message, **fields):
        record.update(status=status, message=message, **fields)
        write_record(job_file, record)

    try:
        duration = render_song(record["song"], song_id, folder, progress)
        message = "생성 완료"
        if reference := record.get("voice_reference"):
            progress("running", "기준 보컬의 음색을 맞추고 반주와 다시 합치고 있어요.")
            original = folder / "song.wav"
            converted = folder / "converted.wav"
            ref_id = reference["id"]
            if ref_id.startswith("voice:"):
                reference_audio = VOICE_PROFILES / ref_id.removeprefix("voice:") / "reference.wav"
                cached_reference = reference_audio
            else:
                reference_audio = SONGS / ref_id / "song.wav"
                cached_reference = VOICE_DATA / "references" / ref_id / "reference.wav"
            try:
                separator = run_conversion(original, reference_audio, cached_reference, converted)
                if separator:
                    record["voice_separator"] = separator
                copyfile(original, folder / "original.wav")
                converted.replace(original)
                record["voice_applied"] = True
                message = "생성 완료 · 기준 보컬 적용"
            except (OSError, RuntimeError, TimeoutExpired):
                record["voice_applied"] = False
                message = "음원 생성 완료 · 기준 보컬 적용에 실패해 원래 버전을 저장했어요."
            finally:
                converted.unlink(missing_ok=True)
        progress("done", message, actual_duration=duration, has_score=(folder / "score.abc").is_file())
    except Exception as error:
        progress("failed", str(error)[:700] or error.__class__.__name__)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def send_headers(self, status, content_type, length, extra=()):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Cache-Control", "no-store")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()

    def json(self, status, payload):
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_headers(status, "application/json; charset=utf-8", len(data))
        self.wfile.write(data)

    def same_origin(self):
        return self.headers_in_host() and self.headers.get("Origin", ORIGIN) == ORIGIN

    def headers_in_host(self):
        return self.headers.get("Host") == f"127.0.0.1:{PORT}"

    def file(self, path, *, download=False):
        if not path.is_file():
            return self.json(404, {"error": "파일이 아직 준비되지 않았어요."})
        size = path.stat().st_size
        start, end, status = 0, size - 1, 200
        extra = [("Accept-Ranges", "bytes")]
        if download:
            extra.append(("Content-Disposition", f'attachment; filename="{path.name}"'))
        if range_header := self.headers.get("Range"):
            match = re.fullmatch(r"bytes=(\d+)-(\d*)", range_header)
            if not match or int(match[1]) >= size:
                return self.send_headers(416, "text/plain", 0, [("Content-Range", f"bytes */{size}")])
            start = int(match[1])
            end = min(end, int(match[2])) if match[2] else end
            if end < start:
                return self.send_headers(416, "text/plain", 0, [("Content-Range", f"bytes */{size}")])
            status = 206
            extra.append(("Content-Range", f"bytes {start}-{end}/{size}"))
        remaining = end - start + 1
        mime = {".abc": "text/plain; charset=utf-8", ".wav": "audio/wav"}.get(path.suffix)
        self.send_headers(status, mime or mimetypes.guess_type(path.name)[0] or "application/octet-stream",
                          remaining, extra)
        try:
            with path.open("rb") as source:
                source.seek(start)
                while remaining:
                    block = source.read(min(remaining, 65536))
                    if not block:
                        break
                    self.wfile.write(block)
                    remaining -= len(block)
        except ConnectionError:
            pass

    def do_GET(self):
        if not self.headers_in_host():
            return self.json(403, {"error": "로컬 주소에서 열어 주세요."})
        path = urlsplit(self.path).path
        if path == "/api/health":
            key, model = settings()
            return self.json(200, {"app": "relay-music-studio", "checkpoint": CHECKPOINT,
                                   "version": "0.1.0",
                                   "model_ready": MODEL.is_file(), "openai_ready": bool(key),
                                   "voice_ready": voice_ready(), "engines": engine_status(),
                                   "openai_model": model, "image_model": IMAGE_MODEL,
                                   "download_bytes": downloaded_bytes()})
        if path == "/api/options":
            return self.json(200, {"default": DEFAULT_SONG, "instruments": INSTRUMENTS,
                                   "engines": {name: item["label"] for name, item in ENGINES.items()}})
        if path == "/api/songs":
            return self.json(200, {"songs": records()})
        if path == "/api/voice-library":
            return self.json(200, {
                "auditions": voice_records(VOICE_AUDITIONS, "job.json", limit=12),
                "profiles": voice_records(VOICE_PROFILES, "profile.json"),
            })
        if match := re.fullmatch(r"/api/voice-(auditions|profiles)/([0-9a-f]{32})/reference\.wav", path):
            kind, item_id = match.groups()
            root = VOICE_AUDITIONS if kind == "auditions" else VOICE_PROFILES
            return self.file(root / item_id / "reference.wav")
        if match := re.fullmatch(r"/api/previews/([0-9a-f]{32})(/song\.wav)?", path):
            preview_id, wav = match.groups()
            with PREVIEW_LOCK:
                preview = PREVIEW_RECORDS.get(preview_id)
                status = preview_status(preview) if preview else None
            if not status:
                return self.json(404, {"error": "이 가사 샘플은 만료됐어요. 다시 만들어 주세요."})
            if wav:
                if status["status"] != "done":
                    return self.json(404, {"error": "가사 샘플이 아직 준비되지 않았어요."})
                return self.file(PREVIEWS / preview_id / "song.wav")
            return self.json(200, status)
        if match := re.fullmatch(r"/api/songs/([0-9a-f]{32})(?:/(song\.wav|original\.wav|score\.abc|thumbnail\.png|release\.zip))?", path):
            song_id, filename = match.groups()
            if filename:
                return self.file(SONGS / song_id / filename, download=filename in {"score.abc", "release.zip"})
            try:
                return self.json(200, song_record(song_id))
            except FileNotFoundError:
                return self.json(404, {"error": "곡을 찾지 못했어요."})
        static = {"/": APP / "index.html", "/style.css": APP / "style.css", "/app.js": APP / "app.js",
                  "/preview.js": APP / "preview.js", "/icon.ico": APP / "relay.ico"}
        if CONCEPT:
            static["/concept.png"] = CONCEPT
        if path in static:
            return self.file(static[path])
        return self.json(404, {"error": "페이지를 찾지 못했어요."})

    def do_POST(self):
        if not self.same_origin():
            return self.json(403, {"error": "로컬 작업실에서 다시 요청해 주세요."})
        try:
            url = urlsplit(self.path)
            if url.path == "/api/voice-profiles/import":
                return self.import_voice_profile(parse_qs(url.query).get("title", [""])[0])
            if self.headers.get_content_type() != "application/json":
                return self.json(403, {"error": "로컬 작업실에서 다시 요청해 주세요."})
            length = int(self.headers.get("Content-Length", 0))
            if not 0 < length <= 180_000:
                raise ValueError("요청이 너무 길어요.")
            body = json.loads(self.rfile.read(length))
            if not isinstance(body, dict):
                raise ValueError("곡 설정을 확인해 주세요.")
            if self.path == "/api/direct":
                return self.json(200, proposal(body.get("song"), body.get("direction"), body.get("mode", "music")))
            if match := re.fullmatch(r"/api/voice-auditions/([0-9a-f]{32})/save", self.path):
                return self.save_voice_audition(match[1], body.get("title"))
            if match := re.fullmatch(r"/api/songs/([0-9a-f]{32})/(thumbnail|release)", self.path):
                return self.prepare_asset(*match.groups())
            if self.path not in {"/api/generate", "/api/lyric-preview", "/api/voice-auditions"}:
                return self.json(404, {"error": "요청 경로를 찾지 못했어요."})
            engine = "yue2" if self.path == "/api/voice-auditions" else engine_of(body.get("song"))
            if not engine_ready(engine):
                return self.json(503, {"error": f"{ENGINES[engine]['short']} 모델이 준비되면 생성할 수 있어요."})
            if self.path == "/api/lyric-preview":
                return self.json(202, enqueue_preview(body.get("song"), body.get("previous_lyrics", "")))
            if self.path == "/api/voice-auditions":
                return self.json(202, enqueue_voice_audition(body.get("tone"), body.get("language")))
            song = normalize_song(body.get("song"), new_seed=True)
            reference = voice_reference_for(song, body.get("voice_reference"))
            song_id = uuid4().hex
            folder = SONGS / song_id
            folder.mkdir()
            record = {"id": song_id, "created": int(time.time()), "status": "queued",
                      "message": "생성 대기 중", "song": song}
            if reference:
                record["voice_reference"] = reference
            write_record(folder / "job.json", record)
            JOBS.put((0, next(ORDER), "song", song_id))
            return self.json(202, record)
        except ValueError as error:
            return self.json(400, {"error": str(error)})
        except OSError:
            return self.json(500, {"error": "로컬 파일을 열거나 저장하지 못했어요."})

    def save_voice_audition(self, audition_id, title):
        name = voice_name(title)
        folder = VOICE_AUDITIONS / audition_id
        try:
            audition = read_record(folder / "job.json")
        except FileNotFoundError:
            return self.json(404, {"error": "보컬 후보를 찾지 못했어요."})
        source = folder / "reference.wav"
        if audition["status"] != "done" or not source.is_file():
            raise ValueError("생성이 끝난 보컬 후보를 골라 주세요.")
        song = audition["song"]
        profile = save_voice_profile(source, name, "audition", tone=song["voice"], language=song["language"])
        return self.json(201, profile)

    def import_voice_profile(self, title):
        name = voice_name(title)
        if not voice_ready():
            raise ValueError("로컬 보컬 모델이 준비되면 WAV를 가져올 수 있어요.")
        length = int(self.headers.get("Content-Length", 0))
        if not 12 <= length <= MAX_VOICE_UPLOAD:
            raise ValueError("24MB 이내의 1~30초 WAV를 골라 주세요.")
        data = self.rfile.read(length)
        if len(data) != length or data[:4] not in {b"RIFF", b"RF64", b"RIFX"} or data[8:12] != b"WAVE":
            raise ValueError("WAV 오디오 파일을 골라 주세요.")
        try:
            with TemporaryDirectory(dir=VOICE_DATA) as scratch:
                folder = Path(scratch)
                source = folder / "uploaded.wav"
                source.write_bytes(data)
                reference = folder / "reference.wav"
                run_reference(source, reference, uploaded=True)
                profile = save_voice_profile(reference, name, "upload")
        except (RuntimeError, TimeoutExpired):
            raise ValueError("보컬 WAV를 준비하지 못했어요. 파일을 확인한 뒤 다시 가져와 주세요.") from None
        return self.json(201, profile)

    def prepare_asset(self, song_id, action):
        folder = SONGS / song_id
        try:
            record = song_record(song_id)
        except FileNotFoundError:
            return self.json(404, {"error": "곡을 찾지 못했어요."})
        if record["status"] != "done" or not (folder / "song.wav").is_file():
            raise ValueError("음원 생성이 끝난 곡을 선택해 주세요.")
        with ASSET_LOCK:
            if song_id in ACTIVE_ASSETS:
                return self.json(409, {"error": "이 곡의 다른 파일을 만들고 있어요."})
            ACTIVE_ASSETS.add(song_id)
        try:
            if action == "thumbnail":
                if not (folder / "thumbnail.png").is_file():
                    create_thumbnail(folder, normalize_song(record["song"]), CONCEPT)
                return self.json(200, {"path": str(folder / "thumbnail.png")})
            if action == "release":
                return self.json(200, {"path": str(create_release(folder, record))})
        finally:
            with ASSET_LOCK:
                ACTIVE_ASSETS.remove(song_id)


def main():
    if os.name == "nt":
        sys.stdout.reconfigure(encoding="utf-8")
    SONGS.mkdir(parents=True, exist_ok=True)
    PREVIEWS.mkdir(parents=True, exist_ok=True)
    VOICE_AUDITIONS.mkdir(parents=True, exist_ok=True)
    VOICE_PROFILES.mkdir(parents=True, exist_ok=True)
    with ThreadingHTTPServer(("127.0.0.1", PORT), Handler) as server:
        for record in records():
            if record["status"] in ACTIVE:
                record.update(status="failed", message="작업실이 다시 시작됐어요. 이 설정으로 다시 생성할 수 있어요.")
                write_record(SONGS / record["id"] / "job.json", record)
        for record in voice_records(VOICE_AUDITIONS, "job.json"):
            if record["status"] in ACTIVE:
                record.update(status="failed", message="작업실이 다시 시작됐어요. 후보를 다시 만들 수 있어요.")
                write_record(VOICE_AUDITIONS / record["id"] / "job.json", record)
        Thread(target=worker, daemon=True).start()
        print(ORIGIN, flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
