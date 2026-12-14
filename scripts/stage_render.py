"""Stage: render, per language. Picture (moving stills and motion clips) from that language's timeline, sound mix,
captions, final file. Run with .venv-comfy.

Usage: python scripts/stage_render.py <series> <episode id> [<episode id> ...] [--langs en,tr] [--clip-upscale esrgan|lanczos] [--tag name]
Writes runs/<series>/<ep>/<lang>/render/: base.mp4 (picture only), subs.ass, mix.wav, <ep>_<lang>.mp4, and for the
opening (ruling 64, scripts/opening.py) opening.mp4, opening.ass and opening.json. The final file is the opening, then
the episode from its start; without an opening (no cover hook, turned off, no room) it is the episode alone.
"""
import hashlib
import json
import os
import subprocess
import sys

import cv2
import numpy as np

from comfy_client import pipeline_config
from common import (FPS, MODELS, NO_WINDOW, OUT_H, OUT_W, episode_args, episode_languages, field_for, for_each_episode, log,
                    loudness, read_json, run_dir, run_quiet, setup_env, timed, write_json)
import opening
from languages import profile, upper
from stage_i2v import clip_current

MUSIC_BELOW_VOICE = 6.0
COLOUR_TAGS = ["-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv"]
TO_YUV = "scale=out_color_matrix=bt709:out_range=tv,format=yuv420p"


def move_path(move, seconds):
    """Start zoom, end zoom, start centre, end centre (centres as fractions of the image). Slow by design."""
    z = min(0.028 * seconds, 0.13)
    p = min(0.012 * seconds, 0.05)
    room = 1.0 + 2 * p + 0.02
    return {
        "push_in": (1.0, 1.0 + z, (0.5, 0.5), (0.5, 0.47)),
        "pull_out": (1.0 + z, 1.0, (0.5, 0.47), (0.5, 0.5)),
        "pan_left": (room, room, (0.5 + p, 0.5), (0.5 - p, 0.5)),
        "pan_right": (room, room, (0.5 - p, 0.5), (0.5 + p, 0.5)),
        "tilt_up": (room, room, (0.5, 0.5 + p), (0.5, 0.5 - p)),
        "tilt_down": (room, room, (0.5, 0.5 - p), (0.5, 0.5 + p)),
        "drift": (1.03, 1.03 + 0.6 * z, (0.49, 0.51), (0.51, 0.49)),
        "hold": (1.0, 1.0 + 0.35 * z, (0.5, 0.5), (0.5, 0.5)),
        "opening": (1.0, 1.0 + min(0.04 * seconds, 0.16), (0.5, 0.47), (0.5, 0.44)),
    }[move]


def load_master(path):
    """A still, shrunk if it is far larger than needed (the warp below does not antialias big reductions)."""
    img = cv2.imread(str(path), cv2.IMREAD_COLOR)
    h, w = img.shape[:2]
    base = max(OUT_W / w, OUT_H / h)
    if base < 0.75:
        k = base / 0.77
        img = cv2.resize(img, (round(w * k), round(h * k)), interpolation=cv2.INTER_AREA)
    return img


def still_frames(img, n, move):
    """n frames of a slow sub-pixel camera move over a still."""
    h, w = img.shape[:2]
    base = max(OUT_W / w, OUT_H / h)
    z0, z1, c0, c1 = move_path(move, n / FPS)
    for i in range(n):
        t = i / max(n - 1, 1)
        s = base * (z0 + (z1 - z0) * t)
        half_w, half_h = OUT_W / (2 * s), OUT_H / (2 * s)
        cx = min(max((c0[0] + (c1[0] - c0[0]) * t) * w, half_w), w - half_w)
        cy = min(max((c0[1] + (c1[1] - c0[1]) * t) * h, half_h), h - half_h)
        m = np.float32([[s, 0, OUT_W / 2 - s * cx], [0, s, OUT_H / 2 - s * cy]])
        yield cv2.warpAffine(img, m, (OUT_W, OUT_H), flags=cv2.INTER_LANCZOS4, borderMode=cv2.BORDER_REFLECT_101)


