from difflib import SequenceMatcher
import re
import secrets


CHECKPOINT = "yue2_3b_bf16.safetensors"
DEFAULT_ENGINE = "yue2"
ACE_TEXT_ENCODERS = ("qwen_0.6b_ace15.safetensors", "qwen_4b_ace15.safetensors")
ACE_VAE = "ace_1.5_vae.safetensors"
# Song engines. YuE2 stays the default; records without an engine are YuE2 songs.
ENGINES = {
    "yue2": {
        "label": "YuE2 3B · 기본 (ABC 악보)",
        "short": "YuE2",
        "files": [("checkpoints", CHECKPOINT)],
        "probe": "YuE2GenerateMusic",
        "score": True,
        "music_model": CHECKPOINT,
        "model_license": "CC BY-NC 4.0",
        "model_source": "https://huggingface.co/Comfy-Org/YuE2",
        "model_terms": "https://github.com/multimodal-art-projection/YuE/blob/main/MODEL_LICENSE",
    },
    "ace15_turbo": {
        "label": "ACE-Step 1.5 XL Turbo · 빠름",
        "short": "ACE-Step XL Turbo",
        "unet": "acestep_v1.5_xl_turbo_bf16.safetensors",
        "steps": 8, "cfg": 1.0,
        "files": [("diffusion_models", "acestep_v1.5_xl_turbo_bf16.safetensors"),
                  *(("text_encoders", name) for name in ACE_TEXT_ENCODERS), ("vae", ACE_VAE)],
        "probe": "TextEncodeAceStepAudio1.5",
        "score": False,
        "music_model": "acestep_v1.5_xl_turbo_bf16.safetensors (ACE-Step 1.5 XL Turbo)",
        "model_license": "MIT",
        "model_source": "https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files",
        "model_terms": "https://github.com/ace-step/ACE-Step-1.5/blob/main/LICENSE",
    },
    "ace15_sft": {
        "label": "ACE-Step 1.5 XL SFT · 고품질",
        "short": "ACE-Step XL SFT",
        "unet": "acestep_v1.5_xl_sft_bf16.safetensors",
        "steps": 50, "cfg": 7.0,
        "files": [("diffusion_models", "acestep_v1.5_xl_sft_bf16.safetensors"),
                  *(("text_encoders", name) for name in ACE_TEXT_ENCODERS), ("vae", ACE_VAE)],
        "probe": "TextEncodeAceStepAudio1.5",
        "score": False,
        "music_model": "acestep_v1.5_xl_sft_bf16.safetensors (ACE-Step 1.5 XL SFT)",
        "model_license": "MIT",
        "model_source": "https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files",
        "model_terms": "https://github.com/ace-step/ACE-Step-1.5/blob/main/LICENSE",
    },
}
ACE_LANGUAGES = {"Japanese": "ja", "Korean": "ko", "English": "en", "Instrumental": "unknown"}


def ace_keyscale(key):
    """Map free-form keys ("D minor", "F#m", "Bb Major") to ACE-Step's keyscale list; C major otherwise."""
    match = re.fullmatch(r"\s*([A-Ga-g])\s*([#♯b♭]?)\s*(major|minor|maj|min|m)?\s*", key or "", re.IGNORECASE)
    if not match:
        return "C major"
    note = match[1].upper() + {"♯": "#", "♭": "b"}.get(match[2], match[2])
    mode = "minor" if (match[3] or "").lower() in {"minor", "min", "m"} else "major"
    if note in {"E#", "B#", "Cb", "Fb"}:
        return "C major"
    return f"{note} {mode}"
