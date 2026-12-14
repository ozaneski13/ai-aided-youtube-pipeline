"""Stage: timeline, per language. Lays the spoken lines end to end, gives every shot its frames, cuts the captions
and writes the voice track. The picture follows the sound: nothing here depends on images. Run with .venv-tts.

Usage: python scripts/stage_timeline.py <series> <episode id> [<episode id> ...] [--langs en,tr]
Reads runs/<series>/<ep>/<lang>/tts/, writes runs/<series>/<ep>/<lang>/timeline.json and voice.wav.
"""
import sys

import numpy as np
import soundfile as sf

from common import FPS, episode_args, episode_languages, for_each_episode, log, read_json, run_dir, run_quiet, setup_env, write_json
from captions import caption_chunks, caption_text

LEAD_IN = 0.45          # silence before the first line
SPEECH_OFFSET = 0.12    # a line starts this long after the cut to its first shot
PAD_AFTER = 0.45        # default pause after a line
MIN_SHOT = 1.7          # a beat drops optional shots rather than cut faster than this
MAX_SECONDS = 175       # Shorts limit is 180 s
MIN_PAD = 0.15          # over the limit, pauses shrink down to this first
MAX_SPEEDUP = 1.08      # then speech is sped up by at most this factor (pitch kept); past that the episode fails


def build_captions(spoken, lang):
    """On-screen captions for (speech start, speaker, word tokens) of every line in order, upper case by the
    language's rules. A caption ends no later than the next one starts."""
    captions = []
    for speech_start, speaker, tokens in spoken:
        chunks = caption_chunks(tokens)
        for k, chunk in enumerate(chunks):
            c_start = speech_start + max(chunk[0]["start"] - 0.04, 0.0)
            c_end = speech_start + (chunks[k + 1][0]["start"] - 0.04 if k + 1 < len(chunks) else chunk[-1]["end"] + 0.3)
            captions.append(dict(start=round(c_start, 3), end=round(max(c_end, c_start + 0.25), 3),
                                 text=caption_text(chunk, lang), speaker=speaker))
    for cap, nxt in zip(captions, captions[1:]):
        cap["end"] = min(cap["end"], nxt["start"])
    return captions


def choose_shots(shots, slot):
    """Keep as many shots as the slot can hold at a watchable pace; optional ones go first."""
    chosen = list(shots)
    while len(chosen) > 1 and slot / len(chosen) < MIN_SHOT:
        optional = [s for s in chosen if s.get("optional")]
        chosen.remove(optional[-1] if optional else chosen[-1])
    return chosen


def pause_after(ep, i, pad, pauses):
    """The pause after line i: `pad`, or with `pauses` (series speech_i18n.<lang>.pauses) by what comes next: the
    same speaker, another speaker, or another place. A beat's own pad_after wins."""
    beats = ep["beats"]
    if "pad_after" in beats[i]:
        return beats[i]["pad_after"]
    if not pauses or i + 1 == len(beats):
        return pad
    here, nxt = beats[i], beats[i + 1]
    if nxt.get("loc") != here.get("loc"):
        return pauses["new_place"]
    return pauses["new_speaker"] if nxt["speaker"] != here["speaker"] else pauses["same_speaker"]


def layout(ep, lines, pad, speed, pauses=None):
    """Lines end to end with the pause_after each and speech `speed` times faster.
    Returns (beats, shots, spoken, frames)."""
    beats, shots, spoken = [], [], []
    t = 0.0
    for i, beat in enumerate(ep["beats"]):
        line = lines[beat["id"]]
        start = t
        speech_start = start + (LEAD_IN if i == 0 else SPEECH_OFFSET)
        speech_end = speech_start + line["duration"] / speed
        end = speech_end + pause_after(ep, i, pad, pauses)
        if i == len(ep["beats"]) - 1:
            end += ep["end_card_seconds"]
        beats.append(dict(id=beat["id"], speaker=beat["speaker"], kind=beat["kind"], start=round(start, 3),
                          end=round(end, 3), speech_start=round(speech_start, 3), speech_end=round(speech_end, 3)))
        chosen = choose_shots(beat["shots"], end - start)
        f0, f1 = round(start * FPS), round(end * FPS)
        for k, shot in enumerate(chosen):
            a = f0 + round((f1 - f0) * k / len(chosen))
            b = f0 + round((f1 - f0) * (k + 1) / len(chosen))
            shots.append(dict(id=shot["id"], beat=beat["id"], start_f=a, end_f=b, move=shot.get("move", "hold")))
        tokens = line["tokens"] if speed == 1.0 else [dict(tk, start=tk["start"] / speed, end=tk["end"] / speed)
                                                       for tk in line["tokens"]]
        spoken.append((speech_start, beat["speaker"], tokens))
        t = end
    return beats, shots, spoken, shots[-1]["end_f"]


