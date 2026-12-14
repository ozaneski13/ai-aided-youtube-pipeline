# FLUX.2 klein 4B (distilled) in native ComfyUI — lane notes (2026-12-05)

All facts below were read today from the linked source unless marked UNVERIFIED.

## 0. Install facts that affect this lane
- Repo: `git clone https://github.com/Comfy-Org/ComfyUI.git` (latest release v0.47.0, 2026-12-02). README: "Python 3.12 to 3.14 are recommended"; "cu130 or above is required on Nvidia 20 series and above". https://raw.githubusercontent.com/Comfy-Org/ComfyUI/master/README.md
- Torch: `pip install torch torchvision torchaudio --extra-index-url https://download.pytorch.org/whl/cu130` https://raw.githubusercontent.com/Comfy-Org/ComfyUI/master/docs/installation.md
- Pitfall: with torch cu128 (the known-good build here), `comfy/quant_ops.py` disables the comfy-kitchen CUDA backend and logs "You need pytorch with cu130 or higher to use optimized CUDA operations". That backend is the fast path for fp8/NVFP4 weights and the fused Flux2 VAE. Use cu130 in the ComfyUI venv (whether driver 621.01 accepts cu130 is UNVERIFIED; CUDA 13 needs an R580+ driver per NVIDIA, also UNVERIFIED here). https://raw.githubusercontent.com/Comfy-Org/ComfyUI/master/comfy/quant_ops.py
- requirements.txt pins `comfy-kitchen==0.2.42`, `comfy-aimdo==0.6.0`, `comfyui-workflow-templates==0.11.126`.
- Model placement (from template note): `models/diffusion_models/flux-2-klein-4b.safetensors`, `models/text_encoders/qwen_3_4b.safetensors` (or `qwen_3_4b_fp4_flux2.safetensors`), `models/vae/flux2-vae.safetensors`.
- Download URLs: `https://huggingface.co/Comfy-Org/Flux-2-Klein-4B/resolve/main/split_files/<dir>/<file>` (the API resolves `Comfy-Org/flux2-klein` and `Comfy-Org/flux2-klein-4B` to the same repo; last modified 2026-10-28).
- Header check today: `flux-2-klein-4b.safetensors` = all BF16 (149 tensors). `qwen_3_4b_fp4_flux2.safetensors` = NVFP4 mixed (U8 packed + F8_E4M3 block scales + F32 `weight_scale`/`weight_scale_2` + BF16 rest).
- HTTP API routes in server.py: POST `/prompt`, GET `/history/{prompt_id}`, GET `/view`, POST `/upload/image`, GET `/object_info/{node_class}`, POST `/free` (`{"unload_models":true,"free_memory":true}`), POST `/interrupt`, GET `/system_stats`. https://raw.githubusercontent.com/Comfy-Org/ComfyUI/master/server.py

## 1. Official templates and graphs
Templates repo: https://github.com/Comfy-Org/workflow_templates/tree/main/templates
- `templates/image_flux2_klein_text_to_image.json` (two subgraphs: "Text to Image (FLUX.2 Klein 4B)" = base, and "... 4B Distilled")
- `templates/image_flux2_klein_image_edit_4b_distilled.json` (one-ref and two-ref subgraphs)
- `templates/image_flux2_klein_image_edit_4b_base.json`
- (9B variants and `image_flux2_klein_9b_kv_image_edit.json` are not for this card or licence.)
- Blueprint: `blueprints/image_edit_flux_2_klein_4b.json`
The UI files use subgraphs. Below they are flattened to API format with node and input names checked against the ComfyUI source (`nodes.py`, `comfy_extras/nodes_flux.py`, `nodes_custom_sampler.py`, `nodes_edit_model.py`, `nodes_post_processing.py`).

### (a) Text to image, distilled 4B, 704x1280 (template defaults: euler, Flux2Scheduler 4 steps, CFGGuider cfg 1, negative = ConditioningZeroOut)
```json
{
 "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux-2-klein-4b.safetensors", "weight_dtype": "default"}},
 "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "flux2", "device": "default"}},
 "3": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
 "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": "PROMPT"}},
 "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
 "6": {"class_type": "CFGGuider", "inputs": {"model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0], "cfg": 1.0}},
 "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
 "8": {"class_type": "Flux2Scheduler", "inputs": {"steps": 4, "width": 704, "height": 1280}},
 "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": 42}},
 "10": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 704, "height": 1280, "batch_size": 1}},
 "11": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": ["6", 0], "sampler": ["7", 0], "sigmas": ["8", 0], "latent_image": ["10", 0]}},
 "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
 "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": "ep01/shot"}}
}
```
SamplerCustomAdvanced outputs: slot 0 `output`, slot 1 `denoised_output`. The template decodes slot 0.
Base-model T2I subgraph differs only in: `flux-2-klein-base-4b.safetensors`, Flux2Scheduler steps 20, CFGGuider cfg 5, negative = a second `CLIPTextEncode` (text "") instead of ConditioningZeroOut.

