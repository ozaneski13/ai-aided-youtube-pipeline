"""YouTube uploader for finished episodes. No third-party packages (urllib); run with .venv-comfy (Pillow draws the cover).

Usage: python scripts/upload.py <series> <episode> [<episode> ...] [--dry-run] [--publish-at ISO8601Z]

Each language goes to its own channel, set in the series file: youtube.channels maps a language to
{key, channel_id, playlist_id, times_utc (optional, else youtube.publish_times_utc)}. The key names the channel's token,
secrets/youtube/token_<key>.json, written once by the owner with scripts/youtube_auth.py <key>. A language with no channel
entry is skipped with a log line. In a real run, a channel with no token yet is skipped with one "NOT CONFIGURED" line
naming the channel and the sign-in command; the other channels still upload, and the exit code is 78.

Per episode and language (runs/<series>/<ep>/<lang>/render/<ep>_<lang>.mp4), in this order, each step recorded in
runs/<series>/<ep>/<lang>/upload_<key>.json so a relaunch carries on:
  1. videos.insert, resumable. The session URI is recorded before a byte is sent, so a killed run resumes the same
     upload; a record with a video id is never uploaded again (remove the record to upload again). Private;
     publishAt = the channel's first free slot on the day youtube.publish_delay_days ahead (default 1), at least
     MIN_LEAD_HOURS ahead; a recorded time that is no longer that far ahead is recomputed (with an unfinished session,
     the session is dropped and a new one started). containsSyntheticMedia; title, description, defaultLanguage and
     defaultAudioLanguage in the video's language (description: title, the episode's youtube_i18n hook line, previous
     and next episode, playlist, the footer in that language)
  A record with "replace" set (by hand, for a re-cut: YouTube cannot swap a video's file) is moved aside to
     upload_<channel>.replaced-<id>.json and the render goes up as a new video; the old id is kept in "superseded",
     never taken for this episode again by the title search, and never deleted by code: the log asks the owner to delete it
     in Studio.
  With control/REHEARSAL present (the rehearsal), videos go up private with no publish time and a recorded video
     without one keeps none; once the file is gone, the next run gives each of them a slot in episode order (below),
     without uploading again. Slots are handed out in episode order: never before a future slot already held.
  2. thumbnails.set with the Shorts cover, once processing has succeeded; set again whenever the cover changes (the
     record keeps a digest of it). The cover is the episode's own cover still with its hook written on top (an
     episode file without `cover`: its first still with the series' cover_style band)
     A recorded video with no publish time (a private test upload whose schedule was cleared) gets one with
     videos.update, the same way a new upload does
     Before a new upload session, the channel's 50 most recent uploads are searched for a video with the same title;
     one found is recorded instead of uploading a second copy (so removing a record alone no longer uploads again)
  3. playlistItems.insert into the channel's season playlist, unless playlistItems.list finds the video there already
     (skipped when the channel has no playlist_id: an empty one means no playlist)
  4. videos.update of the previous episode: its description gets this episode's link as "next"
If an episode is not uploaded, the later episodes of its channel wait for the next run; the other channels go on.
Quota, rate-limit and server errors and broken connections are retried after BACKOFF_S, then left to the next run;
network and server errors while refreshing a token are left to the next run too. A revoked sign-in (invalid_grant)
fails and names scripts/youtube_auth.py <key>.
Exit code: 0 done (or paused), 1 something failed, EXIT_DEFERRED (75) deferred work is left, EXIT_NOT_CONFIGURED (78)
no OAuth client file or a channel has no token (named on a "NOT CONFIGURED" line, printed whatever the exit code).
control/PAUSE_ALL or control/PAUSE_UPLOAD (AIDIZI_CONTROL moves the folder): nothing is sent, exit 0.
A real run takes the morning run's lock (runs/morning.lock); held by a live process that is not an ancestor of this
one nor named by AIDIZI_LOCK_OWNER (a manual night run or another upload): nothing is sent, exit 75. Under the
morning run that started it: runs.
Every call is appended to the daily quota log runs/_youtube/quota/<Pacific date>.jsonl (quota resets at midnight PT).

Channel and playlist ids come from the series file, never from this code. The OAuth client file and the tokens live
in secrets/youtube/ (git-ignored; AIDIZI_SECRETS moves it). With no client file, or with --dry-run, nothing is sent:
the exact requests are printed instead (no client file without --dry-run: exit 78). research/youtube_api_2026-12-06.md lists what this relies on.
"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import morning_run  # noqa: E402
from common import ROOT, field_for, load_episode, list_episodes, log, read_json, run_dir, run_path, runs_root, write_json  # noqa: E402
from languages import font_path, profile, upper  # noqa: E402
from story import control_dir  # noqa: E402

UTC = datetime.timezone.utc
API = "https://youtube.googleapis.com/youtube/v3"
UPLOAD = "https://www.googleapis.com/upload/youtube/v3/videos"
THUMB = "https://youtube.googleapis.com/upload/youtube/v3/thumbnails/set"
TOKEN_URI = "https://oauth2.googleapis.com/token"
SCOPES = ["https://www.googleapis.com/auth/youtube.force-ssl"]
COST = {"videos.insert": 1, "thumbnails.set": 50, "playlistItems.insert": 50, "videos.update": 50, "videos.list": 1,
        "playlistItems.list": 1, "channels.list": 1}
UPLOAD_BUCKET = {"videos.insert"}
DAILY_UNITS, DAILY_UPLOADS = 10000, 100
EPISODE_UNITS = 160  # one episode and language: about 154 units (lists, cover, playlist, update, processing polls)
MIN_LEAD_HOURS = 2
BACKOFF_S = (15, 60, 180)
RETRY_REASONS = {"quotaExceeded", "dailyLimitExceeded", "rateLimitExceeded", "userRateLimitExceeded"}
EXIT_DEFERRED = 75  # EX_TEMPFAIL: nothing is wrong with the episodes, the next run carries on
EXIT_NOT_CONFIGURED = 78  # EX_CONFIG: a sign-in file is missing; the owner has to add it
PAUSE_FILES = ("PAUSE_ALL", "PAUSE_UPLOAD")
UNSCHEDULED_FILE = "REHEARSAL"  # control/REHEARSAL: uploads stay private with no publish time (the rehearsal)


class Deferred(RuntimeError):
    """Quota or server trouble that outlasted the retries: left to the next run."""


def utc_now():
    return datetime.datetime.now(UTC)


def wait(seconds):
    time.sleep(seconds)


def stamp(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def youtube_time(text):
    """A time as YouTube returns it (it may carry milliseconds or an offset) in the form the records keep."""
    if not text:
        return None
    return stamp(datetime.datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone(UTC))


def too_soon(publish_at, now):
    """True when there is no publish time or it is less than MIN_LEAD_HOURS ahead (a past time would publish at once)."""
    if not publish_at:
        return True
    t = datetime.datetime.strptime(publish_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return t < now + datetime.timedelta(hours=MIN_LEAD_HOURS)


def secrets_dir():
    return Path(os.environ.get("AIDIZI_SECRETS") or ROOT / "secrets" / "youtube")


def token_path(channel):
    return secrets_dir() / ("token_%s.json" % channel)


def pacific_day(now=None):
    """The quota day: YouTube resets quotas at midnight Pacific Time (UTC-8, UTC-7 in summer)."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    year = now.year
    march = datetime.datetime(year, 3, 8, 10, tzinfo=datetime.timezone.utc)
    start = march + datetime.timedelta(days=(6 - march.weekday()) % 7)
    nov = datetime.datetime(year, 11, 1, 9, tzinfo=datetime.timezone.utc)
    end = nov + datetime.timedelta(days=(6 - nov.weekday()) % 7)
    offset = -7 if start <= now < end else -8
    return (now + datetime.timedelta(hours=offset)).strftime("%Y-%m-%d")


