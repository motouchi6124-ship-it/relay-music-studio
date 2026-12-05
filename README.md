# Relay Music Studio

**A local, Windows-first AI song studio.** Write lyrics, pick a style, choose an
engine — **YuE2** or **ACE-Step 1.5 XL** — and render full songs on your own GPU.
Everything runs on `127.0.0.1`; no cloud is needed for generation.

![Relay Music Studio UI](docs/screenshot.png)

## Features

- **Engine selector** next to the Generate button
  - **YuE2 3B** (default) – lyrics-to-song with its own **ABC score** planner
  - **ACE-Step 1.5 XL Turbo** – 8 steps, a 60 s song in ~4–8 s on an RTX 5090
  - **ACE-Step 1.5 XL SFT** – 50 steps, higher quality, ~10–14 s per 60 s
- **Listen-first controls** – tempo, key, instruments and arrangement presets each have a short synthesized preview
- **Lyric previews** – after you edit a line, a 12 s sung snippet of the changed part is rendered
- **ABC score view** – view, edit or re-use the YuE2 score; download it as `.abc`
- **Vocal separation** – Mel-Band RoFormer (MIT) with automatic hdemucs fallback
- **Optional timbre matching** – convert the lead vocal toward a saved reference voice with an external Seed-VC install, then remix with the original backing
- **Release bundles** – one ZIP with WAV, score, lyrics, settings, thumbnail and a `release.json` that records the engine and the **model licence actually used**
- **Optional OpenAI helpers** – turn free-form descriptions into style/voice prompts, propose lyric/arrangement edits, and make 16:9 thumbnails (only if you add an API key)

Languages: Japanese, English, Japanese + English rap, Korean (experimental), instrumental.
The UI text is currently Korean; translations are welcome.

## Demo (instrumental OST, generated with ACE-Step 1.5 XL)

Original, lyric-free tracks made in this studio:

| Track | Engine | Tempo / key | Length |
|---|---|---|---|
| **[Orchestral finale with choir pads](docs/demo/demo_finale_orchestral-choir_150bpm_D-minor_110s.mp3)** (featured) | ACE-Step 1.5 XL SFT, 75 steps | 150 BPM · D minor | 1:50 |
| [Guitar-led anime OST](docs/demo/ost_ace_sft_guitar-led_176bpm_E-minor_105s.mp3) | ACE-Step 1.5 XL SFT | 176 BPM · E minor | 1:45 |
| [Strings & piano](docs/demo/ost_ace_sft_strings-piano_172bpm_B-minor_115s.mp3) | ACE-Step 1.5 XL SFT | 172 BPM · B minor | 1:55 |
| [Synth rock](docs/demo/ost_ace_turbo_synth-rock_188bpm_Fs-minor_100s.mp3) | ACE-Step 1.5 XL Turbo | 188 BPM · F♯ minor | 1:40 |

Demo audio: CC BY 4.0.

## Requirements

- Windows 10/11, PowerShell 5.1+, `curl.exe` (built in)
- NVIDIA GPU with a recent driver. **Tested on an RTX 5090 32 GB.**
  - ACE-Step 1.5 XL peaks around 20–24 GB with default memory management.
    On 12–16 GB cards set `RELAY_ACE_FLAGS=--lowvram` (or `--lowvram --cpu-vae`); it is slower.
  - YuE2 always runs with `--lowvram --cpu-vae` (override with `RELAY_YUE2_FLAGS`).