MIXED_LANGUAGE = "Japanese + English rap"
INSTRUMENTS = {
    "felt-piano": ("펠트 피아노", "felt piano"),
    "grand-piano": ("그랜드 피아노", "acoustic grand piano"),
    "electric-piano": ("일렉 피아노", "electric piano"),
    "organ": ("파이프 오르간", "pipe organ"),
    "acoustic-guitar": ("어쿠스틱 기타", "fingerpicked acoustic guitar"),
    "electric-guitar": ("일렉 기타", "electric guitar"),
    "electric-bass": ("일렉 베이스", "electric bass"),
    "synth-bass": ("신스 베이스", "synth bass"),
    "drum-kit": ("라이브 드럼", "live acoustic drum kit"),
    "breakbeat": ("브레이크비트", "programmed breakbeat drums"),
    "strings": ("현악 합주", "orchestral strings"),
    "cello": ("첼로", "bowed cello"),
    "brass": ("브라스", "brass section"),
    "harp": ("하프", "harp"),
    "synth-pad": ("신스 패드", "wide synth pads"),
    "synth-arp": ("신스 아르페지오", "synth arpeggio"),
    "synth-lead": ("신스 리드", "melodic synth lead"),
    "choir": ("혼성합창", "mixed choir backing harmonies"),
    "radio-tone": ("무전 신호음", "two-note radio signal motif"),
}

DEFAULT_SONG = {
    "title": "수신 확인",
    "genre": "Cinematic J-pop with electronic drums",
    "language": "Japanese",
    "voice": "Intimate clear female lead, opening up gently on sustained chorus notes",
    "bpm": 112,
    "key": "D minor",
    "duration": 90,
    "instruments": ["felt-piano", "cello", "breakbeat", "synth-bass", "strings"],
    "custom_instruments": "",
    "arrangement": "Keep the verse sparse and close. Open the chorus on a clear downbeat. Leave space around the lead.",
    "lyrics": "[Verse]\n雨の向こうで 灯りが揺れる\n静かな駅に きみの音がする\n\n[Chorus]\n聞こえたら ひとつ灯して\n途切れた夜を つないでゆこう\n遠くても ここで歌うよ\nきみが返す その音まで",
    "abc": "",
    "seed": None,
    "engine": DEFAULT_ENGINE,
}

EDITABLE = {
    "title": "string", "genre": "string", "language": "string", "voice": "string",
    "bpm": "integer", "key": "string", "duration": "integer", "instruments": "array",
    "arrangement": "string", "lyrics": "string", "abc": "string",
    "custom_instruments": "string",
}


def normalize_song(data, *, new_seed=False):
    if not isinstance(data, dict):
        raise ValueError("곡 설정을 확인해 주세요.")
    song = {**DEFAULT_SONG, **{name: data[name] for name in DEFAULT_SONG if name in data}}
    for name, limit in {
        "title": 90, "genre": 280, "language": 40, "voice": 360, "key": 24,
        "arrangement": 1800, "lyrics": 5200, "abc": 25000, "custom_instruments": 320,
    }.items():
        value = song[name]
        if not isinstance(value, str) or len(value) > limit or "\x00" in value:
            raise ValueError(f"{name} 항목은 {limit}자 이내로 입력해 주세요.")
        song[name] = value.strip()
    song["title"] = song["title"] or "제목 없는 곡"
    if song["engine"] not in ENGINES:
        raise ValueError("목록에 있는 음악 엔진을 선택해 주세요.")
    if song["language"] not in {"Japanese", "Korean", "English", "Instrumental", MIXED_LANGUAGE}:
        raise ValueError("지원되는 가창 언어를 선택해 주세요.")
    if song["language"] != "Instrumental" and not song["lyrics"]:
        raise ValueError("가사를 입력해 주세요.")
    for name, minimum, maximum in (("bpm", 40, 220), ("duration", 5, 360)):
        value = song[name]
        if type(value) is not int or not minimum <= value <= maximum:
            raise ValueError(f"{name} 값은 {minimum}~{maximum} 사이의 정수여야 해요.")
    if not isinstance(song["instruments"], list) or any(
        not isinstance(item, str) or item not in INSTRUMENTS for item in song["instruments"]
    ):
        raise ValueError("목록에 있는 악기를 선택해 주세요.")
    song["instruments"] = list(dict.fromkeys(song["instruments"]))
    seed = song["seed"]
    if seed is not None and (type(seed) is not int or not 0 <= seed < 2**32):
        raise ValueError("시드는 0~4294967295 사이의 정수여야 해요.")
    if seed is None and new_seed:
        song["seed"] = secrets.randbits(32)
    if song["abc"] and not re.search(r"(?m)^[Kk]:\s*\S", song["abc"]):
        raise ValueError("ABC 악보의 K: 조성 줄을 확인해 주세요.")
    return song