def quota_path(day=None):
    folder = runs_root() / "_youtube" / "quota"
    folder.mkdir(parents=True, exist_ok=True)
    return folder / ("%s.jsonl" % (day or pacific_day()))


def quota_used(day=None):
    """(units, uploads) spent today by real calls; dry runs are logged but not counted."""
    path = quota_path(day)
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()] if path.exists() else []
    real = [r for r in rows if not r.get("dry_run")]
    return (sum(r["units"] for r in real if r["method"] not in UPLOAD_BUCKET),
            sum(1 for r in real if r["method"] in UPLOAD_BUCKET))


def log_quota(method, episode, dry_run, detail=""):
    row = dict(time=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), method=method,
               units=COST[method], episode=episode, dry_run=dry_run, detail=detail)
    with open(quota_path(), "a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def clean(text):
    return text.replace("<", "").replace(">", "")


def watch_url(video_id):
    return "https://www.youtube.com/shorts/%s" % video_id


def channel_conf(ep, lang):
    """The channel a language goes to (series file youtube.channels[lang]), with its publish times filled in; None if
    the language has no channel. A placeholder id ("YOUR_CHANNEL_ID", "YOUR_PLAYLIST_ID") counts as not set."""
    yt = ep.get("youtube") or {}
    ch = yt.get("channels", {}).get(lang)
    if not ch:
        return None
    ids = {k: "" for k in ("channel_id", "playlist_id") if str(ch.get(k) or "").startswith("YOUR_")}
    return dict(ch, times_utc=ch.get("times_utc") or yt.get("publish_times_utc", ["15:00"]), **ids)


def channel_key(ep, lang):
    return channel_conf(ep, lang)["key"]


def title_hook(ep, lang):
    """The phrase a title starts with (ruling 65): the episode's youtube title in that language (a curiosity phrase of
    at most 40 characters, the part the Shorts feed shows), else its cover hook, else the episode title."""
    phrase = ep.get("youtube_i18n", {}).get(lang, {}).get("title")
    if not phrase and ep.get("cover"):
        cover = ep["cover"]
        phrase = cover.get("hook") if lang == ep["languages"][0] else cover.get("hook_i18n", {}).get(lang)
    return phrase or field_for(ep, "title", lang)


def video_title(ep, lang):
    """A new upload's title: hook first, then series and episode number (ruling 65). A video already on YouTube keeps
    the title it was uploaded with (recorded_title)."""
    title = clean(profile(lang)["title"].format(hook=title_hook(ep, lang), prefix=ep["title_prefix"],
                                                series=field_for(ep, "series", lang), number=ep["number"],
                                                title=field_for(ep, "title", lang)))
    if len(title) > 100:
        raise ValueError("title longer than 100 characters: %r" % title)
    return title


def recorded_title(rec, ep, lang):
    """The title a video was uploaded with (its upload record), so a later update never renames it; a new title
    only for a video with no record of one."""
    return rec.get("title") or video_title(ep, lang)


def check_tags(tags):
    """Total length as YouTube counts it: separators count, a tag with a space counts 2 more."""
    total = sum(len(t) + (2 if " " in t else 0) for t in tags) + max(len(tags) - 1, 0)
    if total > 500:
        raise ValueError("tags are %d characters long, YouTube allows 500" % total)
    return tags


def neighbours(ep):
    eps = list_episodes(ep["slug"])
    i = eps.index(ep["id"])
    return (eps[i - 1] if i > 0 else None), (eps[i + 1] if i + 1 < len(eps) else None)


def upload_record(slug, ep_id, lang, channel):
    return read_json(run_path("%s/%s" % (slug, ep_id), lang, "upload_%s.json" % channel), {})


def hashtags(ep, lang):
    """The series' hashtags for a language (youtube.hashtags.<lang>), at most 3: YouTube shows 3 above the title."""
    tags = ep["youtube"].get("hashtags", {}).get(lang, [])
    if len(tags) > 3 or not all(re.fullmatch(r"#\w+", t) for t in tags):
        raise ValueError("youtube.hashtags.%s: at most 3, each # and letters or digits only: %s" % (lang, tags))
    return tags


def footer(ep, lang):
    """The series' description footer in a language: description_footer in the first language,
    description_footer_i18n[lang] in the others (none if missing: no English footer under a Turkish video)."""
    yt = ep["youtube"]
    if lang == ep["languages"][0]:
        return yt.get("description_footer")
    return yt.get("description_footer_i18n", {}).get(lang)


def description(ep, lang, prev_id=None, next_id=None):
    prof, ch = profile(lang), channel_conf(ep, lang)
    parts = [clean(field_for(ep, "title", lang)), ""]
    hook = ep.get("youtube_i18n", {}).get(lang, {}).get("line")
    if hook:
        parts += [clean(hook), ""]
    prev_ep, next_ep = neighbours(ep)
    prev_id = prev_id or (upload_record(ep["slug"], prev_ep, lang, ch["key"]).get("video_id") if prev_ep else None)
    if prev_id:
        parts.append("%s: %s" % (prof["previous"], watch_url(prev_id)))
    next_title = field_for(ep, "next_title", lang)
    if next_id:
        parts.append("%s: %s" % (prof["next"], watch_url(next_id)))
    elif next_title:
        parts.append("%s: %s, %s" % (prof["next"], clean(next_title), prof["soon"]))
    if ch.get("playlist_id"):
        parts.append("%s: https://www.youtube.com/playlist?list=%s" % (prof["playlist"], ch["playlist_id"]))
    week = public_week(ep["slug"], ep["id"], lang, ch["key"])
    if week:
        parts.append(week_line(lang, *week))
    foot = footer(ep, lang)
    if foot:
        parts += ["", clean(foot)]
    tags = hashtags(ep, lang)
    if tags:
        parts += ["", " ".join(tags)]
    text = "\n".join(parts)
    if len(text) > 5000:
        raise ValueError("description longer than 5000 characters")
    return text


def public_week(slug, ep_id, lang, channel):
    """(week, video id) of the weekly compilation holding this episode once a morning run has seen it public on
    YouTube (ruling 68: public_seen in its record), else None: a private or scheduled week is never linked."""
    for path in sorted((runs_root() / slug / "_weekly").glob("week-*/%s/compilation_%s.json" % (lang, channel))):
        rec = read_json(path, {})
        if rec.get("public_seen") and rec.get("video_id") and ep_id in (rec.get("episodes") or []):
            return int(path.parent.parent.name.split("-")[1]), rec["video_id"]
    return None


def week_line(lang, week, video_id):
    """The description line linking an episode to its week's compilation (ruling 68)."""
    return "%s: https://youtu.be/%s" % (profile(lang)["week_link"].format(week=week), video_id)


def used_slots(channel):
    """Publish times held by upload records of a channel, in every series (several series share one channel)."""
    return {read_json(p, {}).get("publish_at") for p in runs_root().glob("*/*/*/upload_%s.json" % channel)} - {None}


def next_slot(channel, times_utc, now=None, also_taken=(), delay_days=0):
    """The first daily slot (HH:MM UTC) on or after the UTC day delay_days ahead, at least MIN_LEAD_HOURS ahead and
    after every future slot an upload record of this channel holds (nor any in also_taken: the slots a dry run has
    handed out so far). Episodes go up in order, so a slot is never handed out before one an earlier episode holds:
    a free slot left between two held ones (a slot recomputed after a long stop) stays empty rather than letting a
    later episode publish first."""
    now = now or utc_now()
    taken = (used_slots(channel) | set(also_taken)) - {None}
    held = [t for t in taken if t > stamp(now)]
    after = max(held) if held else ""
    day = now.date() + datetime.timedelta(days=delay_days)
    for _ in range(60):
        for hhmm in sorted(times_utc):
            h, m = (int(x) for x in hhmm.split(":"))
            t = datetime.datetime(day.year, day.month, day.day, h, m, tzinfo=UTC)
            if t >= now + datetime.timedelta(hours=MIN_LEAD_HOURS) and stamp(t) > after:
                return stamp(t)
        day += datetime.timedelta(days=1)
    raise RuntimeError("no free publish slot in the next 60 days")


def choose_slot(client, ep, lang, ch, recorded, override):
    """The recorded publish time while it is still far enough ahead, else --publish-at, else the next free slot.
    None in a run with control/REHEARSAL: the video stays private with no publish time."""
    if client.unscheduled:
        return None
    now = utc_now()
    if not too_soon(recorded, now):
        return recorded
    slot = override or next_slot(ch["key"], ch["times_utc"], now, {p["publish_at"] for p in client.planned.values()},
                                 int(ep["youtube"].get("publish_delay_days", 1)))
    if recorded:
        log("%s %s: the recorded publish time %s is less than %d hours ahead; new time %s"
            % (ep["key"], lang, recorded, MIN_LEAD_HOURS, slot))
    return slot


def status_body(publish_at):
    body = dict(privacyStatus="private", publishAt=publish_at, containsSyntheticMedia=True,
                selfDeclaredMadeForKids=False, embeddable=True, license="youtube")
    if publish_at is None:  # private with no publish time (control/REHEARSAL)
        del body["publishAt"]
    return body


def insert_body(ep, lang, publish_at, prev_id=None):
    yt = ep["youtube"]
    snippet = dict(title=video_title(ep, lang), description=description(ep, lang, prev_id=prev_id),
                   tags=check_tags(list(yt.get("tags", []))), categoryId=str(yt.get("category_id", "24")),
                   defaultLanguage=lang, defaultAudioLanguage=lang)
    return dict(snippet=snippet, status=status_body(publish_at))


COVER_SIZE, COVER_MAX_BYTES = (1080, 1920), 2 * 1024 * 1024
HOOK_BOX = (60, 250, 940, 820)  # x0, y0, x1, y1: clear of the right-hand buttons and the bottom quarter


def fit_picture(path):
    from PIL import Image
    img = Image.open(path).convert("RGB")
    scale = max(COVER_SIZE[0] / img.width, COVER_SIZE[1] / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - COVER_SIZE[0]) // 2, (img.height - COVER_SIZE[1]) // 2
    return img.crop((left, top, left + COVER_SIZE[0], top + COVER_SIZE[1]))


def hook_for(ep, lang):
    cover = ep["cover"]
    return cover["hook"] if lang == ep["languages"][0] else cover["hook_i18n"][lang]


def wrap(draw, text, font, width):
    lines = [""]
    for word in text.split():
        trial = (lines[-1] + " " + word).strip()
        if lines[-1] and draw.textlength(trial, font=font) > width:
            lines.append(word)
        else:
            lines[-1] = trial
    return lines


def save_cover(img, out):
    for quality in (92, 85, 78, 70):
        img.save(out, quality=quality)
        if Path(out).stat().st_size <= COVER_MAX_BYTES:
            return out
    raise RuntimeError("%s: cover over 2 MB even at quality 70" % out)


def episode_cover(ep, lang, out):
    """The episode's cover still, darkened towards the top, the hook in big letters in the upper middle and the series
    and episode number above it; nothing in the bottom quarter or by the right edge, where Shorts draws its buttons."""
    from PIL import Image, ImageDraw, ImageFont
    style, prof, font_file = ep.get("cover_style", {}), profile(lang), str(font_path(lang))
    img = fit_picture(run_dir(ep["key"]) / "stills" / "cover.png")
    shade = Image.new("L", (1, COVER_SIZE[1]))
    shade.putdata([max(0, int(190 * (1 - y / 1000))) for y in range(COVER_SIZE[1])])
    img = Image.composite(Image.new("RGB", COVER_SIZE, (0, 0, 0)), img, shade.resize(COVER_SIZE))
    draw = ImageDraw.Draw(img)
    x0, y0, x1, y1 = HOOK_BOX
    centre = (x0 + x1) // 2
    small = ImageFont.truetype(font_file, 46)
    line = "%s  ·  %s %d" % (upper(field_for(ep, "series", lang), lang), prof["episode"], ep["number"])
    draw.text((centre, y0), line, font=small, fill=(255, 255, 255), anchor="mt", stroke_width=3, stroke_fill=(0, 0, 0))
    hook = upper(hook_for(ep, lang), lang)
    size = 170
    while True:
        font = ImageFont.truetype(font_file, size)
        lines = wrap(draw, hook, font, x1 - x0)
        height = len(lines) * size * 1.08
        if (len(lines) <= 2 and all(draw.textlength(l, font=font) <= x1 - x0 for l in lines)
                and y0 + 90 + height <= y1) or size <= 70:
            break
        size -= 8
    colour = tuple(int(style.get("title_color", "FFFFFF")[i:i + 2], 16) for i in (0, 2, 4))
    y = y0 + 90
    for l in lines:
        draw.text((centre, y), l, font=font, fill=colour, anchor="mt", stroke_width=max(6, size // 18), stroke_fill=(0, 0, 0))
        y += size * 1.08
    return save_cover(img, out)


def cover_digest(path):
    return hashlib.sha1(Path(path).read_bytes()).hexdigest()[:16]


def make_cover(ep, lang, out):
    """The Shorts cover: the episode's own (episode_cover) when the episode file has a `cover`, else the series'
    cover_style: one still of the episode, a dark band, the series and episode title in the language. cover_style
    keys: shot ("first" or a shot id), title_color, band_color (RRGGBB)."""
    if ep.get("cover"):
        return episode_cover(ep, lang, out)
    from PIL import Image, ImageDraw, ImageFont
    tpl, prof, font_file = ep.get("cover_style", {}), profile(lang), str(font_path(lang))
    rd = run_dir(ep["key"])
    timeline = read_json(run_path(ep["key"], lang, "timeline.json"))
    shot = ep.get("cover_shot") or tpl.get("shot", "first")
    if shot == "first":
        shot = timeline["shots"][0]["id"]
    img = Image.open(rd / "stills" / (shot + ".png")).convert("RGB")
    scale = max(1080 / img.width, 1920 / img.height)
    img = img.resize((round(img.width * scale), round(img.height * scale)), Image.LANCZOS)
    left, top = (img.width - 1080) // 2, (img.height - 1920) // 2
    img = img.crop((left, top, left + 1080, top + 1920))
    band = Image.new("RGB", (1080, 520), tuple(int(tpl.get("band_color", "000000")[i:i + 2], 16) for i in (0, 2, 4)))
    img.paste(Image.blend(img.crop((0, 1300, 1080, 1820)), band, 0.72), (0, 1300))
    draw = ImageDraw.Draw(img)
    colour = tuple(int(tpl.get("title_color", "FFFFFF")[i:i + 2], 16) for i in (0, 2, 4))
    small = ImageFont.truetype(font_file, 54)
    band_text = "%s  ·  %s %d" % (upper(field_for(ep, "series", lang), lang), prof["episode"], ep["number"])
    draw.text((540, 1390), band_text, font=small, fill=(255, 255, 255), anchor="mm", stroke_width=3, stroke_fill=(0, 0, 0))
    title = upper(field_for(ep, "title", lang), lang)
    size = 110
    font = ImageFont.truetype(font_file, size)
    while draw.textlength(title, font=font) > 1000 and size > 50:
        size -= 6
        font = ImageFont.truetype(font_file, size)
    draw.text((540, 1560), title, font=font, fill=colour, anchor="mm", stroke_width=5, stroke_fill=(0, 0, 0))
    img.save(out, quality=90)
    return out


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A resumable upload answers 308 for "send the rest"; that is an answer, not a redirect."""

    def redirect_request(self, *args, **kwargs):
        return None


_OPENER = urllib.request.build_opener(_NoRedirect)


def http_send(method, url, headers, data=None, timeout=600):
    """One HTTP request: (status, headers, body bytes) for any status. A broken connection raises OSError."""
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with _OPENER.open(req, timeout=timeout) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers or {}), e.read()


def header(headers, name):
    return next((v for k, v in headers.items() if k.lower() == name.lower()), None)


def retry_reason(status, raw):
    """Why a failed call is worth trying again later (server error, rate or quota limit), or None."""
    if status == 429 or status >= 500:
        return "HTTP %d" % status
    if status == 403:
        try:
            reasons = {e.get("reason") for e in json.loads(raw)["error"]["errors"]}
        except (ValueError, KeyError, TypeError):
            return None
        hit = reasons & RETRY_REASONS
        return "HTTP 403 %s" % "/".join(sorted(hit)) if hit else None
    return None


def parse_answer(raw):
    try:
        return json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        return {}


class Client:
    """One channel's connection with its stored OAuth token, or, in a dry run, printing what would be sent."""

    def __init__(self, dry_run, channel, token_file=None):
        self.dry_run, self.channel = dry_run, channel
        self.planned = {}  # dry run only: {(episode id, language): {publish_at, video_id}} "uploaded" so far
        self.uploads = None  # the channel's uploads playlist id, once asked
        self.unscheduled = (control_dir() / UNSCHEDULED_FILE).exists()
        if not dry_run:
            self.client = json.loads((secrets_dir() / "client_secret.json").read_text(encoding="utf-8"))["installed"]
            self.token_file = token_file or token_path(channel)

    def access_token(self):
        """The stored access token, refreshed when it is about to expire. Network and server trouble on the token
        endpoint is Deferred; a refused refresh token (invalid_grant: revoked or expired) fails and names the fix."""
        tok = json.loads(self.token_file.read_text(encoding="utf-8"))
        if tok.get("access_token") and tok.get("expires_at", 0) > time.time() + 120:
            return tok["access_token"]
        body = urllib.parse.urlencode(dict(client_id=self.client["client_id"], client_secret=self.client["client_secret"],
                                           refresh_token=tok["refresh_token"], grant_type="refresh_token")).encode()
        try:
            status, _, raw = http_send("POST", TOKEN_URI, {"Content-Type": "application/x-www-form-urlencoded"}, body, timeout=60)
        except OSError as e:
            raise Deferred("token refresh for channel %s: network error %s" % (self.channel, e))
        if status == 429 or status >= 500:
            raise Deferred("token refresh for channel %s: HTTP %d" % (self.channel, status))
        if status != 200:
            error = parse_answer(raw).get("error", "")
            if error == "invalid_grant":
                raise RuntimeError("channel %s: the sign-in was revoked or has expired (invalid_grant): run "
                                   "scripts/youtube_auth.py %s" % (self.channel, self.channel))
            raise RuntimeError("token refresh for channel %s: HTTP %d %s (run scripts/youtube_auth.py %s again?)"
                               % (self.channel, status, error, self.channel))
        fresh = json.loads(raw)
        tok.update(access_token=fresh["access_token"], expires_at=time.time() + fresh["expires_in"])
        write_json(self.token_file, tok)
        return tok["access_token"]

    def send(self, method, url, headers, data=None):
        """One authorised request: (status, headers, body bytes); status 0 for a broken connection."""
        hdrs = dict(headers, Authorization="Bearer " + self.access_token())
        try:
            return http_send(method, url, hdrs, data)
        except OSError as e:
            return 0, {}, str(e).encode()

    def call(self, method, url, params=None, body=None, headers=None, data=None, api=None, episode=None, accept=(200, 201)):
        """(status, headers, answer). Errors worth retrying are retried after BACKOFF_S, then raise Deferred; any other
        status outside `accept` raises RuntimeError."""
        full = url + ("?" + urllib.parse.urlencode(params) if params else "")
        hdrs = dict(headers or {})
        if body is not None:
            hdrs["Content-Type"] = "application/json; charset=UTF-8"
        if self.dry_run:
            shown = dict(hdrs, Authorization="Bearer <access token>")
            print("\n%s %s\n%s" % (method, full, "\n".join("%s: %s" % kv for kv in shown.items())))
            if body is not None:
                print(json.dumps(body, indent=2, ensure_ascii=False))
            if data is not None:
                print("<%d bytes of %s>" % (data.stat().st_size if isinstance(data, Path) else len(data), data))
            if api:
                log_quota(api, episode, True)
            return None, {}, {}
        payload = json.dumps(body).encode() if body is not None else (data.read_bytes() if isinstance(data, Path) else data)
        where = "%s %s" % (method, url.split("?")[0])
        for attempt in range(len(BACKOFF_S) + 1):
            status, rh, raw = self.send(method, full, hdrs, payload)
            if status in accept:
                if api:
                    log_quota(api, episode, False)
                return status, rh, parse_answer(raw)
            if status == 400 and b"uploadLimitExceeded" in raw:  # the channel's own cap on uploads in about a day
                raise Deferred("%s: HTTP 400 uploadLimitExceeded (the channel's upload limit for about a day is used "
                               "up); the next run uploads it" % where)
            why = "network error %s" % raw.decode("utf-8", "replace") if status == 0 else retry_reason(status, raw)
            if not why:
                raise RuntimeError("%s: HTTP %d %s" % (where, status, raw.decode("utf-8", "replace")[:800]))
            if attempt < len(BACKOFF_S):
                log("%s: %s; trying again in %d s" % (where, why, BACKOFF_S[attempt]))
                wait(BACKOFF_S[attempt])
        raise Deferred("%s: %s after %d tries" % (where, why, len(BACKOFF_S) + 1))


def session_state(client, session, size):
    """How far an upload session got: ("done", video resource), ("partial", next byte to send) or ("gone", None)."""
    status, headers, answer = client.call("PUT", session, data=b"", headers={"Content-Range": "bytes */%d" % size},
                                          accept=(200, 201, 308, 404, 410))
    if status in (200, 201):
        return "done", answer
    if status == 308:
        m = re.match(r"bytes=0-(\d+)", header(headers, "Range") or "")
        return "partial", (int(m.group(1)) + 1 if m else 0)
    return "gone", None


def send_video(client, session, video):
    """Send what the session still lacks, asking it where to go on after every break; the video resource, or None if
    the session has expired."""
    size = video.stat().st_size
    why = None
    for attempt in range(len(BACKOFF_S) + 1):
        state, value = session_state(client, session, size)
        if state != "partial":
            return value
        with open(video, "rb") as fh:
            fh.seek(value)
            chunk = fh.read()
        status, _, raw = client.send("PUT", session, {"Content-Type": "video/mp4",
                                                      "Content-Range": "bytes %d-%d/%d" % (value, size - 1, size)}, chunk)
        if status in (200, 201):
            return parse_answer(raw)
        if status == 308:
            continue
        why = "network error" if status == 0 else retry_reason(status, raw)
        if not why:
            raise RuntimeError("video upload: HTTP %d %s" % (status, raw.decode("utf-8", "replace")[:800]))
        if attempt < len(BACKOFF_S):
            log("video upload: %s; trying again in %d s" % (why, BACKOFF_S[attempt]))
            wait(BACKOFF_S[attempt])
    raise Deferred("video upload: %s after %d tries; the next run resumes the same upload" % (why, len(BACKOFF_S) + 1))


def youtube_status(client, video_id, key):
    """The video's status as YouTube has it (videos.list part=status: 1 unit): privacyStatus, publishAt if set."""
    _, _, answer = client.call("GET", API + "/videos", params=dict(part="status", id=video_id), api="videos.list",
                               episode=key)
    return (answer.get("items") or [{}])[0].get("status", {})


def find_uploaded(client, ch, title, key, skip=()):
    """The id of a video with this title among the channel's 50 most recent uploads, or None. Asked before a new
    upload, so a lost record does not lead to a second copy (channels.list + playlistItems.list: 2 units). Ids in
    `skip` (videos this one replaces) are not taken."""
    if client.uploads is None:
        _, _, answer = client.call("GET", API + "/channels", params=dict(part="contentDetails", id=ch["channel_id"]),
                                   api="channels.list", episode=key)
        items = answer.get("items") or [{}]
        client.uploads = (items[0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads")
                          or ("<uploads playlist id>" if client.dry_run else ""))
    if not client.uploads:
        return None
    _, _, answer = client.call("GET", API + "/playlistItems", params=dict(part="snippet", playlistId=client.uploads, maxResults=50),
                               api="playlistItems.list", episode=key)
    for item in answer.get("items", []):
        found = item.get("snippet", {}).get("resourceId", {}).get("videoId")
        if item.get("snippet", {}).get("title") == title and found not in skip:
            return found
    return None


def insert_video(client, ep, lang, ch, rec, rec_path, video, prev_id, override):
    """videos.insert, resumable and at most once: returns the video id and records it."""
    key = ep["key"]
    resource = None
    if rec.get("upload_session"):
        state, value = session_state(client, rec["upload_session"], video.stat().st_size)
        if state == "done":
            resource = value
            if rec.get("publish_at") and too_soon(rec.get("publish_at"), utc_now()):
                log("%s %s NEEDS ATTENTION: uploaded by an earlier run for %s, which has passed or is close: check it "
                    "in Studio" % (key, lang, rec.get("publish_at")))
        elif state == "gone" or (rec.get("publish_at") and too_soon(rec.get("publish_at"), utc_now())):
            log("%s %s: starting the upload again (%s)" % (key, lang, "the session has expired" if state == "gone" else
                                                            "its publish time %s is no longer far enough ahead" % rec.get("publish_at")))
            rec.pop("upload_session")
            write_json(rec_path, rec)
    if resource is None:
        if not rec.get("upload_session"):
            title = recorded_title(rec, ep, lang)
            found = find_uploaded(client, ch, title, key, skip=rec.get("superseded", ()))
            if found:
                status = youtube_status(client, found, key)
                rec.update(video_id=found, title=title, uploaded=time.strftime("%Y-%m-%d %H:%M:%S"), found_on_channel=True,
                           publish_at=youtube_time(status.get("publishAt")))
                if status.get("privacyStatus") == "public":
                    rec["published"] = True
                write_json(rec_path, rec)
                log("%s %s: no upload record, but channel %s already has a video titled %r (%s, %s): recorded it, not "
                    "uploaded again" % (key, lang, ch["key"], title, found, "public" if rec.get("published") else
                                        "publishes %s" % rec["publish_at"] if rec["publish_at"] else "no publish time"))
                return found
            publish_at = choose_slot(client, ep, lang, ch, rec.get("publish_at"), override)
            body = insert_body(ep, lang, publish_at, prev_id)
            _, headers, _ = client.call("POST", UPLOAD, params=dict(uploadType="resumable", part="snippet,status"), body=body,
                                        headers={"X-Upload-Content-Length": str(video.stat().st_size), "X-Upload-Content-Type": "video/mp4"})
            session = header(headers, "Location")
            if not session:
                raise RuntimeError("%s: the upload request returned no session" % key)
            rec.update(publish_at=publish_at, upload_session=session, title=body["snippet"]["title"])
            write_json(rec_path, rec)
        resource = send_video(client, rec["upload_session"], video)
        if resource is None:
            rec.pop("upload_session")
            write_json(rec_path, rec)
            raise RuntimeError("%s: the upload session expired while sending; the next run starts a new one" % key)
    log_quota("videos.insert", key, False)
    rec.pop("upload_session", None)
    rec.update(video_id=resource["id"], uploaded=time.strftime("%Y-%m-%d %H:%M:%S"))
    write_json(rec_path, rec)
    log("%s %s uploaded as %s, private %s" % (key, lang, rec["video_id"], "until %s" % rec["publish_at"]
                                               if rec.get("publish_at") else "with no publish time"))
    return rec["video_id"]


def upload_episode(client, ep, lang, publish_at=None):
    slug, key = ep["slug"], ep["key"]
    yt, ch = ep.get("youtube") or {}, channel_conf(ep, lang)
    channel = ch["key"]
    ld = run_dir(key, lang)
    rec_path = ld / ("upload_%s.json" % channel)
    rec = read_json(rec_path, {})
    video = ld / "render" / ("%s_%s.mp4" % (ep["id"], lang))
    report = read_json(ld / "check" / "report.json")
    if not video.exists():
        raise RuntimeError("%s: no final file %s" % (key, video))
    if report is None or report.get("failed"):
        raise RuntimeError("%s: the check has not passed; not uploading" % key)
    if not ch.get("channel_id"):
        if not client.dry_run:
            raise RuntimeError("%s: the series file has no channel_id for %s (youtube.channels.%s)" % (slug, lang, lang))
        log("dry run: the series file has no %s channel id yet; showing a placeholder" % lang)
        ch = dict(ch, channel_id="<channel id>")
        yt = dict(yt, channels=dict(yt.get("channels", {}), **{lang: ch}))
        ep = dict(ep, youtube=yt)
    units, uploads = quota_used()
    if not client.dry_run and (uploads + 1 > DAILY_UPLOADS or units + EPISODE_UNITS > DAILY_UNITS):
        raise Deferred("quota for today would run out: %d units and %d uploads used" % (units, uploads))
    cover = make_cover(ep, lang, ld / "render" / "cover.jpg")
    prev_ep, _ = neighbours(ep)
    prev = (upload_record(slug, prev_ep, lang, channel) or client.planned.get((prev_ep, lang), {})) if prev_ep else {}

    if rec.get("replace") and rec.get("video_id"):
        old = rec["video_id"]
        log("%s %s NEEDS ATTENTION: %s is replaced by a new upload of the present render (%s); delete %s in Studio "
            "once the new one is up (code never deletes a video; until deleted it still publishes at its own time%s)"
            % (key, lang, old, rec["replace"], old, ", %s" % rec["publish_at"] if rec.get("publish_at") else ": none set"))
        if not client.dry_run:
            write_json(rec_path.with_name("upload_%s.replaced-%s.json" % (channel, old)), rec)
        if rec.get("publish_at") and rec["publish_at"] > stamp(utc_now()):
            client.call("PUT", API + "/videos", params=dict(part="status"), api="videos.update", episode=key,
                        body=dict(id=old, status=status_body(None)))
            log("%s %s: %s no longer publishes at %s (private with no publish time; not deleted)"
                % (key, lang, old, rec["publish_at"]))
        keep = rec.get("publish_at") if not too_soon(rec.get("publish_at"), utc_now()) else None
        rec = dict(superseded=rec.get("superseded", []) + [old], publish_at=keep)
        if not client.dry_run:
            write_json(rec_path, rec)

    if rec.get("video_id"):
        rec_video = rec["video_id"]
    elif client.dry_run:
        find_uploaded(client, ch, recorded_title(rec, ep, lang), key, skip=rec.get("superseded", ()))
        publish_at = choose_slot(client, ep, lang, ch, rec.get("publish_at"), publish_at)
        body = insert_body(ep, lang, publish_at, prev.get("video_id"))
        client.call("POST", UPLOAD, params=dict(uploadType="resumable", part="snippet,status"), body=body,
                    headers={"X-Upload-Content-Length": str(video.stat().st_size), "X-Upload-Content-Type": "video/mp4"})
        client.call("PUT", "<session URI from the Location header>", data=video, headers={"Content-Type": "video/mp4"},
                    api="videos.insert", episode=key)
        rec_video = "<video id of %s>" % ep["id"]
        client.planned[(ep["id"], lang)] = dict(publish_at=publish_at, video_id=rec_video)
    else:
        rec_video = insert_video(client, ep, lang, ch, rec, rec_path, video, prev.get("video_id"), publish_at)

    if rec.get("video_id") and not rec.get("publish_at") and client.unscheduled:
        log("%s %s: %s has no publish time and keeps none (control/%s)" % (key, lang, rec_video, UNSCHEDULED_FILE))
    elif rec.get("video_id") and not rec.get("publish_at") and not rec.get("published"):
        status = {} if client.dry_run else youtube_status(client, rec_video, key)
        if status.get("publishAt") or status.get("privacyStatus") == "public":  # a slot written but not recorded
            rec["publish_at"] = youtube_time(status.get("publishAt"))
            if status.get("privacyStatus") == "public":
                rec["published"] = True
            write_json(rec_path, rec)
            log("%s %s: %s already %s on YouTube; recorded, not scheduled again" % (
                key, lang, rec_video, "is public" if rec.get("published") else "publishes at %s" % rec["publish_at"]))
        else:
            slot = choose_slot(client, ep, lang, ch, None, publish_at)
            client.call("PUT", API + "/videos", params=dict(part="status"), api="videos.update", episode=key,
                        body=dict(id=rec_video, status=status_body(slot)))
            log("%s %s: %s had no publish time (a test upload); scheduled for %s" % (key, lang, rec_video, slot))
            client.planned[(ep["id"], lang)] = dict(publish_at=slot, video_id=rec_video)
            if not client.dry_run:
                rec["publish_at"] = slot
                write_json(rec_path, rec)

    digest = cover_digest(cover)
    if rec.get("thumbnail") != digest:
        if not client.dry_run:
            wait_processed(client, rec_video, key)
        client.call("POST", THUMB, params=dict(videoId=rec_video), data=cover, headers={"Content-Type": "image/jpeg"},
                    api="thumbnails.set", episode=key)
        if not client.dry_run:
            rec["thumbnail"] = digest
            write_json(rec_path, rec)

    if not rec.get("playlist_item") and ch.get("playlist_id"):
        _, _, answer = client.call("GET", API + "/playlistItems", params=dict(part="id", playlistId=ch["playlist_id"], videoId=rec_video),
                                   api="playlistItems.list", episode=key)
        items = answer.get("items", [])
        if items:
            log("%s %s: %s is already in the playlist (item %s)" % (key, lang, rec_video, items[0]["id"]))
        else:
            _, _, answer = client.call("POST", API + "/playlistItems", params=dict(part="snippet"), api="playlistItems.insert", episode=key,
                                       body=dict(snippet=dict(playlistId=ch["playlist_id"], resourceId=dict(kind="youtube#video", videoId=rec_video))))
            items = [answer]
        if not client.dry_run:
            rec["playlist_item"] = items[0]["id"]
            write_json(rec_path, rec)

    if prev_ep and (prev.get("video_id") or client.dry_run) and not rec.get("previous_linked"):
        prev_full = load_episode(slug, prev_ep)
        prev_full["youtube"] = yt
        snippet = dict(title=recorded_title(prev, prev_full, lang),
                       description=description(prev_full, lang, next_id=rec_video),
                       tags=check_tags(list(yt.get("tags", []))), categoryId=str(yt.get("category_id", "24")),
                       defaultLanguage=lang, defaultAudioLanguage=lang)
        client.call("PUT", API + "/videos", params=dict(part="snippet"), api="videos.update", episode=key,
                    body=dict(id=prev.get("video_id", "<previous video id>"), snippet=snippet))
        if not client.dry_run:
            rec["previous_linked"] = prev["video_id"]
            write_json(rec_path, rec)
    return rec_video


def wait_processed(client, video_id, key, limit_s=1800):
    """thumbnails.set only sticks on a Short once processing has succeeded (docs/thumbnails/set)."""
    deadline = time.time() + limit_s
    while time.time() < deadline:
        _, _, answer = client.call("GET", API + "/videos", params=dict(part="processingDetails", id=video_id),
                                   api="videos.list", episode=key)
        items = answer.get("items", [])
        status = items[0]["processingDetails"]["processingStatus"] if items else "unknown"
        if status == "succeeded":
            return
        if status in ("failed", "terminated"):
            raise RuntimeError("%s: YouTube processing %s" % (key, status))
        wait(60)
    raise Deferred("%s: still processing after %d s; the cover is set on the next run" % (key, limit_s))


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("series")
    ap.add_argument("episodes", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--publish-at", default=None, help="ISO 8601 UTC time, e.g. 2026-12-08T15:00:00Z")
    args = ap.parse_args(argv)
    for name in PAUSE_FILES:
        if (control_dir() / name).exists():
            log("%s is present: no upload this run" % (control_dir() / name))
            return 0
    if args.publish_at and too_soon(args.publish_at, utc_now()):
        raise SystemExit("--publish-at %s is less than %d hours ahead" % (args.publish_at, MIN_LEAD_HOURS))
    no_client = not args.dry_run and not (secrets_dir() / "client_secret.json").exists()
    dry = args.dry_run or no_client
    if no_client:
        log("upload NOT CONFIGURED: no OAuth client file client_secret.json in %s: dry run, nothing is sent" % secrets_dir())
    held = False if dry else morning_run.hold_lock("upload")
    if held is None:
        log("upload DEFERRED to the next run: another run holds the lock")
        return EXIT_DEFERRED
    try:
        code = upload_all(args, dry)
        return EXIT_NOT_CONFIGURED if no_client and code == 0 else code
    finally:
        if held:
            morning_run.release_lock(morning_run.lock_path())


def upload_all(args, dry):
    clients, stopped, failed, deferred, unconfigured = {}, {}, 0, 0, set()
    for ep_id in args.episodes:
        ep = load_episode(args.series, ep_id)
        for lang in ep["languages"]:
            ch = channel_conf(ep, lang)
            if not ch:
                log("%s %s: the series file names no channel for this language (youtube.channels); skipped" % (ep["key"], lang))
                continue
            channel = ch["key"]
            if channel in unconfigured:
                continue
            if channel in stopped:
                log("%s %s: not uploaded, an earlier episode of channel %s did not upload (%s)" % (ep["key"], lang, channel, stopped[channel]))
                continue
            if channel not in clients:
                if not token_path(channel).exists():
                    if not dry:
                        log("upload NOT CONFIGURED: channel %s has no token file: run scripts/youtube_auth.py %s" % (channel, channel))
                        unconfigured.add(channel)
                        continue
                    log("dry run: channel %s has no token yet; a real run skips it" % channel)
                clients[channel] = Client(dry, channel)
            try:
                upload_episode(clients[channel], ep, lang, args.publish_at)
            except Exception as e:  # stops this channel's later episodes; the other channels go on
                late = isinstance(e, Deferred)
                deferred, failed = deferred + late, failed + (not late)
                log("upload %s %s %s: %s" % (ep["key"], lang, "DEFERRED to the next run" if late else "FAILED", e))
                done = upload_record(ep["slug"], ep["id"], lang, channel)
                unslotted = not done.get("publish_at") and not done.get("published") and not clients[channel].unscheduled
                if dry or not done.get("video_id") or unslotted:
                    stopped[channel] = "%s %s" % (ep["id"], "deferred" if late else "failed")
    units, uploads = quota_used()
    log("quota today (Pacific %s): %d of %d units, %d of %d uploads used by real calls" % (pacific_day(), units, DAILY_UNITS, uploads, DAILY_UPLOADS))
    return 1 if failed else EXIT_DEFERRED if deferred else EXIT_NOT_CONFIGURED if unconfigured else 0


if __name__ == "__main__":
    sys.exit(main())
