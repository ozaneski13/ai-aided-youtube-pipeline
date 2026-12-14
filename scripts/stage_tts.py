"""Stage: speech, per language. One reference clip per voice and language (kept for the whole series): the first
language's is designed from a text description, another language's is cloned from the first language's clip so it
stays the same person, or designed too where the series file says so (speech_i18n.<lang>.voice = "design"). Then
every line of the episode is spoken in each language by cloning that language's clip; names listed in
speech_i18n.<lang>.spoken_names are spoken in that spelling (the captions keep the name).
Every take is transcribed in its language; a take that does not match its text is spoken again with another seed.
Run with .venv-tts.

Usage: python scripts/stage_tts.py <series> <episode id> [<episode id> ...] [--langs en,tr]
Writes runs/<series>/voices/<lang>/ and runs/<series>/<ep>/<lang>/tts/.
"""
import difflib
import os
import random
import re
import sys
import zlib
from pathlib import Path

import numpy as np

from common import (MODELS, episode_args, episode_languages, for_each_episode, log, memory_gate, read_json, run_dir,
                    series_dir, setup_env, text_for, timed, write_json)
from languages import norm_words, profile

setup_env()
import torch  # noqa: E402

# ctranslate2 needs cuBLAS 12 on PATH; the cu128 torch wheel ships it in torch/lib.
os.environ["PATH"] = os.path.join(os.path.dirname(torch.__file__), "lib") + os.pathsep + os.environ["PATH"]
import librosa  # noqa: E402
import soundfile as sf  # noqa: E402

MAX_TAKES = 5


def edit_distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, y in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (x != y))
    return row[-1]


def allowed_errors(n_words):
    return 0 if n_words < 6 else (1 if n_words < 20 else 2)


def token_times(tts_text, heard, duration, lang):
    """Start and end time of every whitespace-separated token of tts_text, from the recognised words."""
    tokens = tts_text.split()
    units = [(i, w) for i, tok in enumerate(tokens) for w in norm_words(tok, lang)]
    heard_units = [(w, s, e) for raw, s, e in heard for w in norm_words(raw, lang)]
    start, end = [None] * len(tokens), [None] * len(tokens)
    matcher = difflib.SequenceMatcher(a=[w for _, w in units], b=[w for w, _, _ in heard_units], autojunk=False)
    for block in matcher.get_matching_blocks():
        for k in range(block.size):
            ti = units[block.a + k][0]
            _, s, e = heard_units[block.b + k]
            start[ti] = s if start[ti] is None else min(start[ti], s)
            end[ti] = e if end[ti] is None else max(end[ti], e)
    i = 0
    while i < len(tokens):  # tokens the recogniser missed share the gap between their neighbours
        if start[i] is not None:
            i += 1
            continue
        j = i
        while j < len(tokens) and start[j] is None:
            j += 1
        left = end[i - 1] if i > 0 else 0.0
        right = start[j] if j < len(tokens) else duration
        step = max(right - left, 0.0) / (j - i)
        for k in range(i, j):
            start[k], end[k] = left + step * (k - i), left + step * (k - i + 1)
        i = j
    return [{"t": tok, "start": round(float(s), 3), "end": round(float(e), 3)}
            for tok, s, e in zip(tokens, start, end)]


def seed_everything(seed):
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def tidy(wav, sr):
    """Trim silence, add short fades, bring every line to the same level."""
    wav, _ = librosa.effects.trim(wav, top_db=38)
    fade = int(sr * 0.008)
    if len(wav) > 2 * fade:
        ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
        wav[:fade] *= ramp
        wav[-fade:] *= ramp[::-1]
    rms = float(np.sqrt(np.mean(wav ** 2))) or 1e-6
    gain = min(10 ** (-21 / 20) / rms, 0.89 / (float(np.max(np.abs(wav))) or 1e-6))
    pad = np.zeros(int(sr * 0.03), dtype=np.float32)
    return np.concatenate([pad, wav * gain, pad])


