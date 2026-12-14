"""Weekly compilation (plan stage 9, ruling 61): the finished episodes of one publishing week joined into one long video
per channel and uploaded; no new production, no language model. Run with .venv-comfy (Pillow draws the cover).

Usage: python scripts/compilation.py <series> [--dry-run]

A week is a block of youtube.compilation.episodes episodes by number (default 21: three a day for seven days; week 1 is
episodes 1-21). The season's last block runs to its last episode, so no short block is left at the end. Per channel of
the series file (a parked language has none), in week order, at most one week per run:
  1. The week waits until each of its episodes is uploaded to that channel with a publish time (or public), its final
     file is there and its check passed. Every other week after it waits too.
  2. Build runs/<series>/_weekly/week-NN/<lang>/week-NN_<lang>.mp4: the episodes' final files one after another, still
     vertical 1080x1920; each episode but the week's last ends where its "next episode" card would start (never before
     its last line ends) with a 0.4 s fade, so the card is not shown 20 times; the week's last keeps its card. The
     episodes have no "previously" part to cut (they open cold); an episode's opening (ruling 64, the few seconds of
     its strongest moment before it starts) is left out too, like the card. compilation.json beside it keeps the cut points and the
     chapters; a build whose inputs are unchanged is not made again, and an uploaded week is never built again.
  3. Upload it like an episode (resumable, recorded in compilation_<channel>.json beside it, found by title instead of
     uploading twice): private; with youtube.compilation.schedule false (until the owner has looked at the first one in
     Studio and approved it) with no publish time, else publishAt = the first youtube.compilation.publish_time_utc
     (default 20:30) after the week's last episode publishes and at least 2 hours ahead. A recorded video with no
     publish time gets one once schedule is true. Title, description with chapters (one per episode), tags in the
     video's language; the series' hashtags without #shorts. 16:9 cover 1280x720 from three episodes' cover stills.
     Added to youtube.compilation.playlist_id if one is set (not to the Shorts playlist: it stays episode by episode).
  4. Once a week's video is public on YouTube (asked after its publish time; ruling 68), each of its episodes'
     descriptions gets one line after the season playlist line, "Watch all of week N in one video: <link>"; nothing
     else in the description or the video changes (50 units an episode). A Short's related video stays the next
     episode. Episodes uploaded later carry the line from the start (upload.description).
The morning run starts this after a clean Shorts upload only, so a compilation never takes a Short's place under the
channel's daily upload limit; that limit (uploadLimitExceeded) defers it to the next run.
Exit code: 0 done or nothing to do, 1 something failed, 75 deferred, 78 a channel has no token. control/PAUSE_ALL or
PAUSE_UPLOAD: nothing done, exit 0.
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import morning_run  # noqa: E402
import opening  # noqa: E402
import story  # noqa: E402
import upload  # noqa: E402
from common import field_for, list_episodes, load_episode, load_series, log, read_json, run_path, run_quiet, runs_root, write_json  # noqa: E402
from languages import font_path, profile, upper  # noqa: E402
from upload import API, THUMB, UPLOAD, Deferred, UTC, clean, stamp  # noqa: E402

BLOCK = 21
PUBLISH_TIME = "20:30"
AFTER_SPEECH_S = 0.4  # an episode is never cut sooner than this after its last line ends
FADE_S = 0.4
COVER_169 = (1280, 720)
WEEK_UNITS = 220  # insert, a thumbnail, a playlist item, a status update and processing polls
ENCODE = ["-c:v", "h264_nvenc", "-preset", "p5", "-tune", "hq", "-profile:v", "high", "-rc", "vbr", "-b:v", "8M",
          "-maxrate", "12M", "-bufsize", "16M", "-spatial-aq", "1", "-g", "48", "-bf", "2",
          "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709", "-color_range", "tv",
          "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2", "-movflags", "+faststart"]


def conf(series):
    return (series.get("youtube") or {}).get("compilation", {})


def season_end(slug):
    """The season's last episode number, or None with no season file."""
    season = story.load_season(slug)
    if not season:
        return None
    return story.day_numbers(season, story.season_days(season))[-1]