def fit_timeline(ep, lines, pauses=None):
    """Lay out the episode within MAX_SECONDS: as is if it fits (with `pauses` if given); else one shorter pause
    after every line (down to MIN_PAD); else speech sped up (at most MAX_SPEEDUP). Returns (pad, speed, beats,
    shots, spoken, frames); SystemExit if it cannot fit."""
    pad, speed = PAD_AFTER, 1.0
    beats, shots, spoken, frames = layout(ep, lines, pad, speed, pauses)
    over = frames / FPS - MAX_SECONDS
    if over > 0:
        pad = max(MIN_PAD, PAD_AFTER - (over + 0.1) / len(ep["beats"]))
        beats, shots, spoken, frames = layout(ep, lines, pad, speed)
        over = frames / FPS - MAX_SECONDS
    if over > 0:
        speech = sum(lines[b["id"]]["duration"] for b in ep["beats"])
        speed = speech / (speech - over - 0.1)
        if speed > MAX_SPEEDUP:
            raise SystemExit("episode needs speech %.1f %% faster to fit %d s (limit %.0f %%): shorten the script"
                             % ((speed - 1) * 100, MAX_SECONDS, (MAX_SPEEDUP - 1) * 100))
        beats, shots, spoken, frames = layout(ep, lines, pad, speed)
    return pad, speed, beats, shots, spoken, frames


def faster(wav_path, speed, tmp_dir):
    """The line's audio `speed` times faster with its pitch kept (ffmpeg atempo)."""
    out = tmp_dir / ("fast_" + wav_path.name)
    run_quiet(["ffmpeg", "-hide_banner", "-y", "-i", wav_path, "-filter:a", "atempo=%.5f" % speed, out])
    return out


def make(ep, langs):
    for lang in langs:
        make_language(ep, lang)
    return 0


def make_language(ep, lang):
    key = ep["key"]
    rd = run_dir(key, lang)
    lines = {b["id"]: read_json(rd / "tts" / (b["id"] + ".json")) for b in ep["beats"]}
    missing = [k for k, v in lines.items() if v is None]
    if missing:
        raise SystemExit("no speech yet (%s) for: %s" % (lang, ", ".join(missing)))

    pauses = ep.get("speech_i18n", {}).get(lang, {}).get("pauses")
    pad, speed, beats, shots, spoken, frames = fit_timeline(ep, lines, pauses)
    if (pad, speed) != (PAD_AFTER, 1.0):
        log("%s %s: fitted into %d s: pauses %.2f s, speech %.1f %% faster" % (key, lang, MAX_SECONDS, pad, (speed - 1) * 100))
    captions = build_captions(spoken, lang)
    seconds = frames / FPS

    sr = sf.info(rd / "tts" / (ep["beats"][0]["id"] + ".wav")).samplerate
    voice = np.zeros(int(round(seconds * sr)) + sr, dtype=np.float32)
    for beat in beats:
        wav_path = rd / "tts" / (beat["id"] + ".wav")
        if speed != 1.0:
            wav_path = faster(wav_path, speed, run_dir(key, lang, "fit"))
        wav, wav_sr = sf.read(wav_path, dtype="float32")
        assert wav_sr == sr
        a = int(round(beat["speech_start"] * sr))
        voice[a:a + len(wav)] += wav
    voice = voice[:int(round(seconds * sr))]
    sf.write(rd / "voice.wav", voice, sr, subtype="PCM_16")

    timeline = dict(
        fps=FPS, frames=frames, seconds=round(seconds, 3), end_card_seconds=ep["end_card_seconds"],
        speech_seconds=round(sum(l["duration"] for l in lines.values()), 2),
        beats=beats, shots=shots, captions=captions)
    if (pad, speed) != (PAD_AFTER, 1.0):
        timeline["fit"] = dict(pad_after=round(pad, 3), speech_speed=round(speed, 4))
    elif pauses:
        timeline["pauses"] = pauses
    write_json(rd / "timeline.json", timeline)
    used = {s["id"] for s in shots}
    dropped = [s["id"] for b in ep["beats"] for s in b["shots"] if s["id"] not in used]
    log("timeline %s: %.1f s, %d frames, %d shots (%d dropped: %s), %d captions, average shot %.1f s"
        % (lang, seconds, frames, len(shots), len(dropped), ",".join(dropped) or "-", len(captions), seconds / len(shots)))


def main(argv=None):
    setup_env()
    args = episode_args(__doc__, langs=True).parse_args(argv)
    return for_each_episode(args.series, args.episodes, lambda ep: make(ep, episode_languages(ep, args.langs)), args.results)


if __name__ == "__main__":
    sys.exit(main())