class Speaker:
    def __init__(self):
        from voxcpm import VoxCPM
        self.model = VoxCPM.from_pretrained(str(MODELS / "VoxCPM2"), load_denoiser=False, optimize=False,
                                            device="cuda", local_files_only=True)
        self.sr = self.model.tts_model.sample_rate

    def say(self, text, seed, ref=None, ref_text=None):
        seed_everything(seed)
        kw = dict(cfg_value=2.0, inference_timesteps=10, normalize=False, denoise=False)
        if ref:
            kw.update(reference_wav_path=str(ref))
        if ref and ref_text:
            kw.update(prompt_wav_path=str(ref), prompt_text=ref_text)
        wav = self.model.generate(text=text, **kw)
        return tidy(np.asarray(wav, dtype=np.float32).reshape(-1), self.sr)


class Checker:
    def __init__(self):
        from faster_whisper import WhisperModel
        hub = Path.home() / ".cache" / "huggingface" / "hub" / "models--Systran--faster-whisper-large-v3"
        found = sorted(hub.glob("snapshots/*/model.bin"))
        if not found:
            raise RuntimeError("faster-whisper large-v3 not found under %s" % hub)
        path = str(found[-1].parent)
        try:
            self.model = WhisperModel(path, device="cuda", compute_type="int8_float16")
            self.device = "cuda"
        except Exception as exc:
            log("whisper on GPU failed (%s: %s); using CPU" % (type(exc).__name__, exc))
            self.model = WhisperModel(path, device="cpu", compute_type="int8", cpu_threads=8)
            self.device = "cpu"

    def hear(self, wav, sr, lang):
        audio = librosa.resample(wav, orig_sr=sr, target_sr=16000).astype(np.float32)
        segments, _ = self.model.transcribe(audio, language=profile(lang)["whisper"], word_timestamps=True, beam_size=5,
                                            condition_on_previous_text=False)
        return [(w.word, float(w.start), float(w.end)) for seg in segments for w in seg.words]


def heard_as_written(heard, names, lang):
    """The recogniser's (word, start, end) in the form the script is written in: a suffix it wrote as a word of its
    own ("Ali 'nin") joined to the word before (languages that join apostrophes), and a name spoken in the
    language's spelling (`names`: written -> spoken) written as in the captions, as the recogniser usually does."""
    out = []
    for raw, start, end in heard:
        if out and profile(lang)["join_apostrophes"] and raw.strip()[:1] in ("'", "\u2019"):
            prev = out[-1]
            out[-1] = (prev[0] + raw.strip(), prev[1], end)
        else:
            out.append((raw, start, end))
    back = {said: name for name, said in names.items()}
    return [(spoken_names(raw, back), start, end) for raw, start, end in out]


def best_take(speaker, checker, text, base_seed, max_errors, lang, target=None, names=None, **say_kw):
    """Speak text until a take matches `target` (default: text), heard as written (heard_as_written with `names`);
    returns the best take with its check results, its "heard" in the written form."""
    spoken = text[text.index(")") + 1:] if text.startswith("(") else text
    target = norm_words(target if target is not None else spoken, lang)
    pace = profile(lang)["pace"]
    best = None
    for attempt in range(1, MAX_TAKES + 1):
        seed = base_seed + 101 * (attempt - 1)
        wav = speaker.say(text, seed, **say_kw)
        duration = len(wav) / speaker.sr
        heard = heard_as_written(checker.hear(wav, speaker.sr, lang), names or {}, lang)
        errors = edit_distance(target, [w for raw, _, _ in heard for w in norm_words(raw, lang)])
        rate = len(target) / max(duration, 1e-3)
        ok = errors <= max_errors and pace[0] <= rate <= pace[1]
        take = dict(wav=wav, seed=seed, attempts=attempt, errors=errors, duration=round(duration, 3),
                    heard=heard, accepted=ok, asr=" ".join(raw.strip() for raw, _, _ in heard))
        score = (0 if ok else 1, errors, abs(rate - 2.6))
        if best is None or score < best[0]:
            best = (score, take)
        if ok:
            break
        log("  take %d rejected: %d errors, %.1f words/s, heard: %s" % (attempt, errors, rate, take["asr"][:90]))
    best[1]["attempts"] = attempt
    return best[1]


def line_done(record, beat, text, want=None, legacy=None):
    """A line is done when its record exists and was spoken from `text` (the beat's current text in that language)
    by the beat's current speaker, and matches every field of `want`; a record written before a field existed
    counts as having that field's `legacy` value."""
    if record is None or record.get("text") != text or record.get("speaker") != beat["speaker"]:
        return False
    return all(record.get(k, (legacy or {}).get(k)) == v for k, v in (want or {}).items())