class ClipScaler:
    """Brings clip frames to the output size: Real-ESRGAN x4 then down, or plain Lanczos."""

    def __init__(self, mode):
        self.mode = mode
        if mode == "esrgan":
            import torch
            from spandrel import ModelLoader
            self.torch = torch
            self.model = ModelLoader().load_from_file(str(MODELS / "upscale_models" / "realesr-animevideov3.pth")).cuda().eval()

    @staticmethod
    def _fit(h, w):
        scale = max(OUT_W / w, OUT_H / h)
        return round(h * scale), round(w * scale)

    def __call__(self, frames):
        h, w = frames[0].shape[:2]
        nh, nw = self._fit(h, w)
        top, left = (nh - OUT_H) // 2, (nw - OUT_W) // 2
        if self.mode != "esrgan":
            return [cv2.resize(f, (nw, nh), interpolation=cv2.INTER_LANCZOS4)[top:top + OUT_H, left:left + OUT_W] for f in frames]
        torch = self.torch
        with torch.inference_mode():
            x = torch.from_numpy(np.stack(frames)[..., ::-1].copy()).cuda().permute(0, 3, 1, 2).float().div_(255)
            with torch.autocast("cuda", dtype=torch.float16):
                y = self.model(x)
            y = torch.nn.functional.interpolate(y.float(), size=(nh, nw), mode="bicubic", antialias=True).clamp_(0, 1)
            y = y[:, :, top:top + OUT_H, left:left + OUT_W].mul(255).round().byte().permute(0, 2, 3, 1).cpu().numpy()
        return [np.ascontiguousarray(f[..., ::-1]) for f in y]


_SCALERS = {}


def clip_scaler(mode):
    """One upscaler per mode for the life of the process (the ESRGAN model loads once for all episodes)."""
    if mode not in _SCALERS:
        _SCALERS[mode] = ClipScaler(mode)
    return _SCALERS[mode]


def clip_frames(folder, n, scaler, usable=None):
    """n frames from a motion clip; if the shot is longer than the clip, the last frame holds with a slow zoom.
    usable = how many frames of the clip are good (set by hand as "use_frames" in the clip's json)."""
    files = sorted(folder.glob("f_*.png"))[:min(n, usable or n)]
    last = None
    for i in range(0, len(files), 4):
        for frame in scaler([cv2.imread(str(f), cv2.IMREAD_COLOR) for f in files[i:i + 4]]):
            last = frame
            yield frame
    if n > len(files):
        yield from still_frames(last, n - len(files), "hold")


def gain_at(i, total, card_frames):
    """Fade in, dim under the end card, fade out."""
    g = min(1.0, (i + 1) / 10)
    into_card = i - (total - card_frames)
    if into_card >= 0:
        g *= max(0.3, 1.0 - 0.7 * into_card / 14)
    return g * min(1.0, (total - i) / 8)


def render_picture(key, timeline, out_path, clip_upscale, use_clips):
    """Encode the picture track; shots named in `use_clips` come from their motion clip, the rest from stills."""
    unknown = []
    for shot in timeline["shots"]:
        try:
            move_path(shot["move"], 1.0)
        except KeyError:
            unknown.append("%s: %s" % (shot["id"], shot["move"]))
    if unknown:
        raise ValueError("unknown camera move(s): %s" % ", ".join(unknown))
    rd = run_dir(key)
    total = timeline["frames"]
    card_frames = round(timeline["end_card_seconds"] * FPS)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", "%dx%d" % (OUT_W, OUT_H), "-r", str(FPS), "-i", "-", "-vf", TO_YUV,
           "-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "constqp", "-qp", "15", "-g", "12", "-bf", "2",
           *COLOUR_TAGS, "-an", str(out_path)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=NO_WINDOW)
    scaler = None
    clips = stills = 0
    i = 0
    for shot in timeline["shots"]:
        n = shot["end_f"] - shot["start_f"]
        clip_dir = rd / "clips" / shot["id"]
        if shot["id"] in use_clips:
            clip = read_json(rd / "clips" / (shot["id"] + ".json"))
            scaler = scaler or clip_scaler(clip_upscale)
            frames = clip_frames(clip_dir, n, scaler, clip.get("use_frames"))
            clips += 1
        else:
            frames = still_frames(load_master(rd / "stills" / (shot["id"] + ".png")), n, shot["move"])
            stills += 1
        for frame in frames:
            g = gain_at(i, total, card_frames)
            if g < 0.999:
                frame = cv2.convertScaleAbs(frame, alpha=g)
            enc.stdin.write(frame.tobytes())
            i += 1
    enc.stdin.close()
    if enc.wait() != 0 or i != total:
        raise RuntimeError("picture encode failed (exit %s, %d of %d frames)" % (enc.returncode, i, total))
    return clips, stills