def song_style(song):
    mixed = song["language"] == MIXED_LANGUAGE
    parts = ["Japanese" if mixed else song["language"], song["genre"], f'{song["bpm"]} BPM', song["key"]]
    if mixed:
        parts.append("Japanese sung verses followed by clearly enunciated English rap in the Rap Verse section")
    if song["language"] == "Instrumental":
        parts.append("instrumental arrangement without sung vocals")
    else:
        parts.append(song["voice"])
    instruments = [INSTRUMENTS[item][1] for item in song["instruments"]]
    if song["custom_instruments"]:
        instruments.append(song["custom_instruments"])
    if instruments:
        parts.append("Instrumentation: " + ", ".join(instruments))
    parts.append(song["arrangement"])
    return ". ".join(part for part in parts if part)


def lyric_lines(lyrics):
    section = "[Verse]"
    lines = []
    for line in lyrics.splitlines():
        line = line.strip()
        if re.fullmatch(r"\[[^\]\r\n]{1,40}\]", line):
            section = line
        elif line:
            lines.append((section, line))
    return lines


def preview_song(data, previous):
    if not isinstance(data, dict):
        raise ValueError("곡 설정을 확인해 주세요.")
    if not isinstance(previous, str) or len(previous) > 5200:
        raise ValueError("이전 가사 내용을 확인해 주세요.")
    song = normalize_song({**data, "abc": "", "duration": 12})
    lines = lyric_lines(song["lyrics"])
    if song["language"] == "Instrumental" or not lines:
        raise ValueError("미리 들을 가사를 입력해 주세요.")
    edits = SequenceMatcher(None, lyric_lines(previous), lines, autojunk=False).get_opcodes()
    start = next((min(index, len(lines) - 1) for operation, _, _, index, _ in edits if operation != "equal"), 0)
    section = lines[start][0]
    excerpt = "\n".join(text[:85] for tag, text in lines[start:start + 2] if tag == section)
    song["lyrics"] = f"{section}\n{excerpt}"
    song["title"] = "가사 미리듣기"
    delivery = ""
    if song["language"] == MIXED_LANGUAGE:
        has_japanese = re.search(r"[\u3040-\u30ff\u3400-\u9fff]", excerpt)
        rap = re.search(r"\brap\b", section, re.IGNORECASE) or (not has_japanese and re.search(r"[A-Za-z]{2,}", excerpt))
        song["language"] = "English" if rap else "Japanese"
        if rap:
            delivery = "English rhythmic rap with clear diction. "
    song["arrangement"] = (
        "Start the vocal immediately, with no instrumental intro. A compact excerpt. " + delivery
        + song["arrangement"]
    )[:1800]
    return song, excerpt


def engine_of(song):
    engine = song.get("engine", DEFAULT_ENGINE) if isinstance(song, dict) else DEFAULT_ENGINE
    return engine if engine in ENGINES else DEFAULT_ENGINE


def ace_tags(song, *, preview=False):
    parts = [song["genre"]]
    if song["language"] == "Instrumental":
        parts.append("instrumental, no vocals")
    else:
        parts.append(song["voice"])
        if song["language"] == MIXED_LANGUAGE:
            parts.append("Japanese sung verses and an English rap verse")
    instruments = [INSTRUMENTS[item][1] for item in song["instruments"]]
    if song["custom_instruments"]:
        instruments.append(song["custom_instruments"])
    if instruments:
        parts.append(", ".join(instruments))
    parts.append(song["arrangement"])
    return ". ".join(part.strip().rstrip(".") for part in parts if part and part.strip())[:1500]