def speech_conf(ep, lang):
    return ep.get("speech_i18n", {}).get(lang, {})


def voice_mode(ep, lang):
    """"design" (from the text description) or "clone" (from the first language's clip)."""
    return "design" if lang == ep["languages"][0] else speech_conf(ep, lang).get("voice", "clone")


def legacy_mode(ep, lang):
    return "design" if lang == ep["languages"][0] else "clone"


def spoken_names(text, names):
    for name, said in names.items():
        text = re.sub(r"\b%s\b" % re.escape(name), said, text)
    return text


def tts_text_for(ep, beat, lang, names=True):
    """What the speech model is given: `tts_text` (first language) or `tts_text_i18n[lang]` where a line's spoken
    form differs from its caption, else the line itself; with the language's spoken_names applied."""
    if lang == ep["languages"][0]:
        text = beat.get("tts_text", beat["text"])
    else:
        text = beat.get("tts_text_i18n", {}).get(lang, text_for(ep, beat, lang))
    return spoken_names(text, speech_conf(ep, lang).get("spoken_names", {})) if names else text


def delivery_for(ep, beat, lang):
    """"off", or "on:<note>" where speech_i18n.<lang>.delivery is on: every line of that language is cloned from the
    reference clip alone (style-controlled cloning) with the beat's `delivery` note in brackets before it."""
    return "on:" + beat.get("delivery", "") if speech_conf(ep, lang).get("delivery") else "off"


def line_wants(ep, beat, lang):
    """(want, legacy) for line_done: the spoken text, voice mode and delivery the line must have been made with."""
    want = dict(tts_text=tts_text_for(ep, beat, lang), voice_mode=voice_mode(ep, lang),
                delivery=delivery_for(ep, beat, lang))
    legacy = dict(tts_text=tts_text_for(ep, beat, lang, names=False), voice_mode=legacy_mode(ep, lang), delivery="off")
    return want, legacy


def ref_text_for(ep, v, lang):
    """The sentence voice v's reference clip says in lang: `ref_text`, or `ref_text_i18n[lang]` in other languages."""
    spec = ep["voices"][v]
    text = spec["ref_text"] if lang == ep["languages"][0] else spec.get("ref_text_i18n", {}).get(lang)
    if text is None:
        raise ValueError("%s: voice %s has no %s reference sentence (ref_text_i18n.%s)" % (ep["key"], v, lang, lang))
    return text


_MODELS = []


def load_models(key):
    """The speech model and the recogniser, loaded once per process however many episodes it speaks."""
    if not _MODELS:
        memory_gate(min_vram_gb=7.0)
        with timed(key, "tts.load") as rec:
            _MODELS.extend([Speaker(), Checker()])
            rec["asr_device"] = _MODELS[1].device
    return _MODELS


def make_voice(ep, v, lang, speaker, checker):
    """Voice v's reference clip in lang: designed from its description in the first language (and where
    voice_mode says "design"); in another language cloned from the first language's clip (made first if missing).
    Returns the take."""
    main = ep["languages"][0]
    ref_text = ref_text_for(ep, v, lang)
    say_kw, text = {}, ref_text
    mode = voice_mode(ep, lang)
    if mode == "design":
        text = "(%s)%s" % (ep["voices"][v]["design"], ref_text)
    else:
        main_dir = series_dir(ep["slug"], "voices", main)
        if not (main_dir / (v + ".json")).exists():
            make_voice(ep, v, main, speaker, checker)
        say_kw = dict(ref=main_dir / (v + ".wav"), ref_text=read_json(main_dir / (v + ".json"))["text"])
    n = len(norm_words(ref_text, lang))
    take = best_take(speaker, checker, text, 1000 + zlib.crc32(v.encode()) % 9000, max(allowed_errors(n) - 1, 0),
                     lang, **say_kw)
    voices_dir = series_dir(ep["slug"], "voices", lang)
    sf.write(voices_dir / (v + ".wav"), take["wav"], speaker.sr, subtype="PCM_16")
    write_json(voices_dir / (v + ".json"), {k: take[k] for k in ("seed", "attempts", "errors", "duration", "accepted", "asr")}
               | {"text": ref_text, "mode": mode})
    log("voice %s (%s): %.1f s, %d take(s), %d errors" % (v, lang, take["duration"], take["attempts"], take["errors"]))
    return take


