# Wan 2.2 image-to-video in native ComfyUI (lane wan22-i2v, 2026-12-05)

Sources read today: templates repo `Comfy-Org/workflow_templates@main`, ComfyUI `master` (`nodes.py`, `comfy_extras/nodes_wan.py`, `comfy_extras/nodes_video.py`, `server.py`, `comfy/cli_args.py`), `Wan-Video/Wan2.2@main`, HF API. UNVERIFIED = not read in a source today.

## Q1. Official 5B template -> API JSON
- File: `templates/video_wan2_2_5B_ti2v.json` (https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/video_wan2_2_5B_ti2v.json).
- Pitfall: in the template the `LoadImage` node is BYPASSED (mode 4), so as shipped it is text-to-video. For I2V, wire LoadImage -> `Wan22ImageToVideoLatent.start_image` (optional input).
- Template values: UNETLoader `wan2.2_ti2v_5B_fp16.safetensors`/`default`; CLIPLoader `umt5_xxl_fp8_e4m3fn_scaled.safetensors`/`wan`/`default`; VAELoader `wan2.2_vae.safetensors`; ModelSamplingSD3 shift 8; KSampler steps 20, cfg 5, `uni_pc`, `simple`, denoise 1; Wan22ImageToVideoLatent 1280x704, length 121; CreateVideo fps 24; SaveVideo `video/ComfyUI`, `auto`, `auto`.
- Template points to repo `Comfy-Org/Wan_2.2_ComfyUI_Repackaged` (diffusion/vae) and `Comfy-Org/Wan_2.1_ComfyUI_repackaged` (umt5). `Comfy-Org/Wan-2.2` serves the same file names (lora listing checked identical today).
- Node schema (nodes_wan.py): `Wan22ImageToVideoLatent` inputs `vae, width(step 32), height(step 32), length(min 1, step 4), batch_size, start_image?`; latent = 48 ch, `(length-1)//4+1` frames, H/16, W/16. Start image is resized with bilinear + CENTER CROP to width x height, so feed a still that already has the target aspect.

API-format graph (POST `/prompt` body `{"prompt": <this>, "client_id": "..."}`), adapted to 704x1280 portrait, 97 frames, tiled decode, PNG frames out:
```json
{
 "37": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": "default"}},
 "38": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
 "39": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
 "48": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["37", 0], "shift": 8.0}},
 "6":  {"class_type": "CLIPTextEncode", "inputs": {"clip": ["38", 0], "text": "POSITIVE PROMPT"}},
 "7":  {"class_type": "CLIPTextEncode", "inputs": {"clip": ["38", 0], "text": "NEGATIVE PROMPT (see Q2)"}},
 "56": {"class_type": "LoadImage", "inputs": {"image": "shot_001.png"}},
 "55": {"class_type": "Wan22ImageToVideoLatent", "inputs": {"vae": ["39", 0], "start_image": ["56", 0], "width": 704, "height": 1280, "length": 97, "batch_size": 1}},
 "3":  {"class_type": "KSampler", "inputs": {"model": ["48", 0], "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["55", 0], "seed": 12345, "steps": 20, "cfg": 5.0, "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
 "8":  {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["3", 0], "vae": ["39", 0], "tile_size": 512, "overlap": 64, "temporal_size": 64, "temporal_overlap": 8}},
 "60": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": "wan/shot_001"}}
}
```
- Template-exact tail instead of SaveImage: `"57": {"class_type":"CreateVideo","inputs":{"images":["8",0],"fps":24.0}}`, `"58": {"class_type":"SaveVideo","inputs":{"video":["57",0],"filename_prefix":"video/shot_001","format":"mp4"}}`. SaveVideo's `format`/`codec` are now `DynamicCombo` inputs; `execute()` accepts `format` as a plain string (`if isinstance(format, dict) ... else format_name = format`), but whether prompt validation accepts the plain string is UNVERIFIED. SaveImage frames + ffmpeg (`ffmpeg -framerate 24 -i shot_001_%05d_.png -c:v h264_nvenc ...`) is the safe path; SaveImage file names are `<prefix>_00001_.png` (UNVERIFIED pattern, check `/history`).
- KSampler keys `seed, steps, cfg, sampler_name, scheduler, denoise` and `CLIPLoader.device` optional: from nodes.py. `UNETLoader.weight_dtype` options: `default, fp8_e4m3fn, fp8_e4m3fn_fast, fp8_e5m2`.
- Upload start image: `POST /upload/image` multipart field `image` (+ optional `overwrite`, `type`); results: `GET /history/{prompt_id}`; free VRAM between stages: `POST /free {"unload_models": true, "free_memory": true}` (server.py).

