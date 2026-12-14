# Cross-lane critic (2026-12-05)

Inputs: comfyui.md, flux2-klein.md, wan22-i2v.md, tts-asr.md, post.md. About 25 web reads, all primary sources
(ComfyUI tag v0.47.0, VoxCPM tag 2.0.3, FFmpeg release/9.0, PyPI, download.pytorch.org, NVIDIA, HF API, GitHub API).
Scope from the owner: run the trial in English only (English TTS line, `language: "en"` for ACE-Step, English Wan prompts).

## (a) Corrections

1. **tts-asr: `seed=` does not exist in voxcpm 2.0.3 (the PyPI pin).** The 2.0.3 `_generate()` has no `seed`
   parameter. Seed support came in PR #327, merged 2026-06-29, after 2.0.3 (2026-05-11). Every `model.generate(..., seed=N)` call in the notes
   raises a TypeError. Fix: drop `seed=` and before each call set `torch.manual_seed(N); torch.cuda.manual_seed_all(N); np.random.seed(N); random.seed(N)`.
   Whether this matches main's seed behaviour is UNVERIFIED. The other option is to install a main commit after 2026-06-29 from git.
   The same applies to `voxcpm ... --seed` on the CLI (UNVERIFIED for 2.0.3).
   Source: https://raw.githubusercontent.com/OpenBMB/VoxCPM/2.0.3/src/voxcpm/core.py ; commits https://api.github.com/repos/OpenBMB/VoxCPM/commits?path=src/voxcpm/core.py
   (`from_pretrained(hf_model_id=<local dir>, load_denoiser, cache_dir, local_files_only, optimize, device)` is correct in 2.0.3;
   a local dir skips snapshot_download. `tts_model.sample_rate` exists. The triton-missing path does fall back to eager.)
2. **post: resizing the x4 output to 1080x1920 stretches the image.** 704x1280 (0.550) is not 9:16 (0.5625), so a straight resize distorts it by about 2.3 %.
   Wrong: `F.interpolate(y, size=(1920,1080))` and `ImageScale 1080x1920 crop "disabled"`. Right: scale to the full 1080 width (1080x1964),
   then centre-crop to 1920 high. In ComfyUI use `ImageScale ... "crop": "center"`. Source: Wan 720p sizes `1280*704`/`704*1280`,
   https://raw.githubusercontent.com/Wan-Video/Wan2.2/main/README.md ; ImageScale inputs `image,upscale_method,width,height,crop` (nodes.py v0.47.0).
3. **comfyui: the Klein skeleton uses 1088x1920, but Wan needs 704x1280.** `Wan22ImageToVideoLatent` resizes the start image with a centre crop to the
   latent size, so a 1088x1920 still loses its sides. Right: render every still that feeds Wan at 704x1280, as the flux lane does.
   Source: https://raw.githubusercontent.com/Comfy-Org/ComfyUI/v0.47.0/comfy_extras/nodes_wan.py
4. **wan22-i2v: drop `--disable-smart-memory` from the launch line.** It unloads models after every prompt. That forces a DiT and text-encoder reload
   for every Klein still and breaks the flux lane's "batch shots, TE cached" plan. Right: leave it off, and between phases POST `/free` or restart the
   process (see the order below). Source: https://raw.githubusercontent.com/Comfy-Org/ComfyUI/v0.47.0/comfy/cli_args.py
5. **wan22-i2v: SaveImage frame numbering continues across runs.** The pattern `<prefix>_00001_.png` is correct (nodes.py), but
   `get_save_image_path` starts at max(existing counter)+1 for the same prefix. A retried shot therefore writes `_00098_` onward, and
   `ffmpeg -i shot_001_%05d_.png` would re-encode the stale frames from the first run. Right: use a unique prefix per attempt (`wan/shot_001_a2`), or build the list from
   `/history` outputs. Source: https://raw.githubusercontent.com/Comfy-Org/ComfyUI/v0.47.0/folder_paths.py
6. **post: the model paths are wrong under the comfyui launch line.** Wrong: `ComfyUI/models/upscale_models/...`, `ComfyUI/models/checkpoints/...`.
   With `--base-directory comfy_data`, ComfyUI/models is not the models root. Right: one root,
   `<REPO>/models/{diffusion_models,text_encoders,vae,checkpoints,upscale_models}`, through
   `ComfyUI/extra_model_paths.yaml`. That file is auto-loaded regardless of `--base-directory` (`apply_custom_paths`, main.py v0.47.0).
   Source: https://raw.githubusercontent.com/Comfy-Org/ComfyUI/v0.47.0/main.py
7. **post: the Python upscale and Ken Burns code has no venv and pulls in risky dependencies.** spandrel needs torchvision, and cv2 is never installed.
   Installing spandrel into `.venv-tts` would pull torchvision from PyPI, which can replace torch+cu128 with a CPU build. Right: run these scripts with
   the ComfyUI venv. spandrel is already in its requirements.txt and torchvision 0.29.1+cu130 is installed there. Add only
   `uv pip install opencv-python-headless`, then re-check `torch.__version__`. Source: https://raw.githubusercontent.com/Comfy-Org/ComfyUI/v0.47.0/requirements.txt