def picture_key(rd, timeline, upscale, clips):
    """Fingerprint of everything the picture track is made from: shots and frames, each used still's size and
    time, each used clip's record, the clip upscaler. A different key means base.mp4 is out of date."""
    h = hashlib.sha1(json.dumps([timeline["shots"], timeline["frames"]], sort_keys=True).encode("utf-8"))
    for shot in timeline["shots"]:
        if shot["id"] in clips:
            h.update((rd / "clips" / (shot["id"] + ".json")).read_text(encoding="utf-8").encode("utf-8"))
        else:
            st = (rd / "stills" / (shot["id"] + ".png")).stat()
            h.update(("%s %d %d" % (shot["id"], st.st_size, st.st_mtime_ns)).encode("utf-8"))
    h.update(upscale.encode("utf-8"))
    return h.hexdigest()


def ass_time(t):
    cs = int(round(t * 100))
    return "%d:%02d:%02d.%02d" % (cs // 360000, cs // 6000 % 60, cs // 100 % 60, cs % 100)


def ass_colour(rgb):
    """RRGGBB to the BBGGRR form that ASS override tags use."""
    return "&H%s%s%s&" % (rgb[4:6], rgb[2:4], rgb[0:2])


def write_captions(ep, timeline, path, lang):
    """Burned-in captions as ASS in the language's font, upper case and labels; libass shapes every script, and a
    right-to-left language's lines are wrapped in embedding marks."""
    prof = profile(lang)
    rtl = "‫%s‬" if prof["rtl"] else "%s"
    font = prof["font"]
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: %d
PlayResY: %d
ScaledBorderAndShadow: yes
WrapStyle: 0
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,%s,78,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,6,2,2,100,180,520,1
Style: Tag,%s,40,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,3,0,1,4,1,8,60,60,215,1
Style: End,%s,84,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,6,2,5,80,80,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" % (OUT_W, OUT_H, font, font, font)
    rows = ["Dialogue: 0,%s,%s,Tag,,0,0,0,,{\\fad(250,400)}%s"
            % (ass_time(0.2), ass_time(3.4), rtl % ("%s  ·  %s %d" % (upper(field_for(ep, "series", lang), lang), prof["episode"], ep["number"])))]
    for cap in timeline["captions"]:
        colour = ass_colour(ep["voices"][cap["speaker"]]["caption_color"])
        rows.append("Dialogue: 0,%s,%s,Cap,,0,0,0,,{\\fad(50,0)\\c%s}%s" % (ass_time(cap["start"]), ass_time(cap["end"]), colour, rtl % cap["text"]))
    card_start = timeline["seconds"] - timeline["end_card_seconds"] + 0.3
    rows.append("Dialogue: 1,%s,%s,End,,0,0,0,,{\\fad(350,250)}{\\fs44}%s\\N{\\fs70}%s"
                % (ass_time(card_start), ass_time(timeline["seconds"]), rtl % prof["next_episode"],
                   rtl % upper(field_for(ep, "next_title", lang), lang)))
    path.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")


def render_opening(cover, frames, out_path):
    """The opening's picture: the cover still, pushing in faster than any shot of the episode."""
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "rawvideo", "-pix_fmt", "bgr24",
           "-s", "%dx%d" % (OUT_W, OUT_H), "-r", str(FPS), "-i", "-", "-vf", TO_YUV,
           "-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-rc", "constqp", "-qp", "15", "-g", "12", "-bf", "2",
           *COLOUR_TAGS, "-an", str(out_path)]
    enc = subprocess.Popen(cmd, stdin=subprocess.PIPE, creationflags=NO_WINDOW)
    n = 0
    for frame in still_frames(load_master(cover), frames, "opening"):
        enc.stdin.write(frame.tobytes())
        n += 1
    enc.stdin.close()
    if enc.wait() != 0 or n != frames:
        raise RuntimeError("opening encode failed (exit %s, %d of %d frames)" % (enc.returncode, n, frames))