## Q2. 704x1280 portrait, 24 fps
- Official: "720P resolution of the Text-Image-to-Video task is `1280*704` or `704*1280`"; TI2V-5B "supports 720P video generation at 24 FPS" (https://raw.githubusercontent.com/Wan-Video/Wan2.2/main/README.md). Total compression 4x32x32 -> keep W,H multiples of 32 (704=22x32).
- Valid lengths: `4k+1` (node: min 1, step 4). 4 s at 24 fps -> **97** (25 latent frames). 3 s -> 73, 5 s -> 121 (template/official default `frame_num = 121`).
- Settings: ComfyUI template = steps 20, cfg 5, shift 8, `uni_pc` + `simple`. Official repo config `wan/configs/wan_ti2v_5B.py`: `sample_steps = 50`, `sample_guide_scale = 5.0`, `sample_shift = 5.0`, `sample_fps = 24`. Start with template (20/5/8); try shift 5 and 30 steps if motion is mushy.
- Negative prompt: template uses the official Chinese string verbatim: `色调艳丽，过曝，静态，细节模糊不清，字幕，风格，作品，画作，画面，静止，整体发灰，最差质量，低质量，JPEG压缩残留，丑陋的，残缺的，多余的手指，画得不好的手部，画得不好的脸部，畸形的，毁容的，形态畸形的肢体，手指融合，静止不动的画面，杂乱的背景，三条腿，背景人很多，倒着走`
- English equivalent (FastVideo model card): `Bright tones, overexposed, static, blurred details, subtitles, style, works, paintings, images, static, overall gray, worst quality, low quality, JPEG compression residue, ugly, incomplete, extra fingers, poorly drawn hands, poorly drawn faces, deformed, disfigured, misshapen limbs, fused fingers, still picture, messy background, three legs, many people in the background, walking backwards` (https://huggingface.co/FastVideo/FastWan2.2-TI2V-5B-FullAttn-Diffusers/raw/main/README.md). Pitfall: "style, works, paintings" in the negative fights stylized stills; for illustrated looks consider dropping `风格，作品，画作` / `style, works, paintings` (UNVERIFIED effect, test A/B).
- Keep prompts in English or Chinese; umt5 handles both.

## Q3. Memory and time on 16 GB (about 11 GB usable)
- Official ComfyUI doc: "The Wan2.2 5B version should fit well on 8GB vram with the ComfyUI native offloading." (https://docs.comfy.org/tutorials/video/wan/wan2_2.md). Official repo needs 24 GB only for its own non-ComfyUI script.
- Load sizes: 5B fp16 9.31 GB + umt5 fp8 6.27 GB + VAE 1.31 GB. ComfyUI loads them sequentially (text encoder, then UNet, then VAE) with dynamic VRAM offload on by default.
- Tiled decode node `VAEDecodeTiled` inputs: `tile_size` (def 512, step 32), `overlap` (64), `temporal_size` (64 frames, step 4), `temporal_overlap` (8). Internally divides by VAE compression (16 spatial, 4 temporal for Wan 2.2 VAE). Use it instead of `VAEDecode` when VRAM is shared; drop to `tile_size 256, temporal_size 32` if decode OOMs (nodes.py).
- Open (NOT merged) ComfyUI PRs #17270 (Wan VAE strip-decode; reports Wan 2.2 VAE single-frame 11.3 GiB peak at 2048^2, 81-frame 720p decode 7.1 GiB on master) and #17158 (chunked attention for 8 GB). So on today's master, the VAE decode of a 720p clip can need ~7 GB: tiled decode matters (https://github.com/Comfy-Org/ComfyUI/pull/17270).
- Launch flags (cli_args.py): `--reserve-vram <GB>` (reserve for OS/other apps; use `--reserve-vram 5.5` while the owner uses the PC), `--disable-smart-memory` (offload to RAM aggressively between runs), `--cache-none` (lower RAM/VRAM, re-executes all nodes), `--fast-disk` (disk-backed offload instead of unpinned RAM; useful with only 9 GB free RAM), `--use-sage-attention` (needs sageattention package), `--lowvram` does nothing when dynamic VRAM is on.
  `python main.py --listen 127.0.0.1 --port 8188 --reserve-vram 5.5 --fast-disk --disable-smart-memory`
- If still tight: `UNETLoader.weight_dtype = "fp8_e4m3fn"` on the fp16 5B file (halves UNet weights; small quality loss, UNVERIFIED magnitude), or QuantStack GGUF `Wan2.2-TI2V-5B-Q8_0.gguf` 5.40 GB / `Q6_K` 4.21 GB / `Q5_K_M` 3.81 GB (needs ComfyUI-GGUF custom node, loader class `UnetLoaderGGUF` UNVERIFIED) (https://huggingface.co/api/models/QuantStack/Wan2.2-TI2V-5B-GGUF/tree/main).
- Free between pipeline stages (FLUX -> Wan -> VoxCPM): `POST /free {"unload_models":true,"free_memory":true}`.
- Measured seconds per clip on 16 GB: **not found** (tried GitHub issue search for 5B + 5080/16GB/s/it; Reddit not used). Only official numbers: Wan repo "5-second 720P video in under 9 minutes on a single consumer-grade GPU" (their script); ComfyUI 14B template note (RTX 4090D 24 GB, 640x640, 81 frames): fp8 20 steps ~536 s first / 513 s second run, fp8 + 4-step LoRA ~97 s / 71 s. Measure one 97-frame clip first and budget from it.

## Q4. Few-step options for 5B (none official from Wan-AI or Comfy-Org)
| Option | Publisher | License | File | Settings |
|---|---|---|---|---|
| FastWan2.2-TI2V-5B-FullAttn | FastVideo / Hao AI Lab (UCSD), widely known | apache-2.0 (card) | Diffusers repo; ComfyUI single file `Kijai/WanVideo_comfy/FastWan/Wan2_2-TI2V-5B-FastWanFullAttn_bf16.safetensors` 10.0 GB, LoRA `Wan2_2_5B_FastWanFullAttn_lora_rank_128_bf16.safetensors` 0.66 GB | card: 3 steps, DMD timesteps `1000,757,522`, 121x704x1280, 24 fps, trained text-to-video (I2V quality UNVERIFIED). ComfyUI sampler/cfg: UNVERIFIED (likely cfg 1, 3-4 steps) |
| Wan2.2-TI2V-5B-Turbo | quanhaol (academic, GitHub quanhaol/Wan2.2-TI2V-5B-Turbo) | **no license field on HF card** | ComfyUI file `Kijai/WanVideo_comfy/Wan22-Turbo/Wan2_2-TI2V-5B-Turbo_fp16.safetensors` 10.18 GB | card: 4 steps, no CFG ("eliminating the need for the CFG trick"), 121 frames 24 fps 1280x704, I2V distilled |
| Turbo GGUFs | hum-ma (individual uploader) | apache-2.0 (as claimed) | quants of the above | quoted advice: "4 steps... CFG 1, sampler is Euler or SA_Solver or Uni_PC, scheduler simple/normal/beta"; sizes 1280x704 / 704x1280 |
- Kijai/WanVideo_comfy is the de-facto ComfyUI mirror (widely used) but declares no license in cardData; files inherit upstream terms.
- Recommendation: ship with the stock fp16 5B at 20 steps; trial Turbo (4 steps, cfg 1, euler/simple, shift 8 kept) only if time per clip is too high, and note the missing license on the Turbo source.
- Sources: https://huggingface.co/api/models/Kijai/WanVideo_comfy/tree/main/FastWan , .../tree/main/Wan22-Turbo , https://huggingface.co/quanhaol/Wan2.2-TI2V-5B-Turbo/raw/main/README.md , https://huggingface.co/hum-ma/Wan2.2-TI2V-5B-Turbo-GGUF/raw/main/README.md

## Q5. 14B I2V pair + lightx2v 4-step LoRAs
- File: `templates/video_wan2_2_14B_i2v.json` (subgraph "Image to Video (Wan2.2)"). Defaults: shift 5 on BOTH experts, VAE `wan_2.1_vae.safetensors` (not the 2.2 VAE), 640x640, duration 5 s x 16 fps -> length `floor(5*16+1)=81`, `CreateVideo` fps 16. Switch "Enable 4steps LoRA?" default false: off = 20 steps, split 10, cfg 3.5; on = 4 steps, split 2, cfg 1. Sampler `euler`, scheduler `simple`.
- `WanImageToVideo` inputs: `positive, negative, vae, width(step 16), height(step 16), length(step 4), batch_size, clip_vision_output?, start_image?, ref_pad_image?`; outputs positive, negative, latent (16 ch, /8 spatial).
- API JSON, 4-step LoRA mode, 480x832 portrait, 81 frames @16 fps:
```json
{
 "95": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_i2v_high_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"}},
 "96": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_i2v_low_noise_14B_fp8_scaled.safetensors", "weight_dtype": "default"}},
 "101": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["95", 0], "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_high_noise.safetensors", "strength_model": 1.0}},
 "102": {"class_type": "LoraLoaderModelOnly", "inputs": {"model": ["96", 0], "lora_name": "wan2.2_i2v_lightx2v_4steps_lora_v1_low_noise.safetensors", "strength_model": 1.0}},
 "104": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["101", 0], "shift": 5.0}},
 "103": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["102", 0], "shift": 5.0}},
 "84": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
 "93": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["84", 0], "text": "POSITIVE PROMPT"}},
 "89": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["84", 0], "text": "NEGATIVE PROMPT"}},
 "90": {"class_type": "VAELoader", "inputs": {"vae_name": "wan_2.1_vae.safetensors"}},
 "97": {"class_type": "LoadImage", "inputs": {"image": "shot_001.png"}},
 "98": {"class_type": "WanImageToVideo", "inputs": {"positive": ["93", 0], "negative": ["89", 0], "vae": ["90", 0], "start_image": ["97", 0], "width": 480, "height": 832, "length": 81, "batch_size": 1}},
 "86": {"class_type": "KSamplerAdvanced", "inputs": {"model": ["104", 0], "positive": ["98", 0], "negative": ["98", 1], "latent_image": ["98", 2], "add_noise": "enable", "noise_seed": 12345, "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "start_at_step": 0, "end_at_step": 2, "return_with_leftover_noise": "enable"}},
 "85": {"class_type": "KSamplerAdvanced", "inputs": {"model": ["103", 0], "positive": ["98", 0], "negative": ["98", 1], "latent_image": ["86", 0], "add_noise": "disable", "noise_seed": 0, "steps": 4, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple", "start_at_step": 2, "end_at_step": 4, "return_with_leftover_noise": "disable"}},
 "87": {"class_type": "VAEDecodeTiled", "inputs": {"samples": ["85", 0], "vae": ["90", 0], "tile_size": 512, "overlap": 64, "temporal_size": 64, "temporal_overlap": 8}},
 "60": {"class_type": "SaveImage", "inputs": {"images": ["87", 0], "filename_prefix": "wan14/shot_001"}}
}
```
- No-LoRA mode: remove 101/102 (feed 95/96 into 104/103), steps 20, split 10 (`end_at_step 10` / `start_at_step 10, end_at_step 20`), cfg 3.5.
- `return_with_leftover_noise`/`add_noise` are still string combos `enable`/`disable` (PR #16560 to make it BOOLEAN closed unmerged).
- 32 GB RAM, 9 GB free: two 13.31 GB fp8 experts + 6.27 GB umt5 + 2x1.23 GB LoRAs (~35 GB of weights) vs ~11 GB free VRAM + 9 GB free RAM. Neither expert fits in free VRAM; swapping experts each clip goes through RAM/page file/disk. Verdict: **technically possible with `--fast-disk` (disk-backed offload) but expect heavy paging and slow, unstable runs; not recommended** (my inference, not measured). Smaller alternative: QuantStack `Wan2.2-I2V-A14B-{High,Low}Noise-Q4_K_M.gguf` 9.65 GB each (Q3_K_M 7.18 GB) via ComfyUI-GGUF (UNVERIFIED node names). 480x832 is below the 5B's 704x1280, so the 5B route is also better for the 1080x1920 target.

## Q6. Prompting gentle motion on stylized stills
- Official Wan I2V prompt rewriter (`wan/utils/system_prompt.py`, `I2V_A14B_EN_SYS_PROMPT`): describe the DYNAMIC part only, focus on the main subject's action, keep explicit camera moves ("the camera pans up", "the camera moves from left to right"), drop static descriptions of what is already in the image, <= 100 words, English output. Examples: "A black squirrel focuses on eating, occasionally looking around."; "The camera moves left, then pushes forward to capture a person sitting on a breakwater." (https://raw.githubusercontent.com/Wan-Video/Wan2.2/main/wan/utils/system_prompt.py)
- Template prompt style: start with look ("Low contrast."), then subject + one action, then "The camera slowly moves right".
- Pattern for this project: `<style tag>. <subject> <one small action: blinks slowly, hair sways in the wind, breathes, glances to the side>. <ambient: leaves drift, steam rises, light flickers>. The camera slowly pushes in.` One camera move per clip; words "slowly", "gently", "subtle".
- Distortion triggers (from template negative list + Wan guidance; specifics UNVERIFIED): many people/background crowds, hands/fingers in motion, walking (backwards walking listed), full-body large motion, multiple simultaneous camera moves, start image aspect != target (center crop cuts faces), very low steps / distilled models on faces, shift too low for 704x1280. Keep characters medium-close, one character in focus, hands out of frame or still.

## Q7. Pitfalls seen in the last three months (ComfyUI issues/PRs)
- #16490 (closed): with dynamic VRAM (default), a ModelSampling* schedule patched in one run leaked into later runs of the same checkpoint until restart. Always include an explicit `ModelSamplingSD3` in every Wan graph; fallback `--disable-dynamic-vram` (https://github.com/Comfy-Org/ComfyUI/issues/16490).
- #17270 / #17158 open: Wan VAE decode and long-sequence attention memory are still high on master -> use VAEDecodeTiled.
- #18211 open: `LatentUpscale` always divides by 8, wrong on 16x/32x latents (Wan 2.2 VAE) -> do not upscale Wan 5B latents; upscale decoded frames.
- #16772 open: frontend 1.53.10 drops VHS Video Combine `frame_rate` box (UI only; irrelevant via API).
- #16644 / #16573: 5B uni_pc breakage is MPS-only (Apple); not this PC.
- Template's LoadImage bypassed (mode 4) -> silent T2V if copied as-is.
- SaveVideo input schema changed to DynamicCombo (`format`, `codec`); old API JSONs with `"codec": "auto"` strings may fail validation (UNVERIFIED) -> prefer SaveImage.
