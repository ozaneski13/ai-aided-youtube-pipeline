"""API-format ComfyUI graphs. Node and input names were checked against ComfyUI v0.47.0 (research/critic.md)."""

WAN_NEGATIVE = ("Bright tones, overexposed, static, blurred details, subtitles, overall gray, worst quality, "
                "low quality, JPEG compression residue, ugly, incomplete, extra fingers, poorly drawn hands, "
                "poorly drawn faces, deformed, disfigured, misshapen limbs, fused fingers, still picture, "
                "messy background, three legs, many people in the background, walking backwards, "
                "talking, speaking, open mouth, moving lips")


def klein(cfg, prompt, seed, prefix, refs=()):
    """FLUX.2 klein 4B (distilled, 4 steps). refs = input image names; each is attached as a reference latent."""
    w, h = cfg["width"], cfg["height"]
    g = {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": cfg["unet"], "weight_dtype": cfg["weight_dtype"]}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": cfg["text_encoder"], "type": "flux2", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": cfg["vae"]}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
    }
    pos, neg = "pos", "neg"
    for i, name in enumerate(refs):
        g["img%d" % i] = {"class_type": "LoadImage", "inputs": {"image": name}}
        g["fit%d" % i] = {"class_type": "ImageScaleToTotalPixels",
                          "inputs": {"image": ["img%d" % i, 0], "upscale_method": "lanczos",
                                     "megapixels": cfg["ref_megapixels"], "resolution_steps": 16}}
        g["lat%d" % i] = {"class_type": "VAEEncode", "inputs": {"pixels": ["fit%d" % i, 0], "vae": ["vae", 0]}}
        g["rp%d" % i] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": [pos, 0], "latent": ["lat%d" % i, 0]}}
        g["rn%d" % i] = {"class_type": "ReferenceLatent", "inputs": {"conditioning": [neg, 0], "latent": ["lat%d" % i, 0]}}
        pos, neg = "rp%d" % i, "rn%d" % i
    g.update({
        "guider": {"class_type": "CFGGuider", "inputs": {"model": ["unet", 0], "positive": [pos, 0], "negative": [neg, 0], "cfg": 1.0}},
        "sampler": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
        "sigmas": {"class_type": "Flux2Scheduler", "inputs": {"steps": cfg["steps"], "width": w, "height": h}},
        "noise": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
        "empty": {"class_type": "EmptyFlux2LatentImage", "inputs": {"width": w, "height": h, "batch_size": 1}},
        "sample": {"class_type": "SamplerCustomAdvanced",
                   "inputs": {"noise": ["noise", 0], "guider": ["guider", 0], "sampler": ["sampler", 0],
                              "sigmas": ["sigmas", 0], "latent_image": ["empty", 0]}},
        "decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sample", 0], "vae": ["vae", 0]}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": prefix}},
    })
    return g


def ace_step(tags, seconds, bpm, seed, prefix, keyscale="D minor"):
    """ACE-Step 1.5 turbo (all-in-one checkpoint): one instrumental track, saved as FLAC."""
    return {
        "ckpt": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "ace_step_1.5_turbo_aio.safetensors"}},
        "shift": {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": ["ckpt", 0], "shift": 3}},
        "pos": {"class_type": "TextEncodeAceStepAudio1.5",
                "inputs": {"clip": ["ckpt", 1], "tags": tags, "lyrics": "[Instrumental]", "seed": seed, "bpm": bpm,
                           "duration": float(seconds), "timesignature": "4", "language": "en", "keyscale": keyscale,
                           "generate_audio_codes": True, "cfg_scale": 2.0, "temperature": 0.85, "top_p": 0.9,
                           "top_k": 0, "min_p": 0.0}},
        "neg": {"class_type": "ConditioningZeroOut", "inputs": {"conditioning": ["pos", 0]}},
        "empty": {"class_type": "EmptyAceStep1.5LatentAudio", "inputs": {"seconds": float(seconds), "batch_size": 1}},
        "sample": {"class_type": "KSampler",
                   "inputs": {"model": ["shift", 0], "positive": ["pos", 0], "negative": ["neg", 0],
                              "latent_image": ["empty", 0], "seed": seed, "steps": 8, "cfg": 1.0,
                              "sampler_name": "euler", "scheduler": "simple", "denoise": 1.0}},
        "decode": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["sample", 0], "vae": ["ckpt", 2]}},
        "save": {"class_type": "SaveAudio", "inputs": {"audio": ["decode", 0], "filename_prefix": prefix}},
    }


def wan_i2v(cfg, image_name, prompt, seed, prefix, frames):
    """Wan 2.2 TI2V-5B, image to video: PNG frames out (24 fps)."""
    return {
        "unet": {"class_type": "UNETLoader", "inputs": {"unet_name": "wan2.2_ti2v_5B_fp16.safetensors", "weight_dtype": cfg.get("weight_dtype", "default")}},
        "clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "umt5_xxl_fp8_e4m3fn_scaled.safetensors", "type": "wan", "device": "default"}},
        "vae": {"class_type": "VAELoader", "inputs": {"vae_name": "wan2.2_vae.safetensors"}},
        "shift": {"class_type": "ModelSamplingSD3", "inputs": {"model": ["unet", 0], "shift": cfg["shift"]}},
        "pos": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": prompt}},
        "neg": {"class_type": "CLIPTextEncode", "inputs": {"clip": ["clip", 0], "text": WAN_NEGATIVE}},
        "img": {"class_type": "LoadImage", "inputs": {"image": image_name}},
        "latent": {"class_type": "Wan22ImageToVideoLatent",
                   "inputs": {"vae": ["vae", 0], "start_image": ["img", 0], "width": cfg["width"],
                              "height": cfg["height"], "length": frames, "batch_size": 1}},
        "sample": {"class_type": "KSampler",
                   "inputs": {"model": ["shift", 0], "positive": ["pos", 0], "negative": ["neg", 0],
                              "latent_image": ["latent", 0], "seed": seed, "steps": cfg["steps"], "cfg": cfg["cfg"],
                              "sampler_name": "uni_pc", "scheduler": "simple", "denoise": 1.0}},
        "decode": {"class_type": "VAEDecodeTiled",
                   "inputs": {"samples": ["sample", 0], "vae": ["vae", 0], "tile_size": 512, "overlap": 64,
                              "temporal_size": 64, "temporal_overlap": 8}},
        "save": {"class_type": "SaveImage", "inputs": {"images": ["decode", 0], "filename_prefix": prefix}},
    }