8. **flux2-klein: the template-package pin comes from master, not the tag.** Wrong: `comfyui-workflow-templates==0.11.126`. Right at tag v0.47.0:
   `==0.11.123`. Install from the tag's requirements.txt, not by hand. Source: the requirements.txt above.
9. **comfyui and flux2-klein: driver support for CUDA 13 is now verified.** NVIDIA's minor-version table: 13.x needs driver >= 580,
   so 621.01 qualifies. cu130 is the primary path; cu128 stays the fallback. Source: https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html
10. **comfyui: the cu128 fallback pair is verified.** `torchvision==0.26.0+cu128` exists for cp313 win_amd64. The cu130 pair is also verified:
    `torch 2.14.1+cu130` cp313, and `torchvision 0.29.1+cu130` requires `torch>=2.14.0`.
    Source: https://download.pytorch.org/whl/cu130/torch/ , https://download.pytorch.org/whl/cu128/torchvision/
11. **tts-asr: faster-whisper must stay in a cu128 (CUDA 12) venv.** ctranslate2 4.9.2's Windows wheel needs `cublas64_12.dll`. The torch Windows wheel
    declares no nvidia-* dependencies (metadata checked), so its CUDA libraries are bundled in torch/lib. A cu130 torch would bundle cuBLAS 13 instead,
    so the "torch/lib on PATH" trick works only in the cu128 venv. Do not move ASR into the ComfyUI venv.
    Source: https://download.pytorch.org/whl/cu128/torch-2.11.0%2Bcu128-cp312-cp312-win_amd64.whl.metadata
12. **post: four UNVERIFIED items are now verified in FFmpeg release/9.0 (9.0.3).** `amix` has `normalize`. The loudnorm JSON keys are
    `input_i,input_tp,input_lra,input_thresh,target_offset`, and both `measured_I` and `measured_i` spellings exist. sidechaincompress threshold, ratio, attack, release and knee
    are valid and in range. The nvenc options `preset p7, tune hq, rc vbr, rc-lookahead, spatial-aq, temporal-aq, multipass fullres, b_ref_mode, cq` all exist.
    Source: https://raw.githubusercontent.com/FFmpeg/FFmpeg/release/9.0/libavfilter/af_loudnorm.c (also af_amix.c, nvenc_h264.c)

Also verified, with no change needed: every input name in the Klein (a)/(b1)/(b2), Wan 5B, Wan 14B and ACE-Step API graphs matches v0.47.0. That covers CFGGuider, KSamplerSelect,
RandomNoise, SamplerCustomAdvanced, CLIPTextEncode, ConditioningZeroOut, VAEDecode/Encode/DecodeTiled, SaveImage, LoadImage, KSampler(Advanced),
CLIPLoader (`flux2` and `wan` are in the type list), UNETLoader, Flux2Scheduler, EmptyFlux2LatentImage, ReferenceLatent, ImageScaleToTotalPixels (`resolution_steps` default 1),
Wan22ImageToVideoLatent (width/height step 32, length step 4), WanImageToVideo, ModelSamplingSD3, ModelSamplingAuraFlow (optional `sampling`), TextEncodeAceStepAudio1.5
(enums and ranges as in post.md), EmptyAceStep1.5LatentAudio, VAEDecodeAudio, SaveAudio, UpscaleModelLoader and ImageUpscaleWithModel. Also: `/upload/image` field `image` with `overwrite` "true"/"1";
`/free` body `{"unload_models","free_memory"}`; HF repos and file names for Klein (ungated, apache-2.0), Wan 2.2 5B, umt5 fp8, wan2.2_vae and ACE AIO (10.03 GB);
issues #17578/#17606/#18019/#17609/#17325 are open and #16490 is closed; faster-whisper 1.2.1 calls `av.open(..., metadata_errors=...)` and PyAV 19 removed that argument (so `av<19` is right).

## Conflicts and the venv split
- **Venv A, ComfyUI**: py3.13, torch 2.14.1+cu130, tv 0.29.1, plus opencv-python-headless for the post scripts.
  **Venv B, TTS/ASR**: py3.12, torch 2.11.0+cu128, torchaudio 2.11.0, voxcpm, faster-whisper, ct2>=4.9.1, av<19.
  They cannot be merged: VoxCPM's README says Python <3.13, and ct2 needs cuBLAS 12 while cu130 ships cuBLAS 13. Chatterbox, if ever used, gets its own venv C.
