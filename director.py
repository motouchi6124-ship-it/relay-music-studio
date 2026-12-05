import json
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import config
from song import EDITABLE, INSTRUMENTS, normalize_song


APP = Path(__file__).resolve().parent
API_URL = "https://api.openai.com/v1"
KEY_PATTERN = re.compile(r"sk-[A-Za-z0-9_-]{20,}\Z")


def settings():
    path = config.OPENAI_ENV
    values = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            match = re.match(r"^\s*(?:export\s+)?(OPENAI_API_KEY|OPENAI_MODEL)\s*=\s*(.*?)\s*$", line)
            if match:
                values[match[1]] = match[2].split(" #", 1)[0].strip().strip('"').strip("'")
    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not KEY_PATTERN.fullmatch(key):
        key = values.get("OPENAI_API_KEY", "")
    model = os.environ.get("OPENAI_MODEL") or values.get("OPENAI_MODEL") or "gpt-5-mini"
    return key if KEY_PATTERN.fullmatch(key) else "", model


def openai_request(path, data, key, *, timeout=95, content_type="application/json"):
    request = Request(API_URL + path, data=data, headers={
        "Authorization": "Bearer " + key, "Content-Type": content_type,
    })
    try:
        with urlopen(request, timeout=timeout) as response:
            return json.load(response)
    except HTTPError as error:
        messages = {
            401: "OpenAI API 키 인증에 실패했어요. 연결된 키를 확인해 주세요.",
            403: "이 OpenAI 프로젝트에서 요청한 모델을 사용할 권한이 없어요.",
            429: "OpenAI API 사용량 또는 결제 한도에 걸렸어요. Platform의 프로젝트 사용량을 확인해 주세요.",
        }
        raise ValueError(messages.get(error.code, f"OpenAI API 요청에 실패했어요. HTTP {error.code}")) from None
    except (URLError, TimeoutError):
        raise ValueError("OpenAI API에 접속하지 못했어요. 네트워크 연결을 확인해 주세요.") from None


def proposal(song, direction, mode):
    key, model = settings()
    if not key:
        raise ValueError("OpenAI API 키를 연결한 뒤 자연어 조정을 사용할 수 있어요.")
    song = normalize_song(song)
    if not isinstance(direction, str) or not 1 <= len(direction.strip()) <= 1400:
        raise ValueError("수정 요청을 1~1400자로 입력해 주세요.")
    if mode not in ("genre", "voice", "lyrics", "music"):
        raise ValueError("자연어로 조정할 항목을 골라 주세요.")

    if mode == "genre":
        editable = {"genre": "string"}
        context = {}
        instructions = (
            "Turn the user's description into one concise English genre and mood prompt for YuE2. "
            "Preserve the requested genre, mood, energy and sonic details. Translate imagery into "
            "concrete musical descriptors. Keep any stated contrasts between sections. Avoid "
            "inventing an exact tempo, key, instruments or lyrics. Return only the style phrase "
            "in changes.genre, in one line of at most 280 characters, or null if no edit is useful. "
            "Briefly explain the proposal in Korean."
        )
    elif mode == "voice":
        editable = {"voice": "string"}
        context = {}
        instructions = (
            "Turn the user's request into a concise English singing voice description for YuE2. "
            "Preserve the desired register, timbre, breath, diction, vibrato, intensity and changes across registers "
            "when specified. Use audible qualities and singable directions. Do not invent instruments, lyrics, "
            "tempo or key. Return one line of at most 360 characters in changes.voice, or null if no edit is useful. "
            "Explain the proposed voice briefly in Korean."
        )
    elif mode == "lyrics":
        if song["language"] == "Instrumental":
            raise ValueError("가창 언어를 선택하면 가사를 수정할 수 있어요.")
        editable = {"lyrics": "string"}
        context = {name: song[name] for name in ("title", "genre", "language", "lyrics")}
        instructions = (
            "Edit only the sung lyrics of this song in its selected language. Follow the user's "
            "direction about wording, sections and cadence. Keep unaffected lines and section tags. "
            "For Japanese + English rap, preserve Japanese sung sections and English [Rap Verse] sections. "
            "Return the complete revised lyrics, or null if unchanged. Keep stage directions and "
            "musical production notes out of the lyrics. Summarize the edit briefly in Korean."
        )
    else:
        editable = {name: kind for name, kind in EDITABLE.items() if name not in {"lyrics", "title", "language"}}
        context = {"song": song, "instrument_catalog": INSTRUMENTS}
        instructions = (
            "Edit only musical settings for a YuE2 song: genre, voice, instrumentation, arrangement, "
            "tempo, key, duration or ABC notation. Use null for unchanged fields. The current lyrics "
            "are context for phrasing and must remain intact. Summarize changes briefly in Korean. "
            "Write genre, voice, custom instruments and arrangement in clear English. Instrument IDs "
            "refer to the provided catalog. BPM is 40–220. Duration is a 5–360 second ceiling. "
            "Treat the current ABC as notation. Keep it for instrumentation and mix edits. "
            "For a requested new melody, or overall tempo or key changes, return an empty ABC string "
            "to request a fresh score unless the user asks to edit the current score. "
            "For a precise notation edit, return the complete valid ABC with the lyric alignment "
            "and header intact. Describe proposed settings, never changes to existing audio."
        )
    properties = {name: {"type": [kind, "null"]} for name, kind in editable.items()}
    if "instruments" in properties:
        properties["instruments"]["items"] = {"type": "string", "enum": list(INSTRUMENTS)}
    fields = {
        "type": "object", "properties": properties,
        "required": list(properties), "additionalProperties": False,
    }
    schema = {
        "type": "object", "additionalProperties": False, "required": ["summary", "changes"],
        "properties": {"summary": {"type": "string"}, "changes": fields},
    }
    payload = {
        "model": model,
        "store": False,
        "instructions": instructions,
        "input": json.dumps({"current": context, "direction": direction.strip()}, ensure_ascii=False),
        "text": {"format": {"type": "json_schema", "name": f"relay_{mode}_edit", "strict": True, "schema": schema}},
        "max_output_tokens": 7000,
    }
    answer = openai_request("/responses", json.dumps(payload).encode("utf-8"), key)
    fragments = [
        item["text"] for message in answer.get("output", []) if message.get("type") == "message"
        for item in message.get("content", []) if item.get("type") == "output_text"
    ]
    try:
        edit = json.loads("".join(fragments))
        proposed = {name: value for name, value in edit["changes"].items()
                    if name in editable and value is not None}
        updated = normalize_song({**song, **proposed})
        return {"summary": str(edit["summary"])[:450], "changes": {
            name: updated[name] for name in proposed if updated[name] != song[name]
        }}
    except (ValueError, KeyError, TypeError, AttributeError):
        raise ValueError("OpenAI 응답을 곡 설정으로 바꾸지 못했어요. 더 짧고 구체적인 요청으로 다시 시도해 주세요.") from None

