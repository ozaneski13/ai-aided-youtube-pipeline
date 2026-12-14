# Hardware and model choices

This pipeline was built and tested on **one Windows 11 PC with an NVIDIA RTX 5080 (16 GB VRAM) and 32 GB of system
RAM**, usually with a game and a browser open at the same time (they held about 5 GB of VRAM). The models in
[models.md](models.md) were picked because they fit *that* machine. They are not a hard requirement.

- With **more VRAM** you can use larger models for better pictures and motion.
- With **less VRAM** you can use smaller models, lower settings, the CPU, or a rented GPU.

Every stage loads its models alone and frees the card before the next stage starts, so what matters is the largest
single stage, not the sum of all models. Whole-card VRAM peaked at 14 to 15.5 GB on the test PC, including the other
programs.

Nothing below other than the "used now" column was run in this project. VRAM figures are quoted from model cards or
the research notes in `research/`; where no reliable figure exists, the text says "check the model card". Try a
swap on one episode (see [running-and-outputs.md](running-and-outputs.md)) before you schedule it.

## Summary

| Role | Used now (16 GB) | More VRAM (24 GB, 48 GB+) | Less VRAM (8 to 12 GB, CPU, cloud) |
|---|---|---|---|
| Stills | FLUX.2 klein 4B, fp8 weights, fp4 text encoder | FLUX.2 klein 9B, FLUX.2 [dev], Qwen-Image-Edit-2511 | klein 4B at smaller sizes; fp8 file |
| Motion clips | Wan 2.2 TI2V-5B | Wan 2.2 I2V-A14B pair (+ 4-step LoRAs) | 5B with fp8 weights, fewer clips or none |
| Voices | VoxCPM2 | VoxCPM2 with `optimize=True` (faster, not tried) | VoxCPM2 still (about 6 GB peak); see below |
| Music | ACE-Step 1.5 turbo | ACE-Step 1.5 non-turbo variants | ACE-Step 1.5 turbo (card: under 4 GB) |
| Speech check, subtitles | faster-whisper large-v3 (int8_float16) | same | faster-whisper medium or small, or CPU |
| Visual check | Qwen3.5-4B | Qwen3.5-9B, Qwen3-VL-8B or 32B | Qwen3-VL-2B, or turn the stage off |
| Clip upscaling | Real-ESRGAN animevideov3 | same | `lanczos` (no model) |
| Story writing | Claude (cloud, subscription) | any LLM, see [story-ai.md](story-ai.md) | a local LLM or writing by hand |

## Settings to try before you swap a model

These live in `config/pipeline.json` and need no code change:

| Key | Effect |
|---|---|
| `wan.max_clips` | Motion clips per episode (8). Clips are about 60 % of the machine time. `0` gives an episode of stills with camera moves only. |
| `wan.width`, `wan.height`, `wan.frames`, `wan.steps` | Clip size, length and quality against time and VRAM. |
| `wan.weight_dtype` | Not in the file by default; `graphs.wan_i2v()` reads it. `"fp8_e4m3fn"` halves the 5B model's weights in VRAM (quality effect not measured). |
| `klein.shot_width`, `klein.shot_height`, `klein.steps` | Still size and steps. Measured: 1088x1920 took 14.6 s and 1248x2208 16.2 s per shot with three reference images. |
| `comfy.reserve_vram_gb` | VRAM ComfyUI leaves free for other programs (1.5). Raise it if you use the PC while it runs. |
| `render.clip_upscale` | `esrgan` or `lanczos` (no upscaling model needed). |
| `visual.rounds` | Remake rounds of the visual check (3). |

Two limits are written in code and matter on smaller cards:

- **The memory gate** (`common.memory_gate`, default 10 GiB free VRAM before a ComfyUI stage or the visual judge
  loads; `stage_tts.py` asks for 7 GiB). On an 8 GB card the gate never opens: after 30 minutes the stage gives up
  and the morning run reports a machine deferral. Lower `min_vram_gb` to what your card can free.
- **ComfyUI's start flags** in `scripts/comfy_client.py` (`--reserve-vram`, `--disable-pinned-memory`, `--cache-ram 3`).
  `research/comfyui.md` lists the memory flags of the pinned ComfyUI version (for example `--novram`,
  `--disable-dynamic-vram`).

