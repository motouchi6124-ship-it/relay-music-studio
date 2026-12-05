# Third-party notices

Relay Music Studio's own code is MIT-licensed (see [LICENSE](LICENSE)).
This repository **ships no model weights**. Everything below is either vendored
source code (with its notice kept) or an external dependency that you install
yourself under its own licence. Licence information reflects the upstream
pages at the time of writing (December 2026); always check the linked terms.

## Vendored source code

| Path | Upstream | Licence | Notice |
|---|---|---|---|
| `separator/roformer/` (`mel_band_roformer.py`, `attend.py`) | [ZFTurbo/Music-Source-Separation-Training](https://github.com/ZFTurbo/Music-Source-Separation-Training) @ `a939b38` | MIT, © 2024 Roman Solovyev (ZFTurbo) | [`separator/LICENSE-MSST`](separator/LICENSE-MSST) |
| same files (original Mel-Band / BS-RoFormer implementation) | [lucidrains/BS-RoFormer](https://github.com/lucidrains/BS-RoFormer) | MIT, © 2023 Phil Wang | [`separator/LICENSE-BS-RoFormer`](separator/LICENSE-BS-RoFormer) |
| `separator/config_vocals_mel_band_roformer_kj.yaml` | ZFTurbo MSST config for the KimberleyJSN model | MIT | as above |

## External runtimes (not bundled)

| Component | Used for | Licence |
|---|---|---|
| [ComfyUI](https://github.com/comfyanonymous/ComfyUI) (Windows portable, with native YuE2 and ACE-Step 1.5 nodes) | runs the music models; launched as a separate process | GPL-3.0 |
| [Seed-VC](https://github.com/Plachtaa/seed-vc) | optional vocal timbre matching | **GPL-3.0** |
| PyTorch / torchaudio | separator, hdemucs fallback | BSD-3-Clause |
| OpenAI API | optional text suggestions and thumbnails | OpenAI terms of use |

**About Seed-VC (GPL-3.0).** Seed-VC is *not* included in this repository and
is never downloaded by it. If you configure `seed_vc_dir`, the studio starts
`voice.py` with *Seed-VC's own* Python interpreter in a separate process, and
that worker imports Seed-VC's `inference` module at runtime. If you
redistribute a bundle that includes Seed-VC together with this code, you must
follow GPL-3.0 for that bundle. Without Seed-VC, every other feature works.

**About ComfyUI (GPL-3.0).** ComfyUI is started as an independent program
through its command line and HTTP API. It is not included here.

## Model weights (downloaded by you, never shipped)

| Model | Used for | Licence | Notes |
|---|---|---|---|
| [ACE-Step 1.5 XL Turbo / SFT](https://huggingface.co/Comfy-Org/ace_step_1.5_ComfyUI_files) (incl. Qwen text encoders and VAE as packaged by Comfy-Org) | song generation | **MIT** ([LICENSE](https://github.com/ace-step/ACE-Step-1.5/blob/main/LICENSE)) | commercial use allowed |
| [YuE2 3B](https://huggingface.co/Comfy-Org/YuE2) (from [m-a-p/YuE2-3B](https://huggingface.co/m-a-p/YuE2-3B)) | song generation + ABC score | **CC BY-NC 4.0 + individual-creator permission** ([MODEL_LICENSE](https://github.com/multimodal-art-projection/YuE/blob/main/MODEL_LICENSE)) | individuals may monetize outputs; companies need a commercial licence; no redistribution/sale of weights |
| [Mel-Band RoFormer (KimberleyJSN)](https://huggingface.co/KimberleyJSN/melbandroformer) | vocal separation (default) | **MIT** | |
| torchaudio `hdemucs_high_trained.pt` | vocal separation (fallback) | see [torchaudio docs](https://pytorch.org/audio/stable/generated/torchaudio.pipelines.HDEMUCS_HIGH_MUSDB_PLUS.html) | trained partly on MUSDB18-HQ (research dataset); review before commercial use |
| [Seed-VC](https://huggingface.co/Plachta/Seed-VC) singing checkpoint `DiT_seed_v2_uvit_whisper_base_f0_44k_bigvgan_pruned_ft_ema_v2.pth` | optional timbre matching | GPL-3.0 (as published) | |
| [BigVGAN v2 44 kHz](https://huggingface.co/nvidia/bigvgan_v2_44khz_128band_512x) | Seed-VC vocoder | MIT | |
| [RMVPE](https://huggingface.co/lj1995/VoiceConversionWebUI) `rmvpe.pt` | Seed-VC pitch | MIT | |
| [Whisper small](https://huggingface.co/openai/whisper-small) | Seed-VC content encoder | Apache-2.0 | |
| CAM++ `campplus_cn_common.bin` ([funasr/campplus](https://huggingface.co/funasr/campplus)) | Seed-VC speaker encoder | Apache-2.0 | |

## Demo audio

`docs/demo/*.mp3` are original, lyric-free instrumentals generated with
ACE-Step 1.5 XL (MIT) in this studio. They are released under
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) © 2026 motouchi.