### (b1) Edit with ONE reference image (distilled). Template wiring: ref -> ImageScaleToTotalPixels(1 MP) -> VAEEncode -> ReferenceLatent on BOTH positive and zeroed negative.
Upload first: `curl -s -F "image=@ref/char_a.png" -F "overwrite=true" http://127.0.0.1:8188/upload/image` (multipart field name `image` is UNVERIFIED in this lane; route exists).
```json
{
 "1": {"class_type": "UNETLoader", "inputs": {"unet_name": "flux-2-klein-4b.safetensors", "weight_dtype": "default"}},
 "2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_4b.safetensors", "type": "flux2", "device": "default"}},
 "3": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
 "4": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["2", 0], "text": "EDIT PROMPT"}},
 "5": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["4", 0]}},
 "20": {"class_type": "LoadImage", "inputs": {"image": "char_a.png"}},
 "21": {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": ["20", 0], "upscale_method": "nearest-exact", "megapixels": 1.0, "resolution_steps": 16}},
 "22": {"class_type": "VAEEncode", "inputs": {"pixels": ["21", 0], "vae": ["3", 0]}},
 "23": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["4", 0], "latent": ["22", 0]}},
 "24": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["5", 0], "latent": ["22", 0]}},
 "6": {"class_type": "CFGGuider", "inputs": {"model": ["1", 0], "positive": ["23", 0], "negative": ["24", 0], "cfg": 1.0}},
 "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
 "8": {"class_type": "Flux2Scheduler", "inputs": {"steps": 4, "width": 704, "height": 1280}},
 "9": {"class_type": "RandomNoise", "inputs": {"noise_seed": 42}},
 "10": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": 704, "height": 1280, "batch_size": 1}},
 "11": {"class_type": "SamplerCustomAdvanced", "inputs": {"noise": ["9", 0], "guider": ["6", 0], "sampler": ["7", 0], "sigmas": ["8", 0], "latent_image": ["10", 0]}},
 "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
 "13": {"class_type": "SaveImage", "inputs": {"images": ["12", 0], "filename_prefix": "ep01/shot"}}
}
```
Deviation from template (deliberate): the template sizes the output from `GetImageSize` of the scaled first reference (so output aspect = ref aspect) and uses `resolution_steps` 1. For a fixed 9:16 frame, feed 704x1280 to the latent and scheduler directly, as above, and set `resolution_steps` 16 so the ref is a multiple of 16. The template's `LoadImage` also has `"upload": "image"` as a UI widget; API needs only `image`.

### (b2) Edit with SEVERAL references (template "image_1"/"image_2" subgraph). Chain one ReferenceLatent per image on each branch, in the same order on both branches. Image 1 = first in the chain.
Add to (b1):
```json
 "30": {"class_type": "LoadImage", "inputs": {"image": "location_b.png"}},
 "31": {"class_type": "ImageScaleToTotalPixels", "inputs": {"image": ["30", 0], "upscale_method": "nearest-exact", "megapixels": 1.0, "resolution_steps": 16}},
 "32": {"class_type": "VAEEncode", "inputs": {"pixels": ["31", 0], "vae": ["3", 0]}},
 "33": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["23", 0], "latent": ["32", 0]}},
 "34": {"class_type": "ReferenceLatent", "inputs": {"conditioning": ["24", 0], "latent": ["32", 0]}}
```
and change `"6"` to `"positive": ["33", 0], "negative": ["34", 0]`. Repeat the pattern for refs 3 and 4.
(Template order inside its "Reference Conditioning" subgraph: VAEEncode once, then ReferenceLatent on positive and on negative.)
Alternative node in source: `ReferenceMultiLatent` (inputs `positive`, `negative`, `vae`, `resolution` DynamicCombo with `megapixels`, Autogrow `images` up to 100). It is not used by any template; its API input encoding is UNVERIFIED, so prefer the chain.

## 2. Loaders and dtypes (nodes.py)
- `UNETLoader`: inputs `unet_name` (from `models/diffusion_models`), `weight_dtype` in `["default", "fp8_e4m3fn", "fp8_e4m3fn_fast", "fp8_e5m2"]`.
- `CLIPLoader`: inputs `clip_name` (from `models/text_encoders`), `type` must be `"flux2"` (the type list also has `flux3`, `qwen_image`, `lumina2` etc. — wrong for this model), `device` in `["default", "cpu"]`.
- `comfy/sd.py`: a QWEN3_4B checkpoint with CLIPType FLUX or FLUX2 -> `klein_te(model_type="qwen3_4b")` + `KleinTokenizer`. Qwen3-8B files go to the 9B path (`qwen3_8b`). https://raw.githubusercontent.com/Comfy-Org/ComfyUI/master/comfy/sd.py
- `VAELoader`: `vae_name` = `flux2-vae.safetensors`. Latent is 128 channels at /16 (`EmptyFlux2LatentImage`: `torch.zeros([b, 128, h//16, w//16])`).
- Official 4B fp8 alternative used by the edit templates: `flux-2-klein-4b-fp8.safetensors` 3.79 GB from `black-forest-labs/FLUX.2-klein-4b-fp8` (gating state UNVERIFIED). Same effect at load time: `weight_dtype: "fp8_e4m3fn"` on the bf16 file.

