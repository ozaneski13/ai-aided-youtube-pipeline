# Lane: post (upscaling, music, ffmpeg assembly) — verified 2026-12-05

Legend: [V] = read in the source today; UNVERIFIED = training knowledge or reasoned, test before relying.

## Q1. Real-ESRGAN realesr-animevideov3

- URL [V]: https://github.com/xinntao/Real-ESRGAN/releases/download/v0.2.5.0/realesr-animevideov3.pth
- Size [V]: 2,504,012 bytes (GitHub release API, tag v0.2.5.0).
- License [V]: BSD-3-Clause (repo license API). Source: https://api.github.com/repos/xinntao/Real-ESRGAN/license
- Architecture [V] (inference_realesrgan_video.py line 192-193):
  `SRVGGNetCompact(num_in_ch=3, num_out_ch=3, num_feat=64, num_conv=16, upscale=4, act_type='prelu')`, netscale 4.
  Doc: "This model can also be used for X1, X2, X3" (native x4, then resize). https://raw.githubusercontent.com/xinntao/Real-ESRGAN/master/docs/anime_video_model.md
- Speed [V] (docs/anime_comparisons.md, PyTorch, model time only, IO ignored): V100 1280x720 -> 22.6 fps; 1921x1080 -> 10.0 fps; 640x480 -> 65.9 fps.
  704x1280 ~ same pixel count as 1280x720, so expect ~20+ fps on V100; RTX 5080 fp16 number: UNVERIFIED (measure).

### (a) ComfyUI [V] (comfy_extras/nodes_upscale_model.py)
- Loader uses `from spandrel import ModelLoader, ImageModelDescriptor`; spandrel lists "Real-ESRGAN Compact (SRVGGNet)" as supported (README line 86) -> compact arch loads.
- Put file in `ComfyUI/models/upscale_models/realesr-animevideov3.pth`.
- Nodes: `UpscaleModelLoader` (input `model_name`) -> `ImageUpscaleWithModel` (inputs `upscale_model`, `image`). Tiles at 512, halves tile on OOM down to 128.
- Output is x4 (704x1280 -> 2816x5120); add `ImageScale` (upscale_method "lanczos"/"area", width 1080, height 1920, crop "disabled") after. Memory heavy for a whole video batch: prefer (b).
```json
"50": {"class_type": "UpscaleModelLoader", "inputs": {"model_name": "realesr-animevideov3.pth"}},
"51": {"class_type": "ImageUpscaleWithModel", "inputs": {"upscale_model": ["50", 0], "image": ["<src>", 0]}}
```
Source: https://raw.githubusercontent.com/comfyanonymous/ComfyUI/master/comfy_extras/nodes_upscale_model.py

