# Licenses and platform policy

Not legal advice. Check each license and YouTube's current policies yourself before you run a channel with this.

## Model and software licenses

From [`manifest.json`](../manifest.json) (license fields read from Hugging Face on 2026-12-05 and 2026-12-06) and the
software list there:

| Component | License | Notes |
|---|---|---|
| FLUX.2 klein 4B (`Comfy-Org/Flux-2-Klein-4B`) | Apache-2.0 | The 9B klein and FLUX.2 [dev] are under the FLUX **non-commercial** license; keep that in mind before swapping ([hardware-and-model-choices.md](hardware-and-model-choices.md)). |
| Wan 2.2 TI2V-5B and the 14B alternates (`Comfy-Org/Wan-2.2`) | Apache-2.0 | |
| VoxCPM2 (`openbmb/VoxCPM2`) | Apache-2.0 | Its README forbids impersonation, fraud and disinformation and recommends marking AI content. Clone only voices that are designed or that you own. |
| ACE-Step 1.5 turbo (`Comfy-Org/ACE-Step-1.5`) | Apache-2.0 on the repackaged repo | The original [ACE-Step 1.5 card](https://huggingface.co/ACE-Step/Ace-Step1.5) lists MIT and says the generated music can be used commercially. |
| faster-whisper large-v3 (`Systran/faster-whisper-large-v3`) | MIT | |
| Qwen3.5-4B, Qwen3-VL-4B-Instruct | Apache-2.0 | |
| OpenCV YuNet and SFace (alternates) | Apache-2.0 | |
| Chatterbox (alternate) | MIT | Every output carries a watermark; retired by its authors in August 2026. |
| Real-ESRGAN `realesr-animevideov3` | BSD-3-Clause | |
| ComfyUI | GPL-3.0 | Cloned separately into `tools/ComfyUI`, not part of this repository. |
| The story AI | provider terms | In this project Claude, through a subscription; another provider's terms apply if you swap it ([story-ai.md](story-ai.md)). |

## YouTube policies

- Every upload is declared as altered or synthetic content (`containsSyntheticMedia: true`), and the default
  description footer says the images, video and voices are AI-generated. Keep both.
- YouTube's Partner Program does not monetize *inauthentic* (mass-produced or repetitive) content. The story layer
  checks for repeated situations and cliffhangers, but that is no guarantee your channel will be accepted.
- Music is generated per episode by ACE-Step, nothing licensed. A Content ID claim is still possible in principle.
- Follow YouTube's community guidelines for your genre. The example bible rules out shown violence, sexual content
  and self-harm.
- Do not use real people's faces, names or voices in a series without their permission.