def write_opening_captions(ep, plan, path, lang):
    """The opening's text: the hook, large, from the first frame (it pops in over 0.18 s), and the piece of the line
    in the usual caption style and the speaker's colour."""
    prof = profile(lang)
    rtl = "‫%s‬" if prof["rtl"] else "%s"
    font = prof["font"]
    head = """[Script Info]
ScriptType: v4.00+
PlayResX: %d
PlayResY: %d
ScaledBorderAndShadow: yes
WrapStyle: 0
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,%s,78,&H00FFFFFF,&H000000FF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,6,2,2,100,180,520,1
Style: Hook,%s,124,&H004DE1FF,&H000000FF,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,9,3,8,70,70,300,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""" % (OUT_W, OUT_H, font, font)
    rows = ["Dialogue: 1,%s,%s,Hook,,0,0,0,,{\\fscx135\\fscy135\\t(0,180,\\fscx100\\fscy100)}%s"
            % (ass_time(0), ass_time(plan["seconds"]), rtl % plan["hook"])]
    colour = ass_colour(ep["voices"][plan["speaker"]]["caption_color"])
    for cap in plan["captions"]:
        rows.append("Dialogue: 0,%s,%s,Cap,,0,0,0,,{\\fad(50,0)\\c%s}%s"
                    % (ass_time(cap["start"]), ass_time(cap["end"]), colour, rtl % cap["text"]))
    path.write_text(head + "\n".join(rows) + "\n", encoding="utf-8")