def make(ep, langs):
    for lang in langs:
        make_language(ep, lang)
    return 0


def make_language(ep, lang):
    key = ep["key"]
    voices_dir = series_dir(ep["slug"], "voices", lang)
    used = sorted({b["speaker"] for b in ep["beats"]})
    mode = voice_mode(ep, lang)
    need_voices = [v for v in used
                   if (read_json(voices_dir / (v + ".json")) or {}).get("mode", legacy_mode(ep, lang)) != mode
                   or not (voices_dir / (v + ".json")).exists()]
    for v in need_voices:
        ref_text_for(ep, v, lang)
    lines_dir = run_dir(key, lang, "tts")
    need_lines = []
    for b in ep["beats"]:
        text = text_for(ep, b, lang)
        record = read_json(lines_dir / (b["id"] + ".json"))
        if not line_done(record, b, text, *line_wants(ep, b, lang)):
            need_lines.append((b, text, tts_text_for(ep, b, lang)))
            if record is not None:
                log("line %s (%s): text or speaker changed since it was spoken; speaking it again" % (b["id"], lang))
    if not need_voices and not need_lines:
        log("speech %s: nothing to do" % lang)
        return
    speaker, checker = load_models(key)

    if need_voices:
        with timed(key, "tts.voices", lang=lang, count=len(need_voices)) as rec:
            takes = [make_voice(ep, v, lang, speaker, checker) for v in need_voices]
            rec.update(audio_seconds=round(sum(t["duration"] for t in takes), 1), takes=sum(t["attempts"] for t in takes))

    if need_lines:
        with timed(key, "tts.lines", lang=lang, count=len(need_lines)) as rec:
            seconds = takes = 0
            for beat, shown, tts_text in need_lines:
                v = beat["speaker"]
                if len(tts_text.split()) != len(shown.split()):
                    raise ValueError("%s %s: text and tts_text must have the same number of words" % (beat["id"], lang))
                ref = read_json(voices_dir / (v + ".json"))
                written = tts_text_for(ep, beat, lang, names=False)
                target = norm_words(written, lang)
                delivery = delivery_for(ep, beat, lang)
                note = delivery[3:] if delivery != "off" else ""
                take = best_take(speaker, checker, "(%s)%s" % (note, tts_text) if note else tts_text,
                                 2000 + zlib.crc32(beat["id"].encode()) % 9000,
                                 allowed_errors(len(target)), lang, target=written,
                                 names=speech_conf(ep, lang).get("spoken_names", {}),
                                 ref=voices_dir / (v + ".wav"), ref_text=None if delivery != "off" else ref["text"])
                sf.write(lines_dir / (beat["id"] + ".wav"), take["wav"], speaker.sr, subtype="PCM_16")
                tokens = token_times(written, take["heard"], take["duration"], lang)
                for tok, word in zip(tokens, shown.split()):
                    tok["t"] = word
                write_json(lines_dir / (beat["id"] + ".json"),
                           {"id": beat["id"], "speaker": v, "text": shown, "tts_text": tts_text, "voice_mode": mode,
                            "delivery": delivery,
                            "tokens": tokens}
                           | {k: take[k] for k in ("seed", "attempts", "errors", "duration", "accepted", "asr")})
                seconds += take["duration"]
                takes += take["attempts"]
                log("line %s %s (%s): %.2f s, %d take(s), %d errors%s" % (beat["id"], lang, v, take["duration"], take["attempts"],
                                                                          take["errors"], "" if take["accepted"] else "  NOT ACCEPTED"))
            rec.update(audio_seconds=round(seconds, 1), takes=takes,
                       peak_vram_gib=round(torch.cuda.max_memory_allocated() / 2 ** 30, 2))


def main(argv=None):
    setup_env()
    args = episode_args(__doc__, langs=True).parse_args(argv)
    return for_each_episode(args.series, args.episodes, lambda ep: make(ep, episode_languages(ep, args.langs)), args.results)


if __name__ == "__main__":
    sys.exit(main())
