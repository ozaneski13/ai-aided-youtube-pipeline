"""The opening (ruling 64): before an episode runs from its start, its strongest moment plays for a few seconds, so a
stranger in the Shorts feed is held by something that matters from the first frame. Picture: the episode's cover
still (the one image made to stop a thumb, faces close) pushing in. Sound and captions: a short piece of one line of
the episode, taken from the episode's own mix. On top, from the first frame, the cover hook in large letters.

Which line: the episode's "opening": {"beat": "bNN", "from": "start" | "end"} (the writer picks it, story-format);
without one, the last dialogue line that is not the first beat. The piece is whole sentences of that line from its
start (or up to its end), at most MAX_SPEECH seconds of speech; if no sentence fits, it ends (or starts) at a comma;
failing that one whole sentence of up to LONG_SPEECH plays, and only a longer one is cut between two words. The series key "hook_opening": false turns it off.

plan() is pure: render draws what it returns and writes it to render/opening.json; the check and the weekly
compilation read that file to know how long the opening is."""
from captions import caption_chunks, caption_text
from common import FPS, read_json
from languages import upper

MAX_SPEECH = 4.0      # seconds of speech at most in the opening
MIN_SPEECH = 1.5      # a whole-sentence piece shorter than this is lengthened to a comma if one fits
LONG_SPEECH = 6.0     # one whole sentence longer than MAX_SPEECH plays whole up to this, rather than cut mid-phrase
LEAD = 0.12           # sound before the first word
TAIL = 0.3            # sound after the last word
LIMIT = 175.0         # the check's ceiling for a whole episode (Shorts limit 180 s less 5)
MIN_ROOM = 1.0        # less speech than this fits under the ceiling: no opening
SENTENCE_END = ".?!"
CLAUSE_END = ".?!,;:"
QUOTES = "\"”’'"


def enabled(ep):
    return ep.get("hook_opening", True) is not False


def choice(ep):
    """(beat id, "start" or "end"): the episode's own choice, else its last dialogue line after the first beat."""
    chosen = ep.get("opening")
    if chosen:
        return chosen["beat"], chosen.get("from", "start")
    later = ep["beats"][1:] or ep["beats"]
    spoken = [b for b in later if b.get("kind") == "dialogue"] or later
    return spoken[-1]["id"], "start"


def hook_text(ep, lang):
    """The cover hook in a language, or None."""
    cover = ep.get("cover") or {}
    hook = cover.get("hook") if lang == ep["languages"][0] else cover.get("hook_i18n", {}).get(lang)
    return hook.strip() if isinstance(hook, str) and hook.strip() else None


def _ends(tok, marks):
    return tok["t"].rstrip(QUOTES)[-1:] in marks


def span(tokens, side, max_s, long_s=None):
    """(first, last) token index of the piece of a line, from its start or up to its end. In this order: whole
    sentences of MIN_SPEECH to max_s seconds (as many as fit); a piece ending (or starting) at a comma, MIN_SPEECH to
    max_s; one whole sentence of up to long_s; a shorter whole piece; and only failing all that, a cut between words."""
    last = len(tokens) - 1
    long_s = max_s if long_s is None else long_s
    if side == "end":
        def cuts(marks):
            return [0] + [k + 1 for k in range(last) if _ends(tokens[k], marks)]

        def dur(i):
            return tokens[last]["end"] - tokens[i]["start"]

        def piece(i):
            return i, last
        longer = -1  # an earlier start is a longer piece
    else:
        def cuts(marks):
            return [k for k in range(last + 1) if _ends(tokens[k], marks) or k == last]

        def dur(j):
            return tokens[j]["end"] - tokens[0]["start"]

        def piece(j):
            return 0, j
        longer = 1
    sentence, clause = cuts(SENTENCE_END), cuts(CLAUSE_END)
    for marks in (sentence, clause):
        ok = [c for c in marks if MIN_SPEECH <= dur(c) <= max_s]
        if ok:
            return piece(max(ok, key=lambda c: longer * c))
    ok = [c for c in sentence if MIN_SPEECH <= dur(c) <= long_s]
    if ok:
        return piece(min(ok, key=lambda c: longer * c))
    ok = [c for c in clause if dur(c) <= max_s] or [c for c in range(last + 1) if dur(c) <= max_s]
    if ok:
        return piece(max(ok, key=lambda c: longer * c))
    return piece(last if side == "end" else 0)


def plan(ep, timeline, tts_dir, lang):
    """What the opening plays, in seconds of the episode's own mix, or (None, why not)."""
    if not enabled(ep):
        return None, "turned off for the series (hook_opening)"
    hook = hook_text(ep, lang)
    if not hook:
        return None, "the episode has no cover hook in %s" % lang
    beat_id, side = choice(ep)
    beats = {b["id"]: b for b in timeline["beats"]}
    if beat_id not in beats:
        return None, "beat %s is not in the timeline" % beat_id
    tb = beats[beat_id]
    take = read_json(tts_dir / (beat_id + ".json"))
    speed = timeline.get("fit", {}).get("speech_speed", 1.0)
    tokens = [dict(t, start=t["start"] / speed, end=t["end"] / speed) for t in (take or {}).get("tokens", [])]
    if not tokens:
        return None, "no word timings for %s" % beat_id
    room = LIMIT - timeline["seconds"] - LEAD - TAIL
    if room < MIN_ROOM:
        return None, "the episode is %.1f s, no room under %d s" % (timeline["seconds"], LIMIT)
    i, j = span(tokens, side, min(MAX_SPEECH, room), min(LONG_SPEECH, room))
    piece = tokens[i:j + 1]
    order = [b["id"] for b in timeline["beats"]]
    nxt = order.index(beat_id) + 1
    stop = timeline["beats"][nxt]["speech_start"] - 0.05 if nxt < len(order) else timeline["seconds"]
    start = max(tb["speech_start"] + piece[0]["start"] - LEAD, 0.0)
    end = min(tb["speech_start"] + piece[-1]["end"] + TAIL, stop)
    frames = int(round((end - start) * FPS))
    seconds = frames / FPS

    def at(t):  # a time in the line's take, in seconds of the opening
        return round(tb["speech_start"] + t - start, 3)
    chunks = caption_chunks(piece)
    captions = []
    for k, chunk in enumerate(chunks):
        c_start = max(at(chunk[0]["start"]) - 0.04, 0.0)
        c_end = at(chunks[k + 1][0]["start"]) - 0.04 if k + 1 < len(chunks) else min(at(chunk[-1]["end"]) + 0.3, seconds)
        captions.append(dict(start=round(c_start, 3), end=round(max(c_end, c_start + 0.25), 3),
                             text=caption_text(chunk, lang)))
    return dict(beat=beat_id, side=side, speaker=tb["speaker"], hook=upper(hook, lang),
                words=" ".join(t["t"] for t in piece), start=round(start, 3), seconds=round(seconds, 4), frames=frames,
                speech_start=at(piece[0]["start"]), speech_end=at(piece[-1]["end"]), captions=captions), None


def offset(render_dir):
    """Seconds of opening at the head of the final file in render_dir (0 for a file rendered without one)."""
    meta = read_json(render_dir / "opening.json")
    return float(meta["seconds"]) if meta else 0.0
