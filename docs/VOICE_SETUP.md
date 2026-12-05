# Optional: vocal separation and timbre matching

Song generation (YuE2 / ACE-Step) works without anything on this page.
These steps add:

* **Vocal separation** – Mel-Band RoFormer (MIT) in its own venv, with the
  torchaudio hdemucs model as an automatic fallback.
* **Timbre matching** – Seed-VC (GPL-3.0, external) converts the generated lead
  vocal toward a saved reference voice and remixes it with the original backing.

> Only use voices that are your own or that you have explicit permission to use.
> Do not import recordings of commercial voice actors, singers or other people
> without their consent.

All paths below assume the default data folder `.relay_music` inside the repo.
Change it with `data_dir` in `config.json`.

## 1. Mel-Band RoFormer separator

```powershell
$sep = ".relay_music\voice_engine\separator"
py -3.12 -m venv "$sep\venv"
& "$sep\venv\Scripts\python.exe" -m pip install torch --index-url https://download.pytorch.org/whl/cu128
& "$sep\venv\Scripts\python.exe" -m pip install -r requirements-separator.txt
New-Item -ItemType Directory -Force "$sep\models" | Out-Null
curl.exe -L -o "$sep\models\MelBandRoformer.ckpt" https://huggingface.co/KimberleyJSN/melbandroformer/resolve/main/MelBandRoformer.ckpt
```

Set `RELAY_SEPARATOR=hdemucs` to force the fallback.

## 2. Seed-VC (external, GPL-3.0)

1. Choose a folder outside this repo, e.g. `C:\tools\seedvc`.
2. Put the Seed-VC source in `C:\tools\seedvc\seed-vc-main` (clone
   <https://github.com/Plachtaa/seed-vc>) and create its venv at
   `C:\tools\seedvc\venv` following Seed-VC's README. The venv also needs
   `soundfile`, `scipy`, `pyyaml` and a CUDA build of `torch`/`torchaudio`.
3. Inside `seed-vc-main`, make sure these exist (Seed-VC downloads them on
   first run): `campplus_cn_common.bin` and
   `checkpoints\hf_cache\models--openai--whisper-small\snapshots\<rev>\`.
4. Put the shared models under `.relay_music\voice_engine\models\`:

   ```text
   hdemucs_high_trained.pt                       (torchaudio HDEMUCS_HIGH_MUSDB_PLUS)
   seed\DiT_seed_v2_uvit_whisper_base_f0_44k_bigvgan_pruned_ft_ema_v2.pth
   seed\config_dit_mel_seed_uvit_whisper_base_f0_44k.yml   (both from Plachta/Seed-VC)
   vocoder\config.json, vocoder\bigvgan_generator.pt       (nvidia/bigvgan_v2_44khz_128band_512x)
   rmvpe\rmvpe.pt                                          (lj1995/VoiceConversionWebUI)
   ```

5. Point the studio at it in `config.json`:

   ```json
   { "seed_vc_dir": "C:\\tools\\seedvc" }
   ```

   or set `seed_vc_source` / `seed_vc_python` individually.

The studio shows timbre features as unavailable until every file is found.
Conversion settings can be overridden with
`.relay_music\voice_engine\conversion-defaults.json`, e.g.
`{"diffusion_steps": 30, "inference_cfg_rate": 0.7, "fp16_diffusion": false}`.