- [ComfyUI Windows portable](https://github.com/comfyanonymous/ComfyUI/releases) with native **YuE2** and **ACE-Step 1.5** nodes (tested with ComfyUI 0.46). The studio uses ComfyUI's embedded Python and starts its own private ComfyUI process with `--base-directory` pointing at the studio data folder, so your normal ComfyUI models and settings are not touched.
- Disk: ~8 GB for YuE2, ~30 GB for both ACE-Step XL models.

## Setup

```powershell
git clone https://github.com/<you>/relay-music-studio.git
cd relay-music-studio
copy config.example.json config.json   # then edit comfy_path
```

`config.json` (all keys optional; environment variables override it):

| Key | Env var | Default |
|---|---|---|
| `comfy_path` | `RELAY_COMFY_PATH` | auto-detect `ComfyUI_windows_portable\ComfyUI` in/next to the repo |
| `data_dir` | `RELAY_DATA_DIR` | `.relay_music` (git-ignored) |
| `seed_vc_dir` | `RELAY_SEED_VC_DIR` | unset → timbre matching off |
| `separator_python` | `RELAY_SEPARATOR_PYTHON` | `<data_dir>\voice_engine\separator\venv\Scripts\python.exe` |
| `openai_env` | `RELAY_OPENAI_ENV` | `.env.local` (git-ignored) |
| `thumbnail_reference` | `RELAY_THUMBNAIL_REFERENCE` | unset |
| `artist_name` | `RELAY_ARTIST` | `Relay Music Studio` |
| `port` | `RELAY_STUDIO_PORT` | `8780` |

Optional OpenAI key: set `OPENAI_API_KEY` in your user environment or put
`OPENAI_API_KEY=...` in `.env.local`. Without it the AI helper buttons stay disabled.

## Download the models

Downloads are resumable, pinned to a Hugging Face revision and SHA256-verified.
They go to `<data_dir>\models\`.

```powershell
.\Launch-Relay.ps1 -DownloadAce     # ACE-Step 1.5 XL Turbo + SFT, text encoders, VAE (~30 GB, MIT)
.\Launch-Relay.ps1 -DownloadModel   # YuE2 3B BF16 (~7.8 GB, CC BY-NC 4.0 + creator permission)
```

You can download only the engine you want; the others show as "not ready".
For vocal separation and timbre matching see [docs/VOICE_SETUP.md](docs/VOICE_SETUP.md).

## Run

```powershell
.\Launch-Relay.ps1            # starts the studio and opens http://127.0.0.1:8780
.\Launch-Relay.ps1 -NoBrowser
```

Tip: create a desktop shortcut to
`powershell.exe -ExecutionPolicy Bypass -File "<repo>\Launch-Relay.ps1"`.

Tests (no models needed): `python -m unittest discover -s tests`

## Model licences

This repository ships **no weights**. You download them yourself and must follow their terms.

| Model | Licence | In short |
|---|---|---|
| ACE-Step 1.5 XL (Turbo / SFT) | **MIT** | commercial use OK |
| YuE2 3B | **CC BY-NC 4.0** with an individual-creator permission — see [MODEL_LICENSE](https://github.com/multimodal-art-projection/YuE/blob/main/MODEL_LICENSE) | individuals may publish and monetize outputs; companies need a commercial licence; weights may not be resold |
| Mel-Band RoFormer (KimberleyJSN) | **MIT** | |
| Seed-VC (optional, external) | **GPL-3.0** | not bundled; configure by path |

Full list, including the vendored separator code: [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
Each release bundle's `release.json` records which engine and licence were used.

## Responsible use

- **No voice cloning without consent.** Only import or match voices that are your own or that you have explicit permission to use. Do not imitate real singers or voice actors.
- Do not try to reproduce existing songs, melodies or lyrics. Use references for mood and genre only.
- Respect each model's licence (see above), and label AI-generated music where platforms require it.

## License

Code: [MIT](LICENSE) © 2026 motouchi. Third-party code and models keep their own licences.

---

## 한국어

**Relay Music Studio**는 Windows PC에서 돌아가는 로컬 AI 작곡 작업실이에요. 가사와 스타일을 정하고
**YuE2**(ABC 악보 포함) 또는 **ACE-Step 1.5 XL**(Turbo / SFT) 엔진을 골라 내 GPU로 곡을 만들어요.
보컬 분리(Mel-Band RoFormer), 선택형 음색 맞추기(외부 Seed-VC), 공개용 ZIP 묶음을 지원해요.

1. `config.example.json`을 `config.json`으로 복사하고 `comfy_path`를 적어요.
2. `.\Launch-Relay.ps1 -DownloadAce`, `.\Launch-Relay.ps1 -DownloadModel`로 모델을 받아요.
3. `.\Launch-Relay.ps1`로 실행해요.

모델 가중치는 포함하지 않아요. ACE-Step 1.5는 MIT, YuE2는 CC BY-NC 4.0(개인 창작자 수익화 허용),
Seed-VC는 GPL-3.0이라 따로 설치해요. **동의 없는 목소리 복제는 하지 마세요.**

## 日本語

**Relay Music Studio** は Windows で動くローカル AI 作曲スタジオです。歌詞とスタイルを決め、
**YuE2**（ABC 譜面つき）または **ACE-Step 1.5 XL**（Turbo / SFT）を選んで、自分の GPU で曲を生成します。
ボーカル分離（Mel-Band RoFormer）、任意の声質合わせ（外部 Seed-VC）、公開用 ZIP 書き出しに対応しています。

1. `config.example.json` を `config.json` にコピーし、`comfy_path` を設定します。
2. `.\Launch-Relay.ps1 -DownloadAce` / `.\Launch-Relay.ps1 -DownloadModel` でモデルを取得します。
3. `.\Launch-Relay.ps1` で起動します。

モデルの重みは同梱していません。ACE-Step 1.5 は MIT、YuE2 は CC BY-NC 4.0（個人クリエイターの収益化は許可）、
Seed-VC は GPL-3.0 のため別途インストールします。**本人の同意なく声を複製しないでください。**
