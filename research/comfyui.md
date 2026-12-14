# Lane: ComfyUI from source, headless over HTTP (researched 2026-12-05)

All facts read today from the v0.47.0 tag unless marked UNVERIFIED.
Code base URL used below: `RAW=https://raw.githubusercontent.com/Comfy-Org/ComfyUI/v0.47.0`

## Q1. Release, clone, license, install

- Latest stable: **v0.47.0**, published 2026-12-02 (v0.46.0 2026-11-18). Source: https://api.github.com/repos/comfyanonymous/ComfyUI/releases
- Repo moved to **https://github.com/Comfy-Org/ComfyUI** (old comfyanonymous URL redirects). License **GPL-3.0**. Default branch `master`.
- Python: README says "Python 3.12 to 3.14 are recommended"; docs/installation.md: "Python 3.13 is very well supported". Use **3.13**. pyproject `requires-python >=3.10`. ($RAW/README.md, $RAW/docs/installation.md)
- requirements.txt lists `torch`, `torchvision` unpinned, plus pinned `comfyui-frontend-package==1.59.15`, `comfyui-workflow-templates==0.11.123`, `comfyui-embedded-docs==0.5.18`, `comfy-aimdo==0.6.0`, `comfy-kitchen==0.2.42`, `av>=17.1.0`, `transformers>=4.50.3` ... ($RAW/requirements.txt). Win wheels exist for comfy-aimdo 0.6.0 (cp39-abi3-win_amd64) and comfy-kitchen 0.2.42 (PyPI JSON).
- **torch 2.11.0+cu128 will run but is not what ComfyUI wants:**
  - docs/installation.md: "Using a cu130 or above version of pytorch is required on Nvidia 20 series and above"; official command uses `--extra-index-url https://download.pytorch.org/whl/cu130`.
  - `comfy/model_management.py` `cuda_version_warning()`: if `torch.version.cuda` major < 13 and capability >= 7.5 it logs "Performance will be terrible with PyTorch CUDA versions below 13.0". It is a warning, not a hard stop.
  - DynamicVRAM needs torch >= 2.8 ("2.12+ is recommended") — main.py line ~295.
- Wheels available today (download.pytorch.org index, cp313 win_amd64): cu130 has torch 2.9.0 … **2.14.1**, torchvision up to **0.29.1**; cu132 has torch up to 2.15.0. PyPI latest torch = 2.15.0 (2026-10-28).
- Recommended (cu130). Driver 621.01 should support CUDA 13.x (UNVERIFIED: minimum driver for CUDA 13.0 is ~580).

```bash
cd <REPO>
git clone --depth 1 --branch v0.47.0 https://github.com/Comfy-Org/ComfyUI.git
cd ComfyUI
uv venv --python 3.13 .venv
PY=.venv/Scripts/python.exe
# step 1: torch in its own step (cu130 = what ComfyUI asks for)
uv pip install --python $PY "torch==2.14.1+cu130" "torchvision==0.29.1+cu130" --index-url https://download.pytorch.org/whl/cu130
# fallback if cu130 misbehaves (warning "PYTORCH CUDA VERSION BELOW 13.0" will appear, slower):
# uv pip install --python $PY "torch==2.11.0+cu128" "torchvision==0.26.0+cu128" --index-url https://download.pytorch.org/whl/cu128   (tv 0.26 pairing UNVERIFIED)
# step 2: the rest; torch already satisfied, uv will not replace it (no --upgrade)
uv pip install --python $PY -r requirements.txt
$PY -c "import torch;print(torch.__version__, torch.version.cuda, torch.cuda.get_device_name(0))"   # must print +cu130 / 13.0 / RTX 5080
```
Pitfall: never `uv pip install -U -r requirements.txt` — unpinned `torch` could be swapped for the PyPI CPU wheel. Re-check torch.__version__ after any install.

## Q2. Launch flags (comfy/cli_args.py, main.py at v0.47.0)