def build_ace_workflow(song, song_id, *, preview=False):
    engine = ENGINES[engine_of(song)]
    instrumental = song["language"] == "Instrumental"
    lyrics = "[Instrumental]" if instrumental else song["lyrics"]
    language = ACE_LANGUAGES.get(song["language"], "ja")
    seed = song["seed"]
    graph = {}

    def node(node_id, class_type, **inputs):
        graph[node_id] = {"class_type": class_type, "inputs": inputs}
        return [node_id, 0]

    unet = node("1", "UNETLoader", unet_name=engine["unet"], weight_dtype="default")
    model = node("11", "ModelSamplingAuraFlow", model=unet, shift=3.0)
    clip = node("12", "DualCLIPLoader", clip_name1=ACE_TEXT_ENCODERS[0], clip_name2=ACE_TEXT_ENCODERS[1],
                type="ace", device="default")
    vae = node("13", "VAELoader", vae_name=ACE_VAE)
    positive = node("3", "TextEncodeAceStepAudio1.5", clip=clip, tags=ace_tags(song, preview=preview),
                    lyrics=lyrics, seed=seed, bpm=max(10, min(300, song["bpm"])),
                    duration=float(song["duration"]), timesignature="4", language=language,
                    keyscale=ace_keyscale(song["key"]), generate_audio_codes=True, cfg_scale=2.0,
                    temperature=0.85, top_p=0.9, top_k=0, min_p=0.0)
    negative = node("4", "ConditioningZeroOut", conditioning=positive)
    latent = node("5", "EmptyAceStep1.5LatentAudio", seconds=float(song["duration"]), batch_size=1)
    sampled = node("6", "KSampler", model=model, positive=positive, negative=negative,
                   latent_image=latent, seed=seed, steps=engine["steps"], cfg=engine["cfg"],
                   sampler_name="euler", scheduler="simple", denoise=1.0)
    audio = node("7", "VAEDecodeAudio", samples=sampled, vae=vae)
    node("8", "SaveAudio", audio=audio, filename_prefix=f"relay/{song_id}/mix")
    return graph


def build_workflow(song, song_id, *, preview=False):
    if engine_of(song) != "yue2":
        return build_ace_workflow(song, song_id, preview=preview)
    return build_yue2_workflow(song, song_id, preview=preview)


def build_yue2_workflow(song, song_id, *, preview=False):
    style = song_style(song)
    lyrics = song["lyrics"] if song["language"] != "Instrumental" else "[Instrumental]"
    seed = song["seed"]
    filename = f"relay/{song_id}/"
    graph = {}

    def node(node_id, class_type, **inputs):
        graph[node_id] = {"class_type": class_type, "inputs": inputs}
        return [node_id, 0]

    model = node("1", "CheckpointLoaderSimple", ckpt_name=CHECKPOINT)
    clip = ["1", 1]
    abc = song["abc"]
    if not abc:
        abc = node("2", "YuE2GenerateABC", clip=clip, style=style, lyrics=lyrics, seed=seed,
                   mode="full", max_abc_tokens=8192, temperature=0.7, top_p=0.9,
                   top_k=30, repetition_penalty=1.005, penalty_window=100)
        if preview:
            abc = node("10", "RegexReplace", string=abc,
                       regex_pattern=r"^%[ \t]*intro\b[^\r\n]*\r?\n.*?(?=^%[ \t]*(?:verse|chorus|pre-chorus|bridge|refrain|hook|rap)\b)",
                       replace="", multiline=True, dotall=True, count=1)
        else:
            node("9", "SaveText", text=abc, filename_prefix=filename + "score", format="txt")
    positive = node("3", "YuE2GenerateMusic", clip=clip, style=style, lyrics=lyrics,
                    abc=abc, seed=seed, mode="full", max_duration=song["duration"],
                    temperature=1.0, top_p=0.95, top_k=100, repetition_penalty=1.2)
    negative = node("4", "ConditioningZeroOut", conditioning=positive)
    latent = node("5", "EmptyYuE2LatentAudio", seconds=["3", 1], batch_size=1)
    sampled = node("6", "KSampler", model=model, positive=positive, negative=negative,
                   latent_image=latent, seed=seed, steps=32, cfg=1.0, sampler_name="dpm_2",
                   scheduler="sgm_uniform", denoise=1.0)
    audio = node("7", "VAEDecodeAudio", samples=sampled, vae=["1", 2])
    node("8", "SaveAudio", audio=audio, filename_prefix=filename + "mix")
    return graph