### (b) Python + spandrel [V]
- `spandrel` 0.4.2, license MIT, requires_python >=3.10, deps torch, torchvision, safetensors, numpy, einops, typing_extensions (https://pypi.org/pypi/spandrel/json).
- `spandrel` main package contains only permissive arches; do NOT need `spandrel_extra_arches` (non-commercial arches) for SRVGGNet.
- README API [V]: `ModelLoader().load_from_file(path)`, `isinstance(model, ImageModelDescriptor)`, `model.cuda().eval()`, `model(image)`; descriptor does NOT convert images to tensors.
```python
import torch, torch.nn.functional as F
from spandrel import ModelLoader, ImageModelDescriptor
m = ModelLoader().load_from_file("models/realesr-animevideov3.pth")
assert isinstance(m, ImageModelDescriptor)
m.cuda().eval(); m.model.half()            # fp16: UNVERIFIED that .half() is fine for this arch; fall back to float
@torch.inference_mode()
def up(frames_uint8):                       # numpy (N,H,W,3) uint8 RGB, e.g. N=8 of 704x1280
    x = torch.from_numpy(frames_uint8).cuda().permute(0,3,1,2).half().div_(255)
    y = m(x)                                # (N,3,4H,4W)
    y = F.interpolate(y.float(), size=(1920,1080), mode="bicubic", antialias=True).clamp_(0,1)
    return (y.mul_(255).round_().byte().permute(0,2,3,1).contiguous().cpu().numpy())  # -> pipe to ffmpeg (Q2)
```
Pitfall: x4 output of 704x1280 is 2816x5120x3 fp16 per frame (~86 MB); keep batch small (4-8) with only ~11 GB VRAM free. Alternative cheaper path: downscale input is not wanted; just keep batches small.

## Q2. ffmpeg raw RGB stdin -> h264_nvenc

Facts [V]: FFmpeg branch release/9.0 RELEASE file = 9.0.3. h264_nvenc options in libavcodec/nvenc_h264.c: `preset` p1..p7 (default p4; p7 "slowest (best quality)"), `tune` hq (default)/ll/ull/lossless, `profile` high (default), `rc` constqp/vbr/cbr, `rc-lookahead`, `spatial-aq`, `temporal-aq`, `aq-strength`, `multipass` disabled/qres/fullres, `b_ref_mode`, `cq`, `bf`, `g`. https://raw.githubusercontent.com/FFmpeg/FFmpeg/master/libavcodec/nvenc_h264.c
```bash
python render.py | ffmpeg -hide_banner -y \
  -f rawvideo -pix_fmt rgb24 -s 1080x1920 -r 24 -i - \
  -vf "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p" \
  -c:v h264_nvenc -preset p7 -tune hq -profile:v high -rc vbr -b:v 8M -maxrate 12M -bufsize 16M \
  -multipass fullres -spatial-aq 1 -temporal-aq 1 -rc-lookahead 32 -bf 2 -g 12 \
  -color_primaries bt709 -color_trc bt709 -colorspace bt709 -color_range tv \
  -movflags +faststart -an video.mp4
```
- `-pix_fmt rgb24` must match byte order written (numpy RGB uint8, H x W x 3 contiguous). If frames are BGR (OpenCV) use `bgr24`.
- `out_color_matrix=bt709` is the scale option for RGB->YUV matrix [V: appears in ffmpeg-filters.html scale examples]; without it swscale uses BT.601 matrix while tags say 709 -> colour shift (UNVERIFIED default, but explicit is safe).
- `-g 12` = "GOP of half the frame rate" per YouTube; `-bf 2` = "2 consecutive B frames".
- Windows pipe: write to `proc.stdin` from Python `subprocess.Popen([...], stdin=PIPE)`; do not use shell text pipes for binary from PowerShell (it re-encodes). UNVERIFIED for PowerShell 5.1 specifics; Python subprocess is safe.

YouTube recommended upload settings [V] (https://support.google.com/youtube/answer/1722171?hl=en):
MP4, no edit lists, moov at front (Fast Start); H.264 High Profile, progressive, 2 consecutive B frames, closed GOP of half the frame rate, CABAC, VBR, 4:2:0; same frame rate as recorded (24 ok); 1080p SDR at 24/25/30 fps: 8 Mbps; audio AAC-LC (or Opus), stereo, 48 kHz, stereo 384 kbps recommended; SDR colour BT.709 (unspecified -> assumed 709).
Shorts length [V]: square/vertical up to 3 minutes uploaded on/after 2024-10-15 are Shorts (https://support.google.com/youtube/answer/15424877?hl=en). 2:45 fits; keep total < 3:00 including any end card.

## Q3. Burn ASS subtitles on Windows

Filter facts [V] (https://ffmpeg.org/ffmpeg-filters.html, "subtitles" and "ass"): needs `--enable-libass`; options `filename/f`, `original_size`, `fontsdir`, `alpha`, `charenc`, `stream_index/si`, `force_style`, `wrap_unicode`, `shaping` (auto/simple/complex). `ass` filter = same but ASS only, accepts filename/f, original_size, fontsdir, alpha (+ shaping).
Escaping [V] ("Notes on filtergraph escaping"): level 1 escapes `:` and `\'` inside an option value; level 2 escapes `[],;` in the graph; level 3 is the shell.
Known-good pattern (avoid drive-letter colon entirely): run ffmpeg with cwd = the episode folder and pass relative paths.
```bash
cd C:/work/ep01   # subprocess.run(..., cwd="C:/work/ep01") in Python
ffmpeg -hide_banner -y -i video.mp4 -vf "ass=subs.ass:fontsdir=fonts" -c:v h264_nvenc ...(Q2 flags)... -c:a copy out.mp4
```
If an absolute path is unavoidable: forward slashes and escape the colon inside single quotes: `-vf "subtitles='C\:/work/ep01/subs.ass':fontsdir='C\:/work/ep01/fonts'"` (pattern per escaping rules above; the exact quoting is UNVERIFIED on this build: test once). From Python pass args as a list (no shell), so only levels 1-2 apply.
- Check build: `ffmpeg -hide_banner -filters | grep -E " (ass|subtitles) "` (gyan full build normally has libass: UNVERIFIED).
- Burn subtitles in the same pass as the raw-frame encode by adding `ass=...` before `format=yuv420p` in the Q2 -vf chain, or do a second encode pass (one extra generation loss).

ASS header (field order [V] from FFmpeg libavcodec/ass.c template; FFmpeg default PlayRes is 384x288, so ALWAYS set PlayRes to the video size):
```
[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
ScaledBorderAndShadow: yes
WrapStyle: 0
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Montserrat ExtraBold,78,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,6,2,2,120,200,560,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
Dialogue: 0,0:00:01.20,0:00:03.40,Cap,,0,0,0,,THE DOOR WAS\NALREADY OPEN
```
- Colours are &HAABBGGRR (AA 00 = opaque). BorderStyle 1 = outline+shadow; Outline 6 px, Shadow 2 at PlayRes 1080x1920. Alignment 2 = bottom centre (numpad layout; 5 = middle centre). MarginV 560 lifts captions above the bottom UI band. (Semantics UNVERIFIED beyond field order; standard ASS.)
- Fontname must equal the font's family name inside the TTF in `fontsdir`; otherwise libass falls back silently (check stderr for "fontselect").
- Max ~2 lines, ~28 chars/line at size 78 within 1080-120-200 px width (UNVERIFIED estimate; render a test frame).

Shorts safe area: no official YouTube pixel spec found (searched support.google.com; Google "universal safe zones" PDF gives no Shorts pixels). Third-party estimates (UNVERIFIED): covered ~144 px top, ~470 px bottom, ~178 px right (action buttons), keep 40 px left -> usable ~862x1306 (https://faceless.so/tools/youtube-shorts-safe-zone); another: keep text >=120 px from top and >=300 px above bottom (postplanify). Conservative rule: keep captions and faces inside x 60..880, y 200..1440.

## Q4. Audio: ducking, two-pass loudnorm, AAC 48 kHz mux

sidechaincompress [V] (ffmpeg-filters): 2 inputs, first is compressed by level of second. Defaults: threshold 0.125 (range 0.00097563-1), ratio 2 (1-20), attack 20 ms, release 250 ms, makeup 1, knee 2.82843, link average, detection rms, level_sc 1, mix 1. Doc example: `[1:a]asplit=2[sc][mix];[0:a][sc]sidechaincompress[compr];[compr][mix]amerge`.
Duck + mix (voice.wav = full narration track with silence gaps, music.flac >= episode length). Parameter values are starting points, UNVERIFIED as "known-good":
```bash
ffmpeg -hide_banner -y -i voice.wav -i music.flac -filter_complex \
 "[0:a]aformat=sample_rates=48000:channel_layouts=stereo,asplit=2[v][sc];\
  [1:a]aformat=sample_rates=48000:channel_layouts=stereo,volume=0.35[m];\
  [m][sc]sidechaincompress=threshold=0.03:ratio=8:attack=15:release=450:knee=3[duck];\
  [v][duck]amix=inputs=2:duration=first:normalize=0,afade=t=out:st=163:d=2[out]" \
 -map "[out]" -c:a pcm_s24le mix.wav
```
(`amix normalize=0` keeps levels; option exists in modern FFmpeg: UNVERIFIED on 9.0, check `ffmpeg -h filter=amix`.)

loudnorm [V]: I range -70..-5 (default -24), LRA 1..50 (default 7), TP -9..0 (default -2), measured_I/LRA/TP/thresh, offset, linear (default true; needs all measured_* else reverts to dynamic), print_format summary|json|none, stats_file. Dynamic mode upsamples to 192 kHz -> always set `-ar 48000`.
```bash
# pass 1: JSON printed at the end of stderr
ffmpeg -hide_banner -i mix.wav -af loudnorm=I=-14:TP=-1.5:LRA=11:print_format=json -f null -
# parse input_i, input_tp, input_lra, input_thresh, target_offset from the JSON, then pass 2:
ffmpeg -hide_banner -y -i mix.wav -af "loudnorm=I=-14:TP=-1.5:LRA=11:measured_I=<input_i>:measured_TP=<input_tp>:measured_LRA=<input_lra>:measured_thresh=<input_thresh>:offset=<target_offset>:linear=true:print_format=summary" -ar 48000 -c:a pcm_s24le mix_norm.wav
```
Pitfall: linear mode falls back to dynamic if target LRA < source LRA or the gain would exceed TP; LRA=11 avoids most of that. JSON key names (input_i etc.) UNVERIFIED this session; print once and read.
Mux (no video re-encode):
```bash
ffmpeg -hide_banner -y -i video_subbed.mp4 -i mix_norm.wav -map 0:v:0 -map 1:a:0 -c:v copy -c:a aac -b:a 320k -ar 48000 -ac 2 -shortest -movflags +faststart episode.mp4
```
Verify: `ffmpeg -hide_banner -i episode.mp4 -af ebur128=peak=true -f null -` (integrated near -14 LUFS).

## Q5. ACE-Step 1.5 turbo AIO in native ComfyUI

Template [V]: https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/audio_ace_step_1_5_checkpoint.json
Node schemas [V]: https://raw.githubusercontent.com/comfyanonymous/ComfyUI/master/comfy_extras/nodes_ace.py , nodes_audio.py
- File: `ComfyUI/models/checkpoints/ace_step_1.5_turbo_aio.safetensors` (9.34 GB). Template links repo Comfy-Org/ace_step_1.5_ComfyUI_files; Comfy-Org/ACE-Step-1.5 lists the same files. HF license tag for both: apache-2.0 [V]. Upstream ACE-Step code/weights (ACE-Step/Ace-Step1.5): MIT [V].
- Checkpoint outputs: 0 MODEL, 1 CLIP, 2 VAE (template links [V]).
- Template values [V]: KSampler seed 31, steps 8, cfg 1, euler, simple, denoise 1; ModelSamplingAuraFlow shift 3; EmptyAceStep1.5LatentAudio seconds 120, batch 1; negative = ConditioningZeroOut(positive); duration fed by one Primitive into both the latent `seconds` and encoder `duration`.
- No vocals [V]: ACE-Step docs: lyrics `[Instrumental]` = "Pure instrumental, no vocals" (docs/en/Tutorial.md line 425; INFERENCE.md: `Use "[Instrumental]" for instrumental tracks`). Also put "instrumental, no vocals" in tags (UNVERIFIED benefit).
- Duration: set `seconds` and `duration` to the same value (e.g. 170 for a 2:45 episode, trim/fade in ffmpeg). Supported 10 s-600 s upstream [V README].
- Speed [V upstream README, not ComfyUI]: "under 10s on RTX 3090" per full song; ComfyUI on 5080: UNVERIFIED. `generate_audio_codes` (LM) "can be slow but will increase the quality" [V tooltip].
- SaveAudioAdvanced (template) uses a DynamicCombo input; for API use the simpler `SaveAudio` (inputs `audio`, `filename_prefix`, saves flac) [V].
```json
{
 "97": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "ace_step_1.5_turbo_aio.safetensors"}},
 "78": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["97", 0], "shift": 3}},
 "94": {"class_type": "TextEncodeAceStepAudio1.5", "inputs": {
        "clip": ["97", 1],
        "tags": "cinematic dark ambient underscore, slow pulsing synth pads, soft piano, low strings, no vocals, instrumental",
        "lyrics": "[Instrumental]",
        "seed": 31, "bpm": 80, "duration": 170.0, "timesignature": "4", "language": "en",
        "keyscale": "D minor", "generate_audio_codes": true,
        "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9, "top_k": 0, "min_p": 0.0}},
 "47": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["94", 0]}},
 "98": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": 170.0, "batch_size": 1}},
 "3":  {"class_type": "KSampler", "inputs": {"model": ["78", 0], "positive": ["94", 0], "negative": ["47", 0],
        "latent_image": ["98", 0], "seed": 31, "steps": 8, "cfg": 1, "sampler_name": "euler",
        "scheduler": "simple", "denoise": 1}},
 "18": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["3", 0], "vae": ["97", 2]}},
 "106": {"class_type": "SaveAudio", "inputs": {"audio": ["18", 0], "filename_prefix": "audio/ep01_music"}}
}
```
Enum values [V]: timesignature '2','3','4','6' (strings); keyscale "<root> major|minor" with roots C, C#, Db, D, D#, Eb, E, F, F#, Gb, G, G#, Ab, A, A#, Bb, B; language list includes 'en'.
VRAM pitfall: 9.34 GB AIO with ~11 GB free; run music when FLUX/Wan are unloaded (`POST /free {"unload_models": true, "free_memory": true}`: UNVERIFIED endpoint body).

## Q6. Slow zoom/pan on stills

Cause [V] (libavfilter/vf_zoompan.c): zoom/x/y are computed as doubles but cropped at integer pixel offsets (`int px[4], py[4]`; `input[k] = in->data[k] + py[k]*linesize + px[k]`), crop w/h truncated, then bicubic sws_scale to output -> each frame snaps to whole pixels -> visible jitter at slow speeds. Bug ticket #4298 "zoompan filter creates shaky image" is still open; a 2020 fix patch (v4) was not merged [V: ffmpeg-devel 2020-02 thread; trac mail 2025-03]. Upscaling before zoompan only reduces it ("less shaky (still a bit though) but is a lot slower", trac comment 17, https://ffmpeg.org/pipermail/ffmpeg-trac/2025-March/072904.html).
Accepted alternative (UNVERIFIED as "the" standard, but sub-pixel by construction): render the Ken Burns move yourself with a float affine warp and pipe raw frames into the Q2 command.
```python
import cv2, numpy as np
def kenburns(img, n, z0=1.0, z1=1.12, c0=(0.5,0.5), c1=(0.52,0.45), W=1080, H=1920):
    h, w = img.shape[:2]; base = max(W/w, H/h)              # cover-fit
    for i in range(n):
        t = i/(n-1); t = t*t*(3-2*t)                          # smoothstep ease
        s = base*(z0+(z1-z0)*t)
        cx = (c0[0]+(c1[0]-c0[0])*t)*w; cy = (c0[1]+(c1[1]-c0[1])*t)*h
        M = np.float32([[s,0,W/2-s*cx],[0,s,H/2-s*cy]])
        yield cv2.warpAffine(img, M, (W,H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT)
```
Rules: source still should be >= 1.3x the output in each axis (upscale with Q1 first); keep zoom within ~10-15 % over 3-5 s; clamp centres so the crop never leaves the image (BORDER_REFLECT is a fallback only). Torch alternative: `F.grid_sample(..., mode="bicubic", align_corners=False)` on GPU.