```bash
cd <REPO>/ComfyUI
.venv/Scripts/python.exe main.py --listen 127.0.0.1 --port 8188 --disable-auto-launch \
  --base-directory <REPO>/comfy_data \
  --output-directory <REPO>/comfy_data/output \
  --input-directory  <REPO>/comfy_data/input \
  --disable-pinned-memory --reserve-vram 5.5 --cache-ram 3 \
  --offline --log-stdout --disable-product-tips
```
- `--listen` default `127.0.0.1`; bare `--listen` = `0.0.0.0,::` (do not). `--port` default 8188.
- Browser auto-launch is OFF unless `--auto-launch` or `--windows-standalone-build`; `--disable-auto-launch` forces off.
- `--base-directory`: root for models, custom_nodes, input, output, temp, user. `--output-directory`, `--input-directory`, `--temp-directory`, `--user-directory`, `--models-directory` each override it. `--extra-model-paths-config PATH [PATH..]` loads extra yaml(s); a file named `extra_model_paths.yaml` in the ComfyUI folder is auto-loaded (per example file header "Rename this to extra_model_paths.yaml and ComfyUI will load it").
- extra_model_paths.yaml (format from `$RAW/extra_model_paths.yaml.example`):
```yaml
aidizi:
  base_path: <REPO>/models/
  is_default: true
  diffusion_models: diffusion_models/
  text_encoders: text_encoders/
  vae: vae/
  loras: loras/
  checkpoints: checkpoints/
  upscale_models: upscale_models/
```
- Memory flags, what the code does today:
  - **DynamicVRAM (comfy-aimdo) is ON by default on Nvidia** (`enables_dynamic_vram()` is true unless `--disable-dynamic-vram`, `--highvram`, `--gpu-only`, `--novram`, `--cpu`). Log line: "DynamicVRAM support detected and enabled".
  - `--lowvram`: help text: "Doesn't do anything if dynamic vram is enabled"; otherwise runs text encoders on CPU.
  - `--novram`: "When lowvram isn't enough"; also DISABLES dynamic VRAM.
  - `--reserve-vram GB`: with DynamicVRAM it is passed to aimdo as `simple_vram_headroom`; in legacy mode it replaces the default reserve (Windows default 600 MB +100 MB). Use ~5-6 GB while the owner uses the PC.
  - `--vram-headroom GB` (default 0): extra headroom DynamicVRAM keeps free "even counting VRAM from other apps". `--disable-nvml-pressure` uses CUDA instead of NVML for pressure.
  - `--async-offload [N]`: "Enabled by default on Nvidia" (2 streams); `--disable-async-offload` turns off.
  - `--disable-pinned-memory`: turns off pinned host memory (see Q6: fixes system-wide stutter on Windows RTX 5080; costs speed when model > VRAM).
  - `--disable-smart-memory`: offload to RAM aggressively; also `unload_all_models()` after every prompt (execution.py ~line 868).
  - Cache modes (mutually exclusive): default `--cache-ram [active_GB [inactive_GB]]` = RAM-pressure cache, defaults active 10% of RAM (min 2, max 10 GB; ~3.2 GB here), inactive 100% RAM; `--cache-classic` old aggressive; `--cache-lru N`; `--cache-none` re-executes every node each run (loaders reload from disk every prompt — slow for batches); `--high-ram` implies classic.
  - `--fast-disk` / `--disable-fast-disk`: disk-backed dynamic loading (auto policy exists, see issue #16415).
  - Others: `--disable-mmap`, `--disable-cuda-malloc`, `--disable-comfy-compiler`, `--disable-cuda-graphs`, `--fp8_e4m3fn-text-enc`, `--fp8_e4m3fn-unet`, `--cpu-vae`, `--preview-method` default NoPreviews.
- Windows: main.py forces `CUDA_VISIBLE_DEVICES=0` unless `--cuda-device` given (fine for one GPU).
- `--offline` sets restrictive CSP and disables paid partner nodes; `--disable-api-nodes` is a deprecated alias.

## Q3. HTTP API (server.py v0.47.0). Every route is also mounted under `/api` prefix.

- **POST /prompt** body: `{"prompt": {<API graph>}, "client_id": "<str, optional>", "prompt_id": "<lowercase uuid, optional>", "extra_data": {...}, "front": false, "number": <float optional>, "partial_execution_targets": [...]}`
  - 200: `{"prompt_id": "...", "number": N, "node_errors": {}}`
  - 400 validation fail: `{"error": {"type": "prompt_outputs_failed_validation"|"prompt_no_outputs"|"invalid_prompt_id"|"no_prompt", "message", "details", "extra_info"}, "node_errors": {"<node_id>": {"errors": [{type,message,details,extra_info}], "dependent_outputs": [...], "class_type": "..."}}}`
- **GET /history/{prompt_id}** → `{}` while queued/running; when done:
```json
{"<prompt_id>": {"prompt": [number, "<prompt_id>", {graph}, {extra_data}, ["<output node ids>"]],
  "outputs": {"<node_id>": {"images": [{"filename": "x_00001_.png", "subfolder": "", "type": "output"}]},
              "<video node>": {"images": [{"filename": "v_00001_.mp4", "subfolder": "video", "type": "output"}], "animated": [true]}},
  "status": {"status_str": "success"|"error", "completed": true|false, "messages": [["execution_start", {...}], ["execution_error", {...}]]},
  "meta": {...}}}
```
  (PreviewVideo ui = `{"images": [...], "animated": (True,)}`, `comfy_api/latest/_ui.py`; SavedResult keys filename/subfolder/type.) `GET /history?max_items=N&offset=K` lists all. `POST /history {"clear":true}` or `{"delete":[ids]}`. History cap = MAXIMUM_HISTORY_SIZE (oldest dropped).
- **GET /view?filename=F&subfolder=S&type=output|input|temp** (type default output). Optional `preview=webp;90`, `channel=rgb|a|rgba`. Rejects filenames with `..` or leading `/`. Video files are returned as FileResponse with guessed mime.
- **POST /upload/image** multipart: `image` (file, required), `type` (input default|temp|output), `subfolder` (optional), `overwrite` ("true"/"1"; otherwise a duplicate name gets ` (1)` suffix unless identical hash). Response `{"name": "<final filename>", "subfolder": "...", "type": "input"}` — use `name` (and `subfolder/name`) in LoadImage `image`.
  `curl -s -F "image=@C:/path/shot01.png" --form-string type=input --form-string overwrite=true http://127.0.0.1:8188/upload/image`
- **POST /free** `{"unload_models": true, "free_memory": true}` → 200 empty; applied by the worker after the current prompt (flags), not instantly.
- **GET /system_stats** → `{"system": {os, ram_total, ram_free, comfyui_version, required_frontend_version, installed_templates_version, python_version, pytorch_version, argv, ...}, "devices": [{name, type, index, vram_total, vram_free, torch_vram_total, torch_vram_free}]}` (bytes).
- **GET /queue** → `{"queue_running": [[number, prompt_id, prompt, extra_data, outputs]...], "queue_pending": [...]}`. **POST /queue** `{"clear":true}` or `{"delete":[prompt_ids]}`.
- **POST /interrupt** body optional `{"prompt_id": "..."}` (interrupts only if that one is running); no body = global interrupt.
- Also: `GET /object_info`, `GET /object_info/{NodeClass}` (input names/order/combos — use to validate graphs), `GET /models/{folder}` (file list), `GET /api/jobs`, `GET /api/jobs/{id}`, `POST /api/jobs/{id}/cancel`, websocket `/ws?clientId=...` (events executing/progress/executed/execution_error/execution_success).
- **Failure detection** (poll loop): (1) POST /prompt status 400 → read `error` + `node_errors`. (2) history entry `status.status_str == "error"` or `completed == false` → find `["execution_error", {node_id, node_type, exception_message, exception_type, traceback}]` in `messages`; `execution_interrupted` = interrupted. (3) prompt vanished from /queue but no history and /system_stats unreachable → process crashed (aimdo access violation, see Q6) → restart server, resubmit.

## Q4. API format vs UI format; templates

- UI format = `{"nodes":[...], "links":[...], "definitions":{"subgraphs":[...]}, ...}` with `widgets_values` arrays. API format = `{"<id>": {"class_type": "...", "inputs": {name: value | ["<src_id>", out_index]}}}` (`$RAW/script_examples/basic_api_example.py`; its comment: get it via "File -> Export (API)" in the UI).
- Templates: repo https://github.com/Comfy-Org/workflow_templates, dir `templates/` (e.g. `templates/image_flux2_klein_text_to_image.json`, `templates/video_wan2_2_5B_ti2v.json`, `templates/utility-gan_upscaler.json`, `templates/utility_video_upscale.json`); pip `comfyui-workflow-templates==0.11.123` which depends on `comfyui-workflow-templates-json==0.1.148`, `-core`, `-media-*` (installed path inside site-packages UNVERIFIED: glob for `image_flux2_klein_text_to_image.json`).
- **They are UI format, not API format**, and the Klein one wraps its graph in **subgraphs** (`definitions.subgraphs`). `api_*.json` templates are paid partner-API nodes, not API format.
- No server-side UI→API converter in core (no such route in server.py; only script_examples). Reliable browserless way: hand-write API JSON from the template node list + `GET /object_info/<Class>` for input names. Template values read today:
  - Klein 4B **distilled** subgraph: UNETLoader `flux-2-klein-4b.safetensors`,`default`; CLIPLoader `qwen_3_4b.safetensors`,`flux2`,`default`; VAELoader `flux2-vae.safetensors`; KSamplerSelect `euler`; Flux2Scheduler steps **4**; CFGGuider cfg **1**; negative = ConditioningZeroOut(positive); EmptyFlux2LatentImage; RandomNoise; SamplerCustomAdvanced; VAEDecode; SaveImage. (Base model variant: steps 20, cfg 5.)
  - Wan 2.2 TI2V 5B: UNETLoader `wan2.2_ti2v_5B_fp16.safetensors`; CLIPLoader `umt5_xxl_fp8_e4m3fn_scaled.safetensors`,`wan`; VAELoader `wan2.2_vae.safetensors`; ModelSamplingSD3 shift 8; Wan22ImageToVideoLatent 1280,704,121,1; KSampler seed,20 steps,cfg 5,`uni_pc`,`simple`,denoise 1; CreateVideo fps 24; SaveVideo `video/ComfyUI`,`auto`,`auto`; LoadImage is bypassed (mode 4) in template — connect it to `start_image` for I2V.
- Verified input names: EmptyFlux2LatentImage `width,height,batch_size` (step 16); Flux2Scheduler `steps,width,height`; Wan22ImageToVideoLatent `vae,width,height,length,batch_size,start_image?` (width/height step 32, length step 4); CreateVideo `images,fps,audio?` + one more combo (check object_info); UNETLoader `unet_name,weight_dtype`; CLIPLoader `clip_name,type,device?`; LoraLoaderModelOnly `model,lora_name,strength_model`; UpscaleModelLoader `model_name`; ImageUpscaleWithModel `upscale_model,image`.
- Klein API skeleton (input names for CLIPTextEncode/ConditioningZeroOut/CFGGuider/KSamplerSelect/RandomNoise/SamplerCustomAdvanced/VAEDecode/SaveImage are UNVERIFIED today — confirm with /object_info):
```json
{"1":{"class_type":"UNETLoader","inputs":{"unet_name":"flux-2-klein-4b.safetensors","weight_dtype":"default"}},
 "2":{"class_type":"CLIPLoader","inputs":{"clip_name":"qwen_3_4b.safetensors","type":"flux2","device":"default"}},
 "3":{"class_type":"VAELoader","inputs":{"vae_name":"flux2-vae.safetensors"}},
 "4":{"class_type":"CLIPTextEncode","inputs":{"text":"PROMPT","clip":["2",0]}},
 "5":{"class_type":"ConditioningZeroOut","inputs":{"conditioning":["4",0]}},
 "6":{"class_type":"CFGGuider","inputs":{"model":["1",0],"positive":["4",0],"negative":["5",0],"cfg":1}},
 "7":{"class_type":"KSamplerSelect","inputs":{"sampler_name":"euler"}},
 "8":{"class_type":"Flux2Scheduler","inputs":{"steps":4,"width":1088,"height":1920}},
 "9":{"class_type":"EmptyFlux2LatentImage","inputs":{"width":1088,"height":1920,"batch_size":1}},
 "10":{"class_type":"RandomNoise","inputs":{"noise_seed":1234}},
 "11":{"class_type":"SamplerCustomAdvanced","inputs":{"noise":["10",0],"guider":["6",0],"sampler":["7",0],"sigmas":["8",0],"latent_image":["9",0]}},
 "12":{"class_type":"VAEDecode","inputs":{"samples":["11",0],"vae":["3",0]}},
 "13":{"class_type":"SaveImage","inputs":{"images":["12",0],"filename_prefix":"ep01/shot01"}}}
```
  1080 is not a multiple of 16: render 1088x1920 (or smaller) and crop/scale in ffmpeg.
- Wan: SaveVideo `format` is a DynamicCombo; nested keys are joined with "." (`finalize_prefix` in `comfy_api/latest/_io.py`), so API likely `"format":"mp4","format.codec":"h264"` — UNVERIFIED. Safe fallback: replace CreateVideo+SaveVideo with `SaveImage` on VAEDecode output (121 PNG frames) and encode with ffmpeg h264_nvenc yourself.

## Q5. Model folders (folder_paths.py, nodes.py)

| node | input | folder key | default dirs under models/ |
|---|---|---|---|
| UNETLoader | unet_name | diffusion_models | `unet/`, `diffusion_models/` |
| CLIPLoader / DualCLIPLoader | clip_name | text_encoders | `text_encoders/`, `clip/` |
| VAELoader | vae_name | vae (+vae_approx) | `vae/` |
| CheckpointLoaderSimple | ckpt_name | checkpoints | `checkpoints/` |
| LoraLoaderModelOnly | lora_name | loras | `loras/` |
| UpscaleModelLoader | model_name | upscale_models | `upscale_models/` |
- Legacy names map: `unet`→diffusion_models, `clip`→text_encoders.
- Subfolders: `recursive_search` returns `os.path.relpath(...)` → on Windows the value is `sub\\file.safetensors` (backslash). Pass exactly the string listed by `GET /models/diffusion_models` (or object_info combo). Simplest: keep files flat.
- Placement: `models/diffusion_models/{flux-2-klein-4b,wan2.2_ti2v_5B_fp16}.safetensors`, `models/text_encoders/{qwen_3_4b,umt5_xxl_fp8_e4m3fn_scaled}.safetensors`, `models/vae/{flux2-vae,wan2.2_vae}.safetensors`, `models/checkpoints/ace_step_1.5_turbo_aio.safetensors`.
- Note: template model URLs point to `Comfy-Org/flux2-klein` and `Comfy-Org/Wan_2.2_ComfyUI_Repackaged`; file names match the chosen ones.

## Q6. Recent RTX 50 / Windows problems (GitHub issues, last 3 months)

- #17578 (open, 2026-11-06): Win11 + **RTX 5080 16 GB**, ComfyUI 0.43+/0.44.1 with comfy-aimdo 0.6.0 → severe system-wide desktop stutter during generation; fine on 0.42.3 (aimdo 0.5.6). Reporter: `--disable-pinned-memory` removes the stutter (slower when model exceeds VRAM). Another comment: process ended up at Realtime GPU scheduling priority. v0.47.0 still pins comfy-aimdo==0.6.0. https://github.com/Comfy-Org/ComfyUI/issues/17578
- #17606 (open, 2026-11-08): silent crash, access violation 0xc0000005 in `aimdo.dll` during video generation on RTX 50-series (Windows). Mitigation: watchdog + resubmit; `--disable-dynamic-vram` as fallback (UNVERIFIED that it avoids it). https://github.com/Comfy-Org/ComfyUI/issues/17606
- #18019 (open, 2026-11-27): DynamicVRAM lazy load allocates big FP32 zero tensors on missing keys → 22-28 GB commit spike, Windows OOM on 32 GB systems (seen with quantized/custom loaders). Relevant with only ~9 GB free RAM: enlarge pagefile, load one model family at a time, `POST /free` between Flux and Wan phases. https://github.com/Comfy-Org/ComfyUI/issues/18019
- #16415 (open): auto-enabled fast-disk policy streams weights from NVMe; `--disable-fast-disk` to opt out.
- cu128 torch on Blackwell: works but ComfyUI warns of "terrible" performance (Q1).