## 3. Sampler, steps, cfg
- Distilled 4B: ComfyUI template = `euler` + `Flux2Scheduler` steps 4 + `CFGGuider` cfg 1 + `ConditioningZeroOut` negative. BFL reference code: `"defaults": {"guidance": 1.0, "num_steps": 4}`, `"fixed_params": {"guidance", "num_steps"}  # guidance and timestep distilled`; the CLI refuses other values. https://raw.githubusercontent.com/black-forest-labs/flux2/main/src/flux2/util.py
- Base 4B: ComfyUI template = euler, Flux2Scheduler 20 steps, cfg 5, empty-text negative. BFL defaults: `{"guidance": 4.0, "num_steps": 50}`, real CFG (encodes "" + prompt).
- Negative prompts: do nothing at cfg 1 (distilled). They only work with the base model at cfg > 1.
- Do not use `FluxGuidance` (FLUX.1-style guidance embedding); the klein templates do not use it.
- `Flux2Scheduler(steps,width,height)` computes `seq_len = width*height/256` and an empirical mu shift; pass the real output width/height, not the 1024 default.
- BFL: klein has no prompt upsampling; "Write detailed, descriptive prompts". https://docs.bfl.ml/flux_2/flux2_overview.md

## 4. Resolution
- 704x1280 is valid: both are multiples of 16 (latent 44x80 = 3,520 image tokens, 0.90 MP). `EmptyFlux2LatentImage` width/height: min 16, step 16; it floors with `//16`, so a non-multiple silently shrinks the output.
- BFL reference prep uses `ensure_multiple: int = 16`, and refuses aspect ratios above 8:1 (`cap_min_pixels(max_ar=8, min_sidelength=64)`). https://raw.githubusercontent.com/black-forest-labs/flux2/main/src/flux2/sampling.py
- Upper limit: BFL docs state FLUX.2 output "up to 4MP"; the BFL klein API requires width/height >= 64. No klein-specific max found. Generate at about 1 MP (704x1280) and upscale outside FLUX.
- Reference cost: every reference adds its latent tokens to the sequence. At 1 MP, each ref adds about 4,096 tokens, so 2 refs more than triple the attention sequence versus T2I at 704x1280. BFL caps refs at `1024**2` px each when more than one ref is used, and at `2024**2` for a single ref. Keep `megapixels` 1.0 (or 0.5 for speed) in ImageScaleToTotalPixels.
- Pitfall (opened today, #18211): `LatentUpscale` "always divides by 8", so on 16x latents the output is 2x larger than asked. Upscale in pixel space. https://github.com/Comfy-Org/ComfyUI/issues/18211

## 5. References and consistency
- Maximum: BFL overview table, klein "Multi-reference: Up to 4"; the klein-4B API has `input_image` ... `input_image_4`. https://docs.bfl.ml/flux_2/flux2_overview.md , https://docs.bfl.ml/api-reference/models/generate-or-edit-an-image-with-flux2-%5Bklein%5D-4b.md
  ComfyUI has no hard cap on chained ReferenceLatent nodes (UNVERIFIED). Quality above 4 refs is not supported by BFL.
- Attach: `LoadImage -> ImageScaleToTotalPixels -> VAEEncode -> ReferenceLatent` (positive and negative), as in 1(b).
- BFL guidance (Character & Style Consistency, https://docs.bfl.ml/guides/usecases_editing_character_consistency.md):
  - consistency "relies on multi-reference editing": give one or more reference images of the character, then describe the new scene, pose, or context;
  - iterative edits from one reference keep identity (their examples include an edit that changes the scene and one that changes the weather);
  - name refs by position and say what each is for, e.g. "The couple from Image 2 is now standing in the middle of the street of Image 1 ... Apply the style of Image 1 to them ... keep image 1 colors";
  - state what to keep fixed, for example: keep the pose unchanged, then list only what changes.
- BFL prompting basics: natural-language sentences, subject first; quote text to render; refer to inputs as "image 1", "image 2". https://docs.bfl.ml/guides/prompting_unified_basics.md (that page now targets FLUX 3, but the image-by-position rule matches the FLUX.2 examples above).
- Practical recipe for the series (derived, not a BFL quote): build one canonical character sheet per character (T2I), plus one empty location plate per set. For each shot, use ref 1 = character, ref 2 = location (and ref 3 = second character if needed). Prompt: "The [name] from image 1 ... in the [place] from image 2 ... keep the face, hair, outfit and art style of image 1 unchanged; keep the colours and lighting of image 2." Reuse the same style sentence in every prompt, and fix seeds per shot.

## 6. Memory and speed on 16 GB
- Sizes (HF API today, bytes/1e9): diffusion bf16 7.75 GB; qwen_3_4b 8.04 GB; qwen_3_4b_fp4_flux2 3.85 GB; vae 0.34 GB.
- Comfy numbers (RTX 5090): distilled 4B "~1.2s ... 8.4GB VRAM"; base 4B "~17s ... 9.2GB VRAM" (50 steps per Comfy's blog page). https://docs.comfy.org/tutorials/flux/flux-2-klein.md , https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/site/knowledge/blog/flux2-klein-4b.md
- BFL: 4B "fits in ~13GB VRAM" (model card); the GitHub README says "~8GB VRAM". https://huggingface.co/black-forest-labs/FLUX.2-klein-4B
- Seconds per image measured on 16 GB cards: not found. Tried the Comfy docs, the Comfy blog page and recent ComfyUI issues. Expectation (UNVERIFIED): a few seconds at 0.9 MP once the model is resident, plus 10-30 s for the first model load from disk.
- Budget here: about 11 GB of VRAM free and about 9 GB of RAM free. ComfyUI runs the TE and the DiT in sequence and offloads between them (dynamic VRAM is on by default on Nvidia). With bf16 TE + bf16 DiT, about 16 GB of weights cycle through 9 GB of free RAM, which means pagefile and mmap churn. Recommended: `qwen_3_4b_fp4_flux2.safetensors` (3.85 GB) plus the DiT at `weight_dtype: "fp8_e4m3fn"` (about 3.9 GB) or the BFL fp8 file. The fp4 TE's quality versus bf16 is UNVERIFIED; A/B test one prompt. The fp4 file is NVFP4, which needs comfy-kitchen; its fast kernels are disabled on cu128 (section 0).
- Unchanged prompt text reuses ComfyUI's node cache, so the TE does not re-run. Batch all shots of one episode before switching to Wan, then POST `/free` with `{"unload_models":true,"free_memory":true}`.
- Flags: `python main.py --listen 127.0.0.1 --port 8188 --disable-auto-launch --reserve-vram 5` (all flags are in the startup-flags doc; the value 5 is a suggestion). README: "Remove all command line flags ... flags that people claim improve performance do the opposite." https://docs.comfy.org/development/comfyui-server/startup-flags.md

## 7. Pitfalls (last ~3 months)
- Wrong encoder: `qwen_3_8b*` is for klein 9B; with 4B it gives shape errors. A wrong `type` (not `flux2`) routes to another model's TE (see PR #17163 for the analogous `[1,512,12288]` mismatch). https://github.com/Comfy-Org/ComfyUI/pull/17163
- Flux2 VAE fused through comfy-kitchen since v0.43.0 (PR #17196). Since then: black/NaN images on ROCm with MOSS (#17317), and a VAEDecode crash with `--fast fp16_accumulation` on Turing (#17612). Do not pass `--fast`. If output is black, try `--disable-dynamic-vram` or v0.42.5 (UNVERIFIED for Blackwell). https://github.com/Comfy-Org/ComfyUI/issues/17612 , https://github.com/Comfy-Org/ComfyUI/issues/17317
- Dynamic VRAM crash on the second prompt with a Qwen 3.x TE on Windows with a 16 GB card (#17609, open). Fallback: `--disable-dynamic-vram`. https://github.com/Comfy-Org/ComfyUI/issues/17609
- Windows commit memory grows about 4 GB per prompt when swapping models (here SDXL + klein 9B), ending in a 0xC0000005 crash (#17325, open). Mitigation: one model family per ComfyUI process lifetime, or restart ComfyUI between the FLUX and Wan stages, and keep the pagefile system-managed. https://github.com/Comfy-Org/ComfyUI/issues/17325
- Blackwell on Windows: hard reset at sampler start with `--use-ck-attention` (Flux3 Klein, #17332). Do not use that flag.
- Distilled model + cfg > 1 or steps != 4 is outside BFL's fixed params, and is the likely cause of burnt or blurry output (BFL code enforces it; the visual effect is UNVERIFIED).
- Colour shift or blurry reports specific to klein 4B: not found in ComfyUI issues for Sep-Dec 2026 (searched "klein" and "flux2").
- Edit template: output size follows the first reference image, so a portrait ref yields a non-9:16 frame. Override the size (section 1b).
