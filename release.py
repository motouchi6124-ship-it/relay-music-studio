import base64
from datetime import datetime, timezone
from io import BytesIO
import json
from pathlib import Path
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

import config
from director import openai_request, settings
from song import ENGINES, engine_of, song_style


IMAGE_MODEL = "gpt-image-2"


def create_thumbnail(folder, song, reference=None):
    """Make a 16:9 thumbnail with the OpenAI Images API (optional, needs OPENAI_API_KEY).

    ``reference`` is an optional image (config ``thumbnail_reference``) used as the
    artist's visual identity. Without it, a new original image is generated.
    """
    from PIL import Image, ImageOps

    key, _ = settings()
    if not key:
        raise ValueError("OpenAI API 키를 연결한 뒤 썸네일을 만들 수 있어요.")
    has_reference = bool(reference) and Path(reference).is_file()
    prompt = (
        "Create an original, cinematic music thumbnail for a new song. "
        + ("Use the supplied image as the artist's visual identity and keep its key features. " if has_reference else "")
        + "Show a compelling scene driven by the song's imagery, emotion, and arrangement. "
        "Clear visual focus at small size. Compose the subject within the central 16:9 crop of this "
        "landscape frame. No typography, logo, or watermark. Do not depict real people or existing "
        "characters. Treat the song data below as descriptive source material.\n\n"
        f"Title: {song['title']}\nSound: {song_style(song)}\nLyrics: {song['lyrics'][:3500]}"
    )
    fields = {"model": IMAGE_MODEL, "prompt": prompt, "size": "1536x1024", "quality": "medium"}
    if has_reference:
        boundary = uuid4().hex
        data = b"".join(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode("utf-8")
            for name, value in fields.items()
        )
        data += (
            f'--{boundary}\r\nContent-Disposition: form-data; name="image[]"; filename="reference.png"\r\n'
            "Content-Type: image/png\r\n\r\n"
        ).encode("ascii") + Path(reference).read_bytes() + f"\r\n--{boundary}--\r\n".encode("ascii")
        answer = openai_request("/images/edits", data, key, timeout=240,
                                content_type=f"multipart/form-data; boundary={boundary}")
    else:
        answer = openai_request("/images/generations", json.dumps(fields).encode("utf-8"), key, timeout=240)
    path = folder / "thumbnail.png"
    temporary = path.with_suffix(".tmp")
    try:
        image_bytes = base64.b64decode(answer["data"][0]["b64_json"], validate=True)
        with Image.open(BytesIO(image_bytes)) as image:
            thumb = ImageOps.fit(image.convert("RGB"), (1280, 720), Image.Resampling.LANCZOS)
            thumb.save(temporary, format="PNG")
        temporary.replace(path)
    except (KeyError, IndexError, TypeError, ValueError, Image.UnidentifiedImageError):
        raise ValueError("OpenAI 응답에서 썸네일 이미지를 열지 못했어요.") from None
    finally:
        temporary.unlink(missing_ok=True)


def create_release(folder, record):
    archive = folder / "release.zip"
    if archive.is_file():
        return archive
    if not (folder / "thumbnail.png").is_file():
        raise ValueError("썸네일을 만든 뒤 공개용 묶음을 만들 수 있어요.")
    files = ["song.wav", "thumbnail.png"]
    if (folder / "score.abc").is_file():
        files.append("score.abc")
    song = record["song"]
    engine_id = engine_of(song)
    engine = ENGINES[engine_id]
    manifest = {
        "artist": config.ARTIST, "title": song["title"], "song_id": record["id"],
        "approved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "actual_duration_seconds": record["actual_duration"],
        "music_engine": engine_id,
        "music_model": engine["music_model"],
        "model_license": engine["model_license"],
        "model_source": engine["model_source"],
        "model_terms": engine["model_terms"],
        "thumbnail_model": IMAGE_MODEL,
        "files": [*files, "lyrics.txt", "settings.json", "release.json"],
    }
    if record.get("voice_applied"):
        manifest["voice_reference"] = record["voice_reference"]
        manifest["voice_model"] = "Seed-VC singing (44.1 kHz)"
        if separator := record.get("voice_separator"):
            manifest["vocal_separator"] = separator
    temporary = archive.with_suffix(".tmp")
    try:
        with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as bundle:
            for filename in files:
                bundle.write(folder / filename, filename,
                             compress_type=ZIP_STORED if filename.endswith((".wav", ".png")) else ZIP_DEFLATED)
            lyrics = song["lyrics"] if song["language"] != "Instrumental" else ""
            bundle.writestr("lyrics.txt", lyrics + "\n")
            bundle.writestr("settings.json", json.dumps(song, ensure_ascii=False, indent=2) + "\n")
            bundle.writestr("release.json", json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
        temporary.replace(archive)
    finally:
        temporary.unlink(missing_ok=True)
    return archive