def final_command(out_name, timeline, plan):
    """ffmpeg arguments for the final file, run in the render folder: the episode with its captions and mix, after
    the opening when there is one (its picture and captions, and its piece of the same mix)."""
    enc = ["-c:v", "h264_nvenc", "-preset", "p7", "-tune", "hq", "-profile:v", "high", "-rc", "vbr", "-b:v", "8M",
           "-maxrate", "12M", "-bufsize", "16M", "-multipass", "fullres", "-spatial-aq", "1", "-temporal-aq", "1",
           "-rc-lookahead", "32", "-bf", "2", "-g", "12", *COLOUR_TAGS,
           "-c:a", "aac", "-b:a", "320k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart"]
    if plan is None:
        return ["ffmpeg", "-hide_banner", "-y", "-i", "base.mp4", "-i", "mix.wav", "-vf", "ass=subs.ass," + TO_YUV,
                *enc, "-shortest", out_name]
    o, s = plan["seconds"], timeline["seconds"]
    graph = ("[0:v]ass=opening.ass,setpts=PTS-STARTPTS[ov];[1:v]ass=subs.ass,setpts=PTS-STARTPTS[mv];"
             "[2:a]asplit=2[a0][a1];"
             "[a0]atrim=start=%.4f:duration=%.4f,asetpts=PTS-STARTPTS,afade=t=in:d=0.03,afade=t=out:st=%.4f:d=0.12[oa];"
             "[a1]atrim=duration=%.4f,asetpts=PTS-STARTPTS[ma];"
             "[ov][oa][mv][ma]concat=n=2:v=1:a=1[cv][a];[cv]%s[v]"
             % (plan["start"], o, max(o - 0.12, 0.0), s, TO_YUV))
    return ["ffmpeg", "-hide_banner", "-y", "-i", "opening.mp4", "-i", "base.mp4", "-i", "mix.wav",
            "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *enc, out_name]


def mix_audio(voice, music, render_dir, seconds):
    """Voice over ducked music, then two-pass loudness normalisation to -14 LUFS."""
    mix = render_dir / "mix.wav"
    stereo = "aformat=sample_rates=48000:channel_layouts=stereo"
    if music.exists():
        # Between lines the music sits MUSIC_BELOW_VOICE dB under the voice; while someone speaks the
        # compressor takes it down about 10 dB more.
        gain = loudness(voice)[0] - MUSIC_BELOW_VOICE - loudness(music)[0]
        graph = ("[0:a]%s,asplit=2[v][sc];[1:a]%s,volume=%.1fdB,afade=t=in:d=0.8,afade=t=out:st=%.2f:d=2.5[m];"
                 "[m][sc]sidechaincompress=threshold=0.02:ratio=5:attack=15:release=500:knee=3[duck];"
                 "[v][duck]amix=inputs=2:duration=first:normalize=0[out]") % (stereo, stereo, gain, seconds - 2.5)
        inputs = ["-i", voice, "-i", music]
    else:
        log("no music file: voice only")
        graph, inputs = "[0:a]%s[out]" % stereo, ["-i", voice]
    run_quiet(["ffmpeg", "-hide_banner", "-y", *inputs, "-filter_complex", graph, "-map", "[out]", "-t", "%.3f" % seconds,
               "-c:a", "pcm_s24le", render_dir / "mix_raw.wav"])
    target = "loudnorm=I=-14:TP=-1.5:LRA=11"
    probe = run_quiet(["ffmpeg", "-hide_banner", "-i", render_dir / "mix_raw.wav", "-af", target + ":print_format=json", "-f", "null", "-"])
    m = json.loads(probe.stderr[probe.stderr.rindex("{"):probe.stderr.rindex("}") + 1])
    second = (target + ":measured_I=%s:measured_TP=%s:measured_LRA=%s:measured_thresh=%s:offset=%s:linear=true"
              % (m["input_i"], m["input_tp"], m["input_lra"], m["input_thresh"], m["target_offset"]))
    run_quiet(["ffmpeg", "-hide_banner", "-y", "-i", render_dir / "mix_raw.wav", "-af", second, "-ar", "48000", "-c:a", "pcm_s24le", mix])
    return float(m["input_i"])


def main(argv=None):
    setup_env()
    ap = episode_args(__doc__, langs=True)
    ap.add_argument("--clip-upscale", choices=["esrgan", "lanczos"], default=None)
    ap.add_argument("--tag", default="", help="write to runs/<series>/<ep>/<lang>/render_<tag> instead of render (trial renders)")
    args = ap.parse_args(argv)
    return for_each_episode(args.series, args.episodes, lambda ep: make(ep, args), args.results)


def make(ep, args):
    for lang in episode_languages(ep, args.langs):
        make_language(ep, lang, args)
    return 0


def make_language(ep, lang, args):
    """One language's final file. Stills and clips are the episode's (shared by its languages); timeline, voice,
    captions and every output are the language's own."""
    key = ep["key"]
    rd, ld = run_dir(key), run_dir(key, lang)
    render_dir = run_dir(key, lang, "render" + ("_" + args.tag if args.tag else ""))
    timeline = read_json(ld / "timeline.json")
    if timeline is None:
        raise SystemExit("no %s timeline yet" % lang)
    clip_upscale = args.clip_upscale or pipeline_config()["render"]["clip_upscale"]
    shots = {s["id"]: s for b in ep["beats"] for s in b["shots"]}
    clips = set()
    for shot in timeline["shots"]:
        if clip_current(rd, shots[shot["id"]], ep["clip_style_tag"]):
            clips.add(shot["id"])
        elif (rd / "clips" / (shot["id"] + ".json")).exists():
            log("render: clip %s is out of date or no longer in the episode; using the still" % shot["id"])
    base, key_path = render_dir / "base.mp4", render_dir / "base.json"
    pkey = picture_key(rd, timeline, clip_upscale, clips)
    old = read_json(key_path)
    why = ("no picture track yet" if not base.exists() else "no key for the picture track" if old is None
           else "its inputs changed" if old.get("key") != pkey else None)
    if why:
        log("render %s: making the picture track (%s)" % (lang, why))
        tmp = render_dir / "base.partial.mp4"
        with timed(key, "render.picture", lang=lang, frames=timeline["frames"], clip_upscale=clip_upscale) as rec:
            rec["clips"], rec["stills"] = render_picture(key, timeline, tmp, clip_upscale, clips)
        os.replace(tmp, base)
        write_json(key_path, dict(key=pkey))
    with timed(key, "render.audio", lang=lang):
        measured = mix_audio(ld / "voice.wav", rd / "music.flac", render_dir, timeline["seconds"])
        log("mix measured %.1f LUFS before normalisation" % measured)
    write_captions(ep, timeline, render_dir / "subs.ass", lang)
    plan, why_not = opening.plan(ep, timeline, ld / "tts", lang)
    cover = rd / "stills" / "cover.png"
    if plan and not cover.exists():
        plan, why_not = None, "no cover still"
    (render_dir / "opening.json").unlink(missing_ok=True)
    if plan:
        render_opening(cover, plan["frames"], render_dir / "opening.mp4")
        write_opening_captions(ep, plan, render_dir / "opening.ass", lang)
        log("render %s: opening %.2f s, %s (%s) under %r: %s" % (lang, plan["seconds"], plan["beat"], plan["side"],
                                                                  plan["hook"], plan["words"]))
    else:
        log("render %s: no opening (%s)" % (lang, why_not))
    out_name = "%s_%s.mp4" % (ep["id"], lang)
    with timed(key, "render.final", lang=lang):
        run_quiet(final_command(out_name, timeline, plan), log_path=render_dir / "final_encode.log", cwd=render_dir)
    if plan:
        write_json(render_dir / "opening.json", plan)
    log("final file: %s" % (render_dir / out_name))


if __name__ == "__main__":
    sys.exit(main())