## Stills

**Used now: FLUX.2 klein 4B.** A distilled model that needs only 4 steps, takes several reference images (the
character sheets and location plates) so faces and rooms stay the same, and is Apache-2.0. Black Forest Labs says it
"fits in ~13GB VRAM" ([model card](https://huggingface.co/black-forest-labs/FLUX.2-klein-4B)); with fp8 weights and
the fp4 text encoder it fit next to the other programs. Measured: about 7 s per shot with no reference image and 15 to
16 s with two or three.

**More VRAM.**
- *FLUX.2 klein 9B.* Same graph; it needs the Qwen3-8B text encoder instead of the 4B one (`research/flux2-klein.md`).
  Its license is **non-commercial** (see the 4B model card), so it does not suit a monetized channel.
- *FLUX.2 [dev].* 32B parameters, multi-reference editing, gated, **FLUX Non-Commercial License**. Its card points to
  4-bit quantized loading on an RTX 4090 or 5090; full precision needs far more. Check the
  [model card](https://huggingface.co/black-forest-labs/FLUX.2-dev).
- *Qwen-Image-Edit-2511.* 20B parameters, Apache-2.0, several input images and better character consistency per its
  [model card](https://huggingface.co/Qwen/Qwen-Image-Edit-2511). No VRAM figure on the card: check it and the
  ComfyUI template for that model.

**Less VRAM.** Stay on klein 4B and lower `klein.shot_width`/`shot_height`. Black Forest Labs also publishes an fp8
file (`flux-2-klein-4b-fp8.safetensors`, about 3.8 GB, see `research/flux2-klein.md`); the pipeline gets the same
effect at load time with `"weight_dtype": "fp8_e4m3fn"`. Below 12 GB, expect ComfyUI to offload to RAM and run slower
(not measured here).

**What to change.**
- Same graph (klein 9B or another klein file): `config/pipeline.json` `klein.unet`, `klein.text_encoder`,
  `klein.vae`; add the files to `manifest.json` under `main` (with `repo`, `file`, `dest`) and run
  `fetch_models.py --ids <id>`.
- Another model family: add a graph function next to `klein()` in `scripts/graphs.py` and call it at the single call
  site in `scripts/stage_images.py` (`graphs.klein(...)` in `make()`). Its output node must be called `save` and write
  one PNG. Take node names from ComfyUI's built-in template for that model. The prompts in the series
  (`series.json` `style`, `series/vows/story/prompt_rules.md`) were tuned for klein and may need new wording.

## Motion clips (image to video)

**Used now: Wan 2.2 TI2V-5B** at 704x1280, 97 frames, 20 steps, 24 fps. It is the Wan 2.2 model that suits a
single consumer card: ComfyUI says it "should fit well on 8GB vram with the ComfyUI native offloading"
([ComfyUI guide](https://docs.comfy.org/tutorials/video/wan/wan2_2)). Measured: about 63 seconds of compute per second
of motion, 25 to 35 minutes per episode for 8 clips.

**More VRAM: the Wan 2.2 I2V-A14B pair** (a high-noise and a low-noise expert). Better motion, but heavier: the
official script needs "at least 80GB VRAM" on one GPU ([model card](https://huggingface.co/Wan-AI/Wan2.2-I2V-A14B));
ComfyUI runs the fp8 files with offloading. The fp8 experts are 13.3 GB each plus the 6.3 GB text encoder. On the
16 GB / 32 GB RAM test PC this was judged not practical (heavy paging, `research/wan22-i2v.md`). Plan on 24 GB of VRAM
and 64 GB of RAM as a reasonable start, more for fp16; this is an estimate, not a measurement. The 4-step lightx2v
LoRAs cut the steps a lot: ComfyUI's template note gives about 536 s at 20 steps against about 97 s with the LoRAs,
for one 640x640, 81-frame clip on a 24 GB RTX 4090D (quoted in `research/wan22-i2v.md`).

**Less VRAM.** Keep the 5B model and add `"weight_dtype": "fp8_e4m3fn"` to the `wan` section, lower `wan.frames` or
`wan.width`/`height`, or lower `wan.max_clips` (clips go to the highest-ranked shots first; the rest get camera moves).
GGUF quantized files of the 5B model exist but need the ComfyUI-GGUF custom node, which this project does not use
(`research/wan22-i2v.md`).

**What to change for the 14B pair.**
- The files are already in `manifest.json` under `alternates` (`wan22-i2v-14b-high`, `wan22-i2v-14b-low`, the two
  LoRAs and `wan21-vae`): `fetch_models.py --set alternates`.
- Write a new graph in `scripts/graphs.py` and call it from `stage_i2v.py` (`graphs.wan_i2v(...)` in `make()`). The
  14B graph is different: two `UNETLoader`s, `WanImageToVideo` instead of `Wan22ImageToVideoLatent`, two
  `KSamplerAdvanced` nodes that split the steps, and the Wan 2.1 VAE. `research/wan22-i2v.md` (Q5) has a full API
  graph. Keep the output node named `save`.
- The 14B template runs at 16 fps; the render plays clip frames at 24 fps (`common.FPS`), so motion would play faster
  unless you interpolate or change frame counts. Frame lengths must stay of the form 4n+1.

## Voices (text to speech)

**Used now: VoxCPM2.** It can design a voice from a text description and then clone it for every line, in several
languages, and is Apache-2.0. Measured peak 5.8 GiB on the GPU, 1.55 x real time including the transcription check.
It runs in `.venv-tts` with its own torch build.

**More VRAM.** VoxCPM2 is not the bottleneck. `stage_tts.py` loads it with `optimize=False`; the VoxCPM README says
torch.compile makes it faster (not tried on Windows here).

**Less VRAM.** VoxCPM2 already fits about 6 to 8 GB (`research/tts-asr.md`). For CPU-only machines or very small
cards a different TTS model is needed, and few small models can design *and* clone voices. Options and what you lose:
- *Chatterbox* (in `manifest.json` alternates, MIT, watermarked output, retired by its authors in August 2026):
  clones from a reference clip but cannot design one from text.
- *Kokoro-82M* (Apache-2.0, very small): fixed preset voices, no cloning; check the model card for its languages.

**What to change.** Replace the `Speaker` class in `scripts/stage_tts.py`. The rest of the stage needs
`say(text, seed, ref=None, ref_text=None)` to return a mono float32 waveform and `self.sr` to give its sample rate.
Voice design is done in `make_voice()`; a model without design needs a reference clip per character instead (put it
where `make_voice()` writes `runs/<series>/voices/<lang>/`). A new model with other dependencies may need its own
virtual environment (see `scripts/setup_envs.sh`).

## Music

**Used now: ACE-Step 1.5 turbo** (all-in-one checkpoint, 8 steps) through ComfyUI. About 29 s per try for a 204 s
track. Its authors say it "runs locally with less than 4GB of VRAM"
([model card](https://huggingface.co/ACE-Step/Ace-Step1.5)), so it suits smaller cards too.

**More VRAM / more quality.** The ACE-Step 1.5 card lists non-turbo variants (`base`, `sft`, 50 steps, with CFG) and
larger planner LMs (0.6B, 1.7B, 4B). Whether ComfyUI all-in-one files exist for each: check the
`Comfy-Org/ACE-Step-1.5` repository.

**What to change.** The checkpoint name and the sampler settings are written in `graphs.ace_step()`. The stage
rejects a track with silence inside the episode and tries another seed (up to 5 times); 3 of 4 tracks failed that on
the first episode, so a better model also saves time.

## Speech check and subtitles (ASR)

**Used now: faster-whisper large-v3** on the GPU in `int8_float16`. It checks every spoken take, gives the word timing
for burned-in captions and transcribes the final mix in the check stage. If the GPU load fails, `stage_tts.py` falls
back to the CPU (`int8`, 8 threads) on its own.

**Less VRAM.** Smaller sizes exist, such as `Systran/faster-whisper-medium` and `Systran/faster-whisper-small`
(MIT). They are faster and lighter but hear names and Turkish less well, so more takes may be wrongly flagged as
mismatched. Turbo conversions of large-v3 also exist; check the model card before you use one.

**What to change.** The model path is written in the `Checker` class of `scripts/stage_tts.py` (it looks for
`models--Systran--faster-whisper-large-v3` in `~/.cache/huggingface/hub`). Download another size the same way as in
[setup.md](setup.md) step 4 and change that path. The match tolerance is `allowed_errors()` in the same file.

## Visual check

**Used now: Qwen3.5-4B**, a small vision-language model in bfloat16 through transformers. It caught 10 of 15 obvious
defects in a labelled test set and flagged 15 % of clean images (see [costs-and-limits.md](costs-and-limits.md)).

**More VRAM.** A larger judge should catch more. `Qwen3.5-9B` exists (it is named on the
[Qwen3.5-4B card](https://huggingface.co/Qwen/Qwen3.5-4B)); the Qwen3-VL family has 8B and 32B instruct models. For
scale: Claude, judging blind, caught 13 of 15 in the same test, but a cloud judge was not wired in.

**Less VRAM.** `Qwen3-VL-2B-Instruct` (check its model card), or turn the stage off. Turning it off is a code change:
the check stage refuses an episode without a visual verdict (`expect("visual check", ...)` in `stage_check.py`, reading
`common.visual_verdict()`), so you would drop that check and remove `visual` from `STAGES` in `night_run.py`. Without
it, more defects reach YouTube.

**What to change.** The judge is any Hugging Face model that loads with `AutoModelForImageTextToText` (or the
architecture named in its `config.json`). Download it into `models/vlm/<name>` (add an entry to `manifest.json` under
`qa`, like the `qwen3-vl-4b` backup judge) and set `config/pipeline.json` `visual.model` to that folder. The judge
prompt and the reply parser are in `scripts/qa_visual.py`; a model that answers in another format needs `parse_reply()`
adjusted. Also lower the memory gate for this stage if your card is small (`common.memory_gate()` is called in
`VlmJudge.__init__`).

## Clip upscaling

**Used now: Real-ESRGAN `realesr-animevideov3`**, tiny (0.01 GB), on the GPU. Clips are made at 704x1280 and scaled
to 1080x1920. On weak hardware set `render.clip_upscale` to `lanczos`: no model, a little less sharp.

## Non-NVIDIA GPUs, CPU only, and other operating systems

As written the pipeline is NVIDIA-only: the torch builds are CUDA (cu130, cu128), models are moved to `cuda` in
`stage_tts.py`, `qa_visual.py` and `stage_render.py`, the memory gate reads `nvidia-smi`, and every video encode uses
`h264_nvenc` (`stage_render.py`, `compilation.py`). On AMD or Intel you would change the torch install in
`scripts/setup_envs.sh`, the device strings, and the encoder (for example to `libx264`, which is slower). A CPU-only
machine can run the ASR and the render, but stills and clips on the CPU are far too slow for a daily schedule.

Windows-specific parts (Task Scheduler, `pythonw.exe`, `.venv/Scripts/` paths, the job object in
`common.tie_to_parent`, the Segoe UI Black font) are listed in [setup.md](setup.md). Porting to Linux has not been
tried.

## Cloud GPUs and hosted APIs

- **A rented GPU** (24 to 80 GB cards by the hour) lets you run the bigger models above. The scheduled morning run
  expects a Windows machine that is on at 06:00, so on a Linux cloud box you would need to port the Windows parts
  and schedule with cron instead.
- **Hosted inference APIs** for image, video, speech and music models exist. A stage only has to leave the same
  files behind (stills as PNG under `runs/<series>/<ep>/stills/`, clip frames as `f_NNNN.png` under `clips/<shot>/`,
  and so on), so you could replace the ComfyUI call in one stage with an HTTP call. This sends your prompts and
  reference images to that provider, costs money per image or second of video, and is not something this project
  tried.

## Quality, speed and render time

Every swap changes the timings in [costs-and-limits.md](costs-and-limits.md). A larger model usually means better
pictures and slower runs; a distilled or quantized one, the opposite. Three episodes a day took 2.5 to 3 hours on
the test PC; if your setup needs much more, lower `wan.max_clips` first, then sizes and steps. The morning run gives
the night at most 6 hours (`--night-hours`) inside a 9.5-hour budget (`--total-hours`); raise those if you choose
slower models, and keep them under the Task Scheduler's 10-hour limit (see [scheduling.md](scheduling.md)).