- The launch flags differ across lanes (`--reserve-vram 5` / `5.5`; wan adds `--fast-disk --disable-smart-memory`). Use the consolidated line below.
- Phase switch: the comfyui lane uses POST `/free`, the flux lane restarts the process (#17325 memory growth). Restart. It is cheap and also clears the aimdo state.
- Templates package: 0.11.123 (tag) vs 0.11.126 (master); see correction 8.
- Wan clip length: the template uses 121, the wan lane 97. Use 97 for the series and 33 for the first smoke test.

## (b) Consolidated order of operations

0. Preflight (read-only): `nvidia-smi` (driver >= 580); free disk >= 50 GB; `ffmpeg -hide_banner -encoders | findstr nvenc`;
   `ffmpeg -hide_banner -filters` must list `ass` and `subtitles` (libass in this build is UNVERIFIED); `ffmpeg -h filter=amix`.
1. ComfyUI (venv A): `git clone --depth 1 --branch v0.47.0 https://github.com/Comfy-Org/ComfyUI.git`, then `uv venv --python 3.13 .venv`.
   Install torch first: `uv pip install "torch==2.14.1+cu130" "torchvision==0.29.1+cu130" --index-url https://download.pytorch.org/whl/cu130`.
   Then `uv pip install -r requirements.txt` (no `-U`). Check that it prints `2.14.1+cu130 13.0 ... RTX 5080`.
2. Models: create `ai-dizi/models/...` and write `ComfyUI/extra_model_paths.yaml` (comfyui.md Q2). Download Klein
   (`flux-2-klein-4b`, `qwen_3_4b_fp4_flux2`, plus `qwen_3_4b` for an A/B, and `flux2-vae`), Wan (`wan2.2_ti2v_5B_fp16`, `umt5_xxl_fp8_e4m3fn_scaled`, `wan2.2_vae`),
   `checkpoints/ace_step_1.5_turbo_aio.safetensors`, and `upscale_models/realesr-animevideov3.pth`. Keep the files flat, with no subfolders.
3. Launch (a watchdog restarts the server and resubmits after a crash, #17606):
   `.venv/Scripts/python.exe main.py --listen 127.0.0.1 --port 8188 --disable-auto-launch --base-directory <ai-dizi>/comfy_data
   --disable-pinned-memory --reserve-vram 5.5 --cache-ram 3 --offline --log-stdout --disable-product-tips`.
   Do not pass `--fast`, `--lowvram`, `--disable-smart-memory` or `--use-ck-attention`. Add `--fast-disk` only if RAM commit spikes. Check that the log has no
   "PyTorch CUDA versions below 13.0" warning and shows "DynamicVRAM support detected and enabled".
4. Smoke 0: GET `/system_stats`. Then GET `/object_info/<Class>` for every class in the graphs and diff the input names (one script).
   Check that `/models/diffusion_models` lists exact file names.
5. Smoke 1 (Klein): T2I 704x1280 with the fp4 TE and `weight_dtype fp8_e4m3fn`. Time it cold and warm. Next, a one-ref edit (b1). Send 2 prompts in a row (#17609 check).
6. Restart ComfyUI. Smoke 2 (Wan 5B I2V): the Klein still goes in through `/upload/image` and is wired to `start_image`. Use length 33, VAEDecodeTiled, SaveImage with a unique prefix.
   Time it. If that works, run 97 frames and budget the series from that time. Encode frames: `ffmpeg -framerate 24 -i <prefix>_%05d_.png` plus the nvenc flags from post.md Q2.
7. Restart ComfyUI. Smoke 3 (ACE-Step): post.md graph with `seconds`/`duration` 30, `[Instrumental]`, `language "en"`. Then stop ComfyUI.
8. TTS (venv B): `uv venv .venv-tts --python 3.12`. Install torch/torchaudio 2.11.0 from cu128 first, then voxcpm 2.0.3, setuptools, faster-whisper 1.2.1,
   ct2>=4.9.1,<5 and av<19. Re-check torch. Download VoxCPM2 to `models/VoxCPM2`. Generate one English sentence with `optimize=False, load_denoiser=False`,
   and seed manually (correction 1). Prepend torch/lib to PATH, then transcribe with large-v3 float16 and compute WER.
9. Post (venv A, ComfyUI stopped or after `/free`): upscale one still with spandrel, then width-fit and centre-crop to 1080x1920 (correction 2).
   Make a 3 s Ken Burns clip piped to nvenc. Burn a test frame with ASS using a relative path (cwd = episode folder). Duck, run two-pass loudnorm, mux,
   then check with `ebur128` that the result is about -14 LUFS.

## (c) Still UNVERIFIED
- SaveVideo prompt validation with a plain `"format":"mp4"`. Nested keys are `format.codec` and below (`finalize_prefix` joins with "."). Keep SaveImage plus ffmpeg.
- `ReferenceMultiLatent` API encoding (resolution DynamicCombo, Autogrow `images`). Keep the ReferenceLatent chain.
- Whether `cublas64_12.dll` is actually in torch 2.11 cu128 `torch/lib` (the lane's listing command settles it; fallback is `nvidia-cublas-cu12`).
- Whether the manual seeding gives reproducible takes in VoxCPM 2.0.3. Whether the parenthesised voice-design prefix behaves the same in 2.0.3 as in main's README.
- What `--reserve-vram` means under DynamicVRAM (headroom vs. total) with about 5 GB held by other apps. Whether `--disable-dynamic-vram` avoids the aimdo crash.
- All timings on 16 GB (Klein, Wan 97 frames, ACE, VoxCPM eager, Real-ESRGAN fp16 `.half()`), and the quality of the fp4 TE vs bf16.
- Absolute-path escaping for `subtitles=` on this build, the duck values, Shorts safe zones, and the license of the Wan Turbo checkpoint.