def block_numbers(slug, series, week):
    """Episode numbers of a week; the last block of the season runs to the season's last episode."""
    n = int(conf(series).get("episodes", BLOCK))
    first, last = n * (week - 1) + 1, n * week
    end = season_end(slug)
    if end is not None:
        weeks = max(1, end // n)  # the last block takes the season's remainder
        if week > weeks:
            return []
        if week == weeks:
            last = end
    return list(range(first, last + 1))


def episode_ids(slug):
    return {load_episode(slug, e)["number"]: e for e in list_episodes(slug)}


def channels(series):
    """[(language, channel)] of the series file's channels (a parked language has none)."""
    return [(lang, upload.channel_conf(series, lang)) for lang in series["languages"]
            if upload.channel_conf(series, lang)]


def week_dir(slug, week, lang):
    return runs_root() / slug / "_weekly" / ("week-%02d" % week) / lang


def record_path(slug, week, lang, channel):
    return week_dir(slug, week, lang) / ("compilation_%s.json" % channel)


def final_file(slug, ep_id, lang):
    return run_path("%s/%s" % (slug, ep_id), lang, "render", "%s_%s.mp4" % (ep_id, lang))


def readiness(slug, numbers, ids, lang, ch):
    """(None, episodes, last publish time) when every episode of the week is ready, else (why not, None, None)."""
    eps, last = [], ""
    for n in numbers:
        ep_id = ids.get(n)
        if not ep_id:
            return "episode %d is not written yet" % n, None, None
        rec = upload.upload_record(slug, ep_id, lang, ch["key"])
        if not rec.get("video_id") or not (rec.get("publish_at") or rec.get("published")):
            return "%s is not uploaded with a publish time yet" % ep_id, None, None
        report = read_json(run_path("%s/%s" % (slug, ep_id), lang, "check", "report.json"))
        if not final_file(slug, ep_id, lang).exists() or report is None or report.get("failed"):
            return "%s has no final file that passed its check" % ep_id, None, None
        eps.append(ep_id)
        last = max(last, rec.get("publish_at") or "")
    return None, eps, last


def probe_seconds(path):
    out = run_quiet(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", path]).stdout
    return float(out.strip())


def cut_point(timeline, seconds, last):
    """Where an episode ends in the compilation: the week's last episode whole, the others where the "next episode"
    card starts, but never sooner than AFTER_SPEECH_S after the last line ends."""
    if last:
        return seconds
    speech_end = max((b.get("speech_end", 0) for b in timeline["beats"]), default=0)
    return round(min(seconds, max(timeline["seconds"] - timeline["end_card_seconds"], speech_end + AFTER_SPEECH_S)), 3)


def build_command(inputs, out):
    """ffmpeg arguments joining [(file, seconds skipped at its head, seconds kept after that, keep the rest whole)]
    into `out`."""
    args, parts, joined = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"], [], ""
    for i, (path, skip, cut, whole) in enumerate(inputs):
        args += ["-i", str(path)]
        start = "start=%.3f" % skip if skip else ""
        if whole:
            parts.append("[%d:v]%ssetpts=PTS-STARTPTS[v%d];[%d:a]%sasetpts=PTS-STARTPTS[a%d]"
                         % (i, "trim=%s," % start if skip else "", i, i, "atrim=%s," % start if skip else "", i))
        else:
            fade = cut - FADE_S
            span = ":".join(x for x in (start, "end=%.3f" % (skip + cut)) if x)
            parts.append("[%d:v]trim=%s,setpts=PTS-STARTPTS,fade=t=out:st=%.3f:d=%.1f[v%d];"
                         "[%d:a]atrim=%s,asetpts=PTS-STARTPTS,afade=t=out:st=%.3f:d=%.1f[a%d]"
                         % (i, span, fade, FADE_S, i, i, span, fade, FADE_S, i))
        joined += "[v%d][a%d]" % (i, i)
    graph = ";".join(parts) + ";%sconcat=n=%d:v=1:a=1[v][a]" % (joined, len(inputs))
    return args + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]", *ENCODE, str(out)]


def timestamp(seconds):
    s = int(seconds)
    return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


def chapter_lines(slug, eps, starts, lang):
    prof = profile(lang)
    lines = []
    for ep_id, at in zip(eps, starts):
        ep = load_episode(slug, ep_id)
        name = prof["chapter"].format(number=ep["number"], title=field_for(ep, "title", lang))
        lines.append("%s %s" % (timestamp(at), clean(name)))
    return lines


def week_title(ep, lang, week, first, last):
    title = clean(profile(lang)["week_title"].format(prefix=ep["title_prefix"], series=field_for(ep, "series", lang),
                                                     week=week, first=first, last=last))
    if len(title) > 100:
        raise ValueError("title longer than 100 characters: %r" % title)
    return title


def week_description(ep, lang, ch, week, first, last, chapters):
    prof = profile(lang)
    parts = [clean(prof["week_blurb"].format(week=week, first=first, last=last)), ""] + chapters
    if ch.get("playlist_id"):
        parts += ["", "%s: https://www.youtube.com/playlist?list=%s" % (prof["week_playlist"], ch["playlist_id"])]
    foot = upload.footer(ep, lang)
    if foot:
        parts += ["", clean(foot)]
    tags = [t for t in upload.hashtags(ep, lang) if t.lower() != "#shorts"]
    if tags:
        parts += ["", " ".join(tags)]
    text = "\n".join(parts)
    if len(text) > 5000:
        raise ValueError("description longer than 5000 characters")
    return text


def make_cover(slug, eps, lang, week, first, last, out):
    """16:9 cover: the cover stills of the week's first, middle and last episode side by side, darkened below, the
    series, the week and the episode range written over them."""
    from PIL import Image, ImageDraw, ImageFont
    w, h = COVER_169
    img = Image.new("RGB", COVER_169, (0, 0, 0))
    picks = [eps[0], eps[len(eps) // 2], eps[-1]]
    panel = w // 3
    for k, ep_id in enumerate(picks):
        stills = run_path("%s/%s" % (slug, ep_id), "stills")
        path = stills / "cover.png"
        if not path.exists():
            path = sorted(p for p in stills.glob("*.png") if not p.name.startswith("_"))[0]
        pic = Image.open(path).convert("RGB")
        scale = max(panel / pic.width, h / pic.height)
        pic = pic.resize((round(pic.width * scale), round(pic.height * scale)), Image.LANCZOS)
        left, top = (pic.width - panel) // 2, (pic.height - h) // 2
        img.paste(pic.crop((left, top, left + panel, top + h)), (k * panel, 0))
    shade = Image.new("L", (1, h))
    shade.putdata([max(0, min(235, int(300 * (y / h - 0.4)))) for y in range(h)])
    img = Image.composite(Image.new("RGB", COVER_169, (0, 0, 0)), img, shade.resize(COVER_169))
    ep = load_episode(slug, eps[0])
    prof, font_file, draw = profile(lang), str(font_path(lang)), ImageDraw.Draw(img)
    for text, size, y in ((upper(field_for(ep, "series", lang), lang), 40, 470),
                          (prof["week_cover"].format(week=week), 120, 560),
                          (prof["week_cover_sub"].format(first=first, last=last), 44, 655)):
        draw.text((w // 2, y), text, font=ImageFont.truetype(font_file, size), fill=(255, 255, 255), anchor="mm",
                  stroke_width=max(3, size // 16), stroke_fill=(0, 0, 0))
    for quality in (90, 82, 74):
        img.save(out, quality=quality)
        if Path(out).stat().st_size <= upload.COVER_MAX_BYTES:
            return out
    raise RuntimeError("%s: cover over 2 MB" % out)


def input_key(eps, lang, slug, cuts):
    h = hashlib.sha1(json.dumps(cuts).encode())
    for ep_id in eps:
        st = final_file(slug, ep_id, lang).stat()
        h.update(("%s %d %d" % (ep_id, st.st_size, st.st_mtime_ns)).encode())
    return h.hexdigest()


def plan_week(slug, eps, lang):
    """Per episode: seconds skipped at the head of its final file (its opening), seconds kept after that, and its
    chapter start in the week, from the episodes' timelines and final files."""
    skips, cuts, starts, at = [], [], [], 0.0
    for k, ep_id in enumerate(eps):
        timeline = read_json(run_path("%s/%s" % (slug, ep_id), lang, "timeline.json"))
        final = final_file(slug, ep_id, lang)
        skip = round(opening.offset(final.parent), 4)
        cut = cut_point(timeline, probe_seconds(final) - skip, k == len(eps) - 1)
        skips.append(skip)
        starts.append(round(at, 3))
        cuts.append(round(cut, 3))
        at += cut
    return skips, cuts, starts


def build(slug, week, lang, eps, dry):
    """The week's file, made unless an unchanged one is there; returns (path, meta)."""
    folder = week_dir(slug, week, lang)
    out = folder / ("week-%02d_%s.mp4" % (week, lang))
    skips, cuts, starts = plan_week(slug, eps, lang)
    meta = dict(week=week, lang=lang, episodes=eps, skips=skips, cuts=cuts, starts=starts, seconds=round(sum(cuts), 3),
                key=input_key(eps, lang, slug, [skips, cuts]))
    old = read_json(folder / "compilation.json")
    if out.exists() and old and old.get("key") == meta["key"]:
        return out, old
    cmd = build_command([(final_file(slug, e, lang), sk, c, k == len(eps) - 1)
                         for k, (e, sk, c) in enumerate(zip(eps, skips, cuts))],
                        folder / ("week-%02d_%s.partial.mp4" % (week, lang)))
    if dry:
        print("would build %s (%.1f min) with:\n%s" % (out, meta["seconds"] / 60, " ".join(cmd)))
        return out, meta
    folder.mkdir(parents=True, exist_ok=True)
    started = time.time()
    run_quiet(cmd, log_path=folder / "encode.log")
    got = probe_seconds(folder / ("week-%02d_%s.partial.mp4" % (week, lang)))
    if abs(got - meta["seconds"]) > 1.0:
        raise RuntimeError("week %d %s: built %.1f s, expected %.1f s" % (week, lang, got, meta["seconds"]))
    os.replace(folder / ("week-%02d_%s.partial.mp4" % (week, lang)), out)
    meta.update(built=time.strftime("%Y-%m-%d %H:%M:%S"), build_seconds=round(time.time() - started, 1))
    write_json(folder / "compilation.json", meta)
    log("week %d %s built: %s, %.1f min, %d episodes, in %.0f s" % (week, lang, out.name, got / 60, len(eps),
                                                                    meta["build_seconds"]))
    return out, meta


def publish_slot(series, last_publish, now=None):
    """The first daily publish_time_utc after the week's last episode publishes and at least MIN_LEAD_HOURS ahead."""
    now = now or upload.utc_now()
    hh, mm = (int(x) for x in conf(series).get("publish_time_utc", PUBLISH_TIME).split(":"))
    floor = max(now + datetime.timedelta(hours=upload.MIN_LEAD_HOURS),
                datetime.datetime.strptime(last_publish, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
                if last_publish else now)
    day = floor.date()
    while True:
        t = datetime.datetime(day.year, day.month, day.day, hh, mm, tzinfo=UTC)
        if t > floor:
            return stamp(t)
        day += datetime.timedelta(days=1)


def upload_week(client, series, slug, week, lang, ch, eps, last_publish, video, meta):
    """Upload (once), cover, optional playlist, publish time when scheduling is on. Returns the video id."""
    key = "%s/week-%02d" % (slug, week)
    numbers = [load_episode(slug, e)["number"] for e in eps]
    ep0 = load_episode(slug, eps[0])
    rec_path = record_path(slug, week, lang, ch["key"])
    rec = read_json(rec_path, {})
    title = week_title(ep0, lang, week, numbers[0], numbers[-1])
    text = week_description(ep0, lang, ch, week, numbers[0], numbers[-1], chapter_lines(slug, eps, meta["starts"], lang))
    schedule = bool(conf(series).get("schedule"))
    body = dict(snippet=dict(title=title, description=text, tags=upload.check_tags(list(series["youtube"].get("tags", []))),
                             categoryId=str(series["youtube"].get("category_id", "24")), defaultLanguage=lang,
                             defaultAudioLanguage=lang),
                status=upload.status_body(publish_slot(series, last_publish) if schedule else None))
    if not client.dry_run:
        units, uploads = upload.quota_used()
        if not rec.get("video_id") and (uploads + 1 > upload.DAILY_UPLOADS or units + WEEK_UNITS > upload.DAILY_UNITS):
            raise Deferred("quota for today would run out: %d units and %d uploads used" % (units, uploads))
    vid = rec.get("video_id")
    if not vid:
        if rec.get("upload_session"):
            state, value = upload.session_state(client, rec["upload_session"], video.stat().st_size)
            if state == "gone":
                rec.pop("upload_session")
                write_json(rec_path, rec)
            elif state == "done":
                vid = value["id"]
        if not vid and not rec.get("upload_session"):
            found = upload.find_uploaded(client, ch, title, key)
            if found:
                status = upload.youtube_status(client, found, key)
                rec.update(video_id=found, title=title, found_on_channel=True, publish_at=upload.youtube_time(status.get("publishAt")),
                           published=status.get("privacyStatus") == "public")
                if not client.dry_run:
                    write_json(rec_path, rec)
                log("%s %s: channel %s already has a video titled %r (%s): recorded it, not uploaded again"
                    % (key, lang, ch["key"], title, found))
                vid = found
            else:
                _, headers, _ = client.call("POST", UPLOAD, params=dict(uploadType="resumable", part="snippet,status"), body=body,
                                            headers={"X-Upload-Content-Length": str(video.stat().st_size if video.exists() else 0),
                                                     "X-Upload-Content-Type": "video/mp4"})
                if client.dry_run:
                    client.call("PUT", "<session URI from the Location header>", data=video if video.exists() else b"",
                                headers={"Content-Type": "video/mp4"}, api="videos.insert", episode=key)
                    vid = "<video id of week %d>" % week
                else:
                    session = upload.header(headers, "Location")
                    if not session:
                        raise RuntimeError("%s: the upload request returned no session" % key)
                    rec.update(upload_session=session, title=title, publish_at=body["status"].get("publishAt"))
                    write_json(rec_path, rec)
        if not vid and rec.get("upload_session"):
            resource = upload.send_video(client, rec["upload_session"], video)
            if resource is None:
                rec.pop("upload_session")
                write_json(rec_path, rec)
                raise RuntimeError("%s: the upload session expired while sending; the next run starts a new one" % key)
            vid = resource["id"]
        if not client.dry_run and not rec.get("video_id"):
            upload.log_quota("videos.insert", key, False)
            rec.pop("upload_session", None)
            rec.update(video_id=vid, title=title, uploaded=time.strftime("%Y-%m-%d %H:%M:%S"), episodes=eps,
                       publish_at=rec.get("publish_at") or body["status"].get("publishAt"))
            write_json(rec_path, rec)
            log("%s %s uploaded as %s, private %s" % (key, lang, vid, "until %s" % rec["publish_at"] if rec.get("publish_at")
                                                       else "with no publish time"))
    if schedule and vid and not rec.get("publish_at") and not rec.get("published") and rec.get("video_id"):
        status = {} if client.dry_run else upload.youtube_status(client, vid, key)
        if status.get("publishAt") or status.get("privacyStatus") == "public":
            rec.update(publish_at=upload.youtube_time(status.get("publishAt")), published=status.get("privacyStatus") == "public")
        else:
            slot = publish_slot(series, last_publish)
            client.call("PUT", API + "/videos", params=dict(part="status"), api="videos.update", episode=key,
                        body=dict(id=vid, status=upload.status_body(slot)))
            rec["publish_at"] = slot
            log("%s %s: %s scheduled for %s" % (key, lang, vid, slot))
        if not client.dry_run:
            write_json(rec_path, rec)
    elif not schedule and vid and not rec.get("publish_at") and not rec.get("published"):
        log("%s %s: %s is private with no publish time: it waits for the owner to look at it in Studio "
            "(youtube.compilation.schedule)" % (key, lang, vid))
    week_dir(slug, week, lang).mkdir(parents=True, exist_ok=True)
    cover = make_cover(slug, eps, lang, week, numbers[0], numbers[-1], week_dir(slug, week, lang) / "cover.jpg")
    digest = upload.cover_digest(cover)
    if rec.get("thumbnail") != digest:
        if not client.dry_run:
            upload.wait_processed(client, vid, key, limit_s=3600)
        client.call("POST", THUMB, params=dict(videoId=vid), data=cover, headers={"Content-Type": "image/jpeg"},
                    api="thumbnails.set", episode=key)
        if not client.dry_run:
            rec["thumbnail"] = digest
            write_json(rec_path, rec)
    playlist = conf(series).get("playlist_id")
    if playlist and not rec.get("playlist_item"):
        _, _, answer = client.call("POST", API + "/playlistItems", params=dict(part="snippet"), api="playlistItems.insert",
                                   episode=key, body=dict(snippet=dict(playlistId=playlist,
                                                                       resourceId=dict(kind="youtube#video", videoId=vid))))
        if not client.dry_run:
            rec["playlist_item"] = answer.get("id")
            write_json(rec_path, rec)
    return vid


def week_done(rec, series):
    if not (rec.get("video_id") and rec.get("thumbnail")):
        return False
    if conf(series).get("playlist_id") and not rec.get("playlist_item"):
        return False
    return bool(rec.get("publish_at") or rec.get("published") or not conf(series).get("schedule"))


def next_week(slug, series, lang, ch, ids):
    """(week, episodes, last publish, None) of the first week of this channel not done yet and ready, or
    (week, None, None, why) when that week is not ready; None when there is nothing more."""
    week = 1
    while True:
        numbers = block_numbers(slug, series, week)
        if not numbers:
            return None
        if not week_done(read_json(record_path(slug, week, lang, ch["key"]), {}), series):
            why, eps, last = readiness(slug, numbers, ids, lang, ch)
            return week, eps, last, why
        if numbers[-1] == season_end(slug):
            return None
        week += 1


def run_all(slug, dry):
    series = load_series(slug)
    ids = episode_ids(slug)
    failed = deferred = 0
    unconfigured = False
    for lang, ch in channels(series):
        found = next_week(slug, series, lang, ch, ids)
        if found is None:
            continue
        week, eps, last, why = found
        if why:
            log("compilation week %d %s: waits (%s)" % (week, lang, why))
            continue
        if not dry and not upload.token_path(ch["key"]).exists():
            log("compilation NOT CONFIGURED: channel %s has no token file: run scripts/youtube_auth.py %s" % (ch["key"], ch["key"]))
            unconfigured = True
            continue
        try:
            rec = read_json(record_path(slug, week, lang, ch["key"]), {})
            out = week_dir(slug, week, lang) / ("week-%02d_%s.mp4" % (week, lang))
            if rec.get("video_id"):
                meta = read_json(week_dir(slug, week, lang) / "compilation.json")
            else:
                out, meta = build(slug, week, lang, eps, dry)
            upload_week(upload.Client(dry, ch["key"]), series, slug, week, lang, ch, eps, last, out, meta)
        except Exception as e:  # noqa: BLE001 - one channel's trouble does not stop the others
            late = isinstance(e, Deferred)
            deferred, failed = deferred + late, failed + (not late)
            log("compilation week %d %s %s: %s" % (week, lang, "DEFERRED to the next run" if late else "FAILED", e))
    link_failed, link_deferred = link_all(slug, dry)
    failed, deferred = failed + link_failed, deferred + link_deferred
    return 1 if failed else upload.EXIT_DEFERRED if deferred else upload.EXIT_NOT_CONFIGURED if unconfigured else 0


def with_week_line(text, line, playlist_label):
    """The description with the week line added after its season playlist line, where description() puts it (else at
    the end); unchanged when the line is already there."""
    if line in text:
        return text
    rows = text.split("\n")
    for i, row in enumerate(rows):
        if row.startswith(playlist_label + ":"):
            return "\n".join(rows[:i + 1] + [line] + rows[i + 1:])
    return text.rstrip("\n") + "\n\n" + line


SNIPPET_KEYS = ("title", "description", "tags", "categoryId", "defaultLanguage", "defaultAudioLanguage")
LINK_UNITS = 51  # videos.list + videos.update per episode


def link_week(client, slug, week, lang, ch, path, dry, now=None):
    """Ruling 68: once the week's video is public on YouTube, each of its episodes' descriptions gets the week line;
    the rest of the description, title, tags and everything else stay as YouTube has them. The record keeps
    public_seen and linked {episode: its video id}, so a rerun does nothing twice."""
    rec = read_json(path, {})
    vid, key = rec.get("video_id"), "%s/week-%02d" % (slug, week)
    if not vid:
        return
    if not rec.get("public_seen"):
        now = now or upload.utc_now()
        if not rec.get("published") and not (rec.get("publish_at") and rec["publish_at"] <= stamp(now)):
            return
        if dry:
            log("%s %s: would check that %s is public, then link its episodes" % (key, lang, vid))
            return
        status = upload.youtube_status(client, vid, key)
        if status.get("privacyStatus") != "public":
            log("%s %s: %s is not public yet (%s): no episode is linked to it" % (key, lang, vid, status.get("privacyStatus")))
            return
        rec["public_seen"] = stamp(now)
        write_json(path, rec)
    line, label = upload.week_line(lang, week, vid), profile(lang)["playlist"]
    linked = rec.setdefault("linked", {})
    for ep_id in rec.get("episodes") or []:
        ep_vid = upload.upload_record(slug, ep_id, lang, ch["key"]).get("video_id")
        if not ep_vid or linked.get(ep_id) == ep_vid:
            continue
        if dry:
            log("%s %s: would add the week line to %s (%s)" % (key, lang, ep_id, ep_vid))
            continue
        units, _ = upload.quota_used()
        if units + LINK_UNITS > upload.DAILY_UNITS:
            raise Deferred("quota for today would run out linking %s: %d units used" % (ep_id, units))
        _, _, answer = client.call("GET", API + "/videos", params=dict(part="snippet", id=ep_vid), api="videos.list",
                                   episode=key)
        items = answer.get("items") or []
        if not items:
            raise RuntimeError("%s: %s (%s) is not on YouTube" % (key, ep_id, ep_vid))
        snippet = {k: v for k, v in items[0]["snippet"].items() if k in SNIPPET_KEYS}
        text = with_week_line(snippet.get("description", ""), line, label)
        if text != snippet.get("description"):
            if len(text) > 5000:
                raise RuntimeError("%s: %s's description would be longer than 5000 characters" % (key, ep_id))
            snippet["description"] = text
            client.call("PUT", API + "/videos", params=dict(part="snippet"), api="videos.update", episode=key,
                        body=dict(id=ep_vid, snippet=snippet))
            log("%s %s: %s (%s) now links to %s" % (key, lang, ep_id, ep_vid, vid))
        linked[ep_id] = ep_vid
        write_json(path, rec)


def week_records(slug, lang, channel):
    return [(int(p.parent.parent.name.split("-")[1]), p)
            for p in sorted((runs_root() / slug / "_weekly").glob("week-*/%s/compilation_%s.json" % (lang, channel)))]


def link_all(slug, dry):
    """(failed, deferred) after linking every public week's episodes on every channel."""
    failed = deferred = 0
    for lang, ch in channels(load_series(slug)):
        if not dry and not upload.token_path(ch["key"]).exists():
            continue
        client = upload.Client(dry, ch["key"])
        for week, path in week_records(slug, lang, ch["key"]):
            try:
                link_week(client, slug, week, lang, ch, path, dry)
            except Exception as e:  # noqa: BLE001 - one week's trouble does not stop the others
                late = isinstance(e, Deferred)
                deferred, failed = deferred + late, failed + (not late)
                log("week %d %s episode links %s: %s" % (week, lang, "DEFERRED to the next run" if late else "FAILED", e))
    return failed, deferred


def report_lines(slug):
    """The morning report's section: each channel's weeks and whether their episodes link to them yet."""
    series = load_series(slug)
    ids, lines = episode_ids(slug), []
    for lang, ch in channels(series):
        week = 1
        while block_numbers(slug, series, week):
            rec = read_json(record_path(slug, week, lang, ch["key"]), {})
            if not rec.get("video_id"):
                break
            eps = rec.get("episodes") or [ids.get(n) for n in block_numbers(slug, series, week)]
            state = ("public" if rec.get("published") else "publishes %s" % rec["publish_at"] if rec.get("publish_at")
                     else "private with no publish time: waits for the owner's look in Studio")
            lines.append("- week %d %s (channel %s): video %s, %s%s" % (week, lang, ch["key"], rec["video_id"], state,
                                                                       "" if rec.get("thumbnail") else ", cover not set yet"))
            linked = rec.get("linked") or {}
            missing = [e for e in eps if e and not linked.get(e)]
            if not rec.get("public_seen"):
                lines.append("  - episode descriptions: not linked yet (the line is added once the video is public)")
            elif missing:
                lines.append("  - episode descriptions: %d of %d link to it; not yet: %s" % (
                    len(eps) - len(missing), len(eps), ", ".join(missing)))
            else:
                lines.append("  - episode descriptions: all %d link to it" % len(eps))
            if block_numbers(slug, series, week)[-1] == season_end(slug):
                break
            week += 1
        found = next_week(slug, series, lang, ch, ids)
        if found and found[3]:
            lines.append("- week %d %s: waits (%s)" % (found[0], lang, found[3]))
    return lines or ["- no channel in the series file"]


def main(argv=None):
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("series")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    for name in upload.PAUSE_FILES:
        if (story.control_dir() / name).exists():
            log("%s is present: no compilation this run" % (story.control_dir() / name))
            return 0
    no_client = not args.dry_run and not (upload.secrets_dir() / "client_secret.json").exists()
    dry = args.dry_run or no_client
    if no_client:
        log("compilation NOT CONFIGURED: no OAuth client file client_secret.json in %s: dry run" % upload.secrets_dir())
    held = False if dry else morning_run.hold_lock("compilation")
    if held is None:
        log("compilation DEFERRED to the next run: another run holds the lock")
        return upload.EXIT_DEFERRED
    try:
        code = run_all(args.series, dry)
        return upload.EXIT_NOT_CONFIGURED if no_client and code == 0 else code
    finally:
        if held:
            morning_run.release_lock(morning_run.lock_path())


if __name__ == "__main__":
    sys.exit(main())
