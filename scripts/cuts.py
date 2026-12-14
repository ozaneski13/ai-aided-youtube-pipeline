"""60-second test cuts (ruling 67): does a shorter Short get more Shorts-feed
impressions on this new channel? Three already-public episodes get a cut of at most 60 s, made from their final file
with the opening (no new generation), uploaded as a Short of its own, public at 15:30 UTC (not an episode slot), one a
day. After 48 h their views are compared with the full episodes'. No language model.

A cut: the episode's opening, then whole beats of the episode (PLAN), joined with hard cuts and 50 ms audio fades; the
last beat ends where the "next episode" card would start (never sooner than 0.4 s after its line) with a 0.4 s fade.

Records: runs/<series>/_cuts/<episode>/<lang>/cut_<channel>.json, beside the cut file. Nothing else reads them: the
episode upload records (upload_<channel>.json), their publish slots, the next-episode links and the weekly
compilation never see a cut. Not added to the season playlist (it would sit between the episodes).

Usage (run with .venv-comfy):
  python scripts/cuts.py build vows s01e01 ...    make and check the cut files
  python scripts/cuts.py upload vows s01e01 ...   upload them (real calls; resumable; a recorded cut is not sent again)
The morning report's "60-second test cuts" section is report_lines().
"""
import argparse
import datetime
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import analytics  # noqa: E402
import upload  # noqa: E402
from common import load_episode, load_series, log, read_json, run_dir, run_quiet, runs_root, write_json  # noqa: E402
from compilation import AFTER_SPEECH_S, ENCODE, FADE_S, probe_seconds  # noqa: E402

LANG, CHANNEL = "en", "main"
MAX_S = 60.0
JOIN_FADE_S = 0.05
PLAN = {  # beats after the opening, in story order; chosen so a stranger can follow (2026-12-11)
    "s01e01": dict(beats=["b03", "b04", "b01", "b15", "b16", "b20", "b21", "b22", "b23", "b24"],
                   publish_at="2026-12-12T15:30:00Z"),
    "s01e05": dict(beats=["b03", "b06", "b07", "b09", "b12", "b15", "b16"], publish_at="2026-12-13T15:30:00Z"),
    "s01e09": dict(beats=["b04", "b09", "b10", "b12", "b14", "b18", "b19"], publish_at="2026-12-14T15:30:00Z"),
}


def cut_dir(slug, ep_id, lang=LANG):
    return runs_root() / slug / "_cuts" / ep_id / lang


def record_path(slug, ep_id, lang=LANG, channel=CHANNEL):
    return cut_dir(slug, ep_id, lang) / ("cut_%s.json" % channel)


def source(slug, ep_id, lang=LANG):
    """(final file with the opening, its opening.json): render_hook/ for an episode rendered before ruling 64, else
    render/."""
    ld = run_dir("%s/%s" % (slug, ep_id), lang)
    for sub in ("render_hook", "render"):
        video, op = ld / sub / ("%s_%s.mp4" % (ep_id, lang)), read_json(ld / sub / "opening.json")
        if video.exists() and op:
            return video, op
    raise RuntimeError("%s: no final file with an opening" % ep_id)


def segments(timeline, opening_s, beat_ids):
    """[(start, end)] in the final file (the opening first, then the episode shifted by its length): the opening, then
    the beats, adjacent ones merged; the episode's last beat stops where its card starts."""
    beats = {b["id"]: (i, b) for i, b in enumerate(timeline["beats"])}
    order = [beats[b] for b in beat_ids]
    if [i for i, _ in order] != sorted(i for i, _ in order):
        raise ValueError("beats out of story order: %s" % beat_ids)
    last_id = timeline["beats"][-1]["id"]
    card = timeline["seconds"] - timeline["end_card_seconds"]
    spans = [[0.0, round(opening_s, 3)]]
    prev = None
    for i, b in order:
        end = b["end"]
        if b["id"] == last_id:
            end = min(end, max(card, b["speech_end"] + AFTER_SPEECH_S))
        start, end = round(opening_s + b["start"], 3), round(opening_s + end, 3)
        if prev is not None and i == prev + 1:
            spans[-1][1] = end
        else:
            spans.append([start, end])
        prev = i
    return [tuple(s) for s in spans]


def build_command(video, spans, out):
    parts, joined = [], ""
    total = sum(e - s for s, e in spans)
    for i, (s, e) in enumerate(spans):
        d = e - s
        afx = []
        if i:
            afx.append("afade=t=in:d=%.2f" % JOIN_FADE_S)
        if i < len(spans) - 1:
            afx.append("afade=t=out:st=%.3f:d=%.2f" % (d - JOIN_FADE_S, JOIN_FADE_S))
        parts.append("[0:v]trim=start=%.3f:end=%.3f,setpts=PTS-STARTPTS[v%d];[0:a]atrim=start=%.3f:end=%.3f,"
                     "asetpts=PTS-STARTPTS%s[a%d]" % (s, e, i, s, e, "".join("," + f for f in afx), i))
        joined += "[v%d][a%d]" % (i, i)
    end = "[cv]fade=t=out:st=%.3f:d=%.1f[v];[ca]afade=t=out:st=%.3f:d=%.1f[a]" % (
        total - FADE_S, FADE_S, total - FADE_S, FADE_S)
    graph = ";".join(parts) + ";%sconcat=n=%d:v=1:a=1[cv][ca];%s" % (joined, len(spans), end)
    return ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(video), "-filter_complex", graph,
            "-map", "[v]", "-map", "[a]", *ENCODE, str(out)]


def build(slug, ep_id):
    video, op = source(slug, ep_id)
    timeline = read_json(run_dir("%s/%s" % (slug, ep_id), LANG) / "timeline.json")
    spans = segments(timeline, op["seconds"], PLAN[ep_id]["beats"])
    planned = sum(e - s for s, e in spans)
    if planned > MAX_S:
        raise ValueError("%s: the cut is %.2f s, over %.0f s" % (ep_id, planned, MAX_S))
    out_dir = cut_dir(slug, ep_id)
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / ("%s_%s_cut.mp4" % (ep_id, LANG))
    run_quiet(build_command(video, spans, out))
    seconds = probe_seconds(out)
    if seconds > MAX_S:
        raise ValueError("%s: the cut file is %.2f s, over %.0f s" % (ep_id, seconds, MAX_S))
    meta = dict(source=str(video.relative_to(runs_root())), opening_s=op["seconds"], beats=PLAN[ep_id]["beats"],
                spans=spans, seconds=round(seconds, 3))
    write_json(out_dir / "cut.json", meta)
    log("%s: cut %.2f s from %d pieces -> %s" % (ep_id, seconds, len(spans), out))
    return out, meta


def title(ep):
    text = upload.video_title(ep, LANG) + " (1 min)"
    if len(text) > 100:
        raise ValueError("title longer than 100 characters: %r" % text)
    return text


def describe(ep, full_id):
    lines = ["Full episode: %s" % upload.watch_url(full_id), ""]
    hook = ep.get("youtube_i18n", {}).get(LANG, {}).get("line")
    if hook:
        lines += [upload.clean(hook), ""]
    playlist = upload.channel_conf(ep, LANG).get("playlist_id")
    if playlist:
        lines += ["Season playlist: https://www.youtube.com/playlist?list=%s" % playlist, ""]
    foot = upload.footer(ep, LANG)
    if foot:
        lines += [upload.clean(foot), ""]
    lines.append(" ".join(upload.hashtags(ep, LANG)))
    return "\n".join(lines).strip()


def body(ep, full_id, publish_at):
    yt = ep["youtube"]
    snippet = dict(title=title(ep), description=describe(ep, full_id), tags=upload.check_tags(list(yt.get("tags", []))),
                   categoryId=str(yt.get("category_id", "24")), defaultLanguage=LANG, defaultAudioLanguage=LANG)
    return dict(snippet=snippet, status=upload.status_body(publish_at))


def get_status(client, vid, key):
    _, _, answer = client.call("GET", upload.API + "/videos", params=dict(part="status", id=vid), api="videos.list",
                               episode=key)
    items = answer.get("items", [])
    return items[0]["status"] if items else None


def upload_cut(client, slug, ep_id):
    key = "%s/_cuts/%s" % (slug, ep_id)
    ep = load_episode(slug, ep_id)
    video = cut_dir(slug, ep_id) / ("%s_%s_cut.mp4" % (ep_id, LANG))
    meta = read_json(cut_dir(slug, ep_id) / "cut.json")
    if not video.exists() or not meta or meta["seconds"] > MAX_S:
        raise RuntimeError("%s: no checked cut file; run build first" % ep_id)
    full = upload.upload_record(slug, ep_id, LANG, CHANNEL).get("video_id")
    if not full:
        raise RuntimeError("%s: the full episode has no video id" % ep_id)
    pub = PLAN[ep_id]["publish_at"]
    path = record_path(slug, ep_id)
    rec = read_json(path, {})
    if not rec.get("video_id"):
        if (datetime.datetime.strptime(pub, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=upload.UTC) - upload.utc_now()
                < datetime.timedelta(hours=1)):
            raise RuntimeError("%s: publish time %s is less than an hour away" % (ep_id, pub))
        b = body(ep, full, pub)
        if not rec.get("upload_session"):
            _, headers, _ = client.call("POST", upload.UPLOAD, params=dict(uploadType="resumable", part="snippet,status"),
                                        body=b, headers={"X-Upload-Content-Length": str(video.stat().st_size),
                                                         "X-Upload-Content-Type": "video/mp4"})
            session = upload.header(headers, "Location")
            if not session:
                raise RuntimeError("%s: no upload session" % ep_id)
            rec = dict(upload_session=session, title=b["snippet"]["title"], publish_at=pub, full_episode=full,
                       seconds=meta["seconds"])
            write_json(path, rec)
        resource = upload.send_video(client, rec["upload_session"], video)
        if resource is None:
            rec.pop("upload_session")
            write_json(path, rec)
            raise RuntimeError("%s: the upload session expired; run again" % ep_id)
        upload.log_quota("videos.insert", key, False)
        rec.pop("upload_session", None)
        rec.update(video_id=resource["id"], uploaded=time.strftime("%Y-%m-%d %H:%M:%S"))
        write_json(path, rec)
        log("%s: cut uploaded as %s" % (ep_id, rec["video_id"]))
    vid = rec["video_id"]
    upload.wait_processed(client, vid, key)
    status = get_status(client, vid, key)
    if not status or status.get("privacyStatus") != "private" or upload.youtube_time(status.get("publishAt")) != pub:
        raise RuntimeError("%s: cut %s is not private with publishAt %s: %s" % (ep_id, vid, pub, status))
    cover = upload.make_cover(ep, LANG, run_dir("%s/%s" % (slug, ep_id), LANG) / "render" / "cover.jpg")
    if rec.get("thumbnail") != upload.cover_digest(cover):
        client.call("POST", upload.THUMB, params=dict(videoId=vid), data=cover, headers={"Content-Type": "image/jpeg"},
                    api="thumbnails.set", episode=key)
        rec["thumbnail"] = upload.cover_digest(cover)
    rec["verified"] = dict(at=time.strftime("%Y-%m-%d %H:%M:%S"), privacy="private", publish_at=pub, processed=True)
    write_json(path, rec)
    log("RESULT %s cut %s publishAt %s (verified)" % (ep_id, vid, pub))
    return vid


def cut_records(slug):
    return {p.parent.parent.name: read_json(p) for p in sorted((runs_root() / slug / "_cuts").glob("*/%s/cut_%s.json"
                                                                                                  % (LANG, CHANNEL)))
            if read_json(p, {}).get("video_id")}


def hours_since(publish_at, now):
    t = datetime.datetime.strptime(publish_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=upload.UTC)
    return (now - t).total_seconds() / 3600


def pacific_date(publish_at):
    t = datetime.datetime.strptime(publish_at, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=upload.UTC)
    return datetime.date.fromisoformat(upload.pacific_day(t))


def daily_views(client, vid, start, end):
    rows = analytics.query(client, start, end, "day", ["views"], filters="video==%s" % vid, sort="day")
    return sum(int(r.get("views", 0)) for r in rows)


def same_age(client, cut_id, cut_pub, full_id, full_pub, today):
    """(days, cut views, full episode views) over each video's first `days` Pacific days, as far as YouTube Analytics
    has processed the cut's days; None while none is."""
    last, _ = analytics.last_day(client, today)
    first = pacific_date(cut_pub)
    if last is None or last < first:
        return None
    days = (last - first).days + 1
    full_first = pacific_date(full_pub)
    return (days, daily_views(client, cut_id, first, last),
            daily_views(client, full_id, full_first, full_first + datetime.timedelta(days=days - 1)))


def report_lines(slug, dry=False, today=None, now=None):
    """The morning report's section for the test cuts; never raises (a failure becomes a line)."""
    try:
        recs = cut_records(slug)
        if not recs:
            return ["- no test cut uploaded"]
        if dry:
            return ["- %d test cut(s); dry run, nothing asked" % len(recs)]
        now, today = now or upload.utc_now(), today or datetime.date.today()
        live = upload.Client(False, CHANNEL)
        fulls = {ep_id: upload.upload_record(slug, ep_id, LANG, CHANNEL) for ep_id in recs}
        ids = [r["video_id"] for r in recs.values()] + [f["video_id"] for f in fulls.values() if f.get("video_id")]
        views = analytics.live_counts(live, ids)
        tok = analytics.token_path(CHANNEL)
        stats = upload.Client(False, CHANNEL, token_file=tok) if tok.exists() else None
        lines = ["| Cut | Id | Public | Views now | Full episode | Age | Views now | First days (Analytics): cut / full |",
                 "|---|---|---|---|---|---|---|---|"]
        for ep_id, rec in recs.items():
            full = fulls[ep_id]
            age = hours_since(rec["publish_at"], now)
            when = "%.0f h" % age if age >= 0 else "in %.0f h" % -age
            full_age = "%.0f h" % hours_since(full["publish_at"], now) if full.get("publish_at") else "-"
            compare = "-"
            if stats and age >= 0:
                got = same_age(stats, rec["video_id"], rec["publish_at"], full["video_id"], full["publish_at"], today)
                if got:
                    compare = "%d day(s): %d / %d" % got
                else:
                    compare = "not processed yet"
            lines.append("| %s (%.0f s) | %s | %s | %s | %s | %s | %s | %s |" % (
                ep_id, rec.get("seconds", 0), rec["video_id"], when, views.get(rec["video_id"], "-"),
                full.get("video_id", "-"), full_age, views.get(full.get("video_id"), "-"), compare))
        return lines + ["", "Age is hours since the publish time. Analytics days are Pacific days and come 48-72 h late; "
                            "both columns count each video's first days from its own publish day."]
    except Exception as e:  # noqa: BLE001 - the report goes on without it
        return ["- not available: %s: %s" % (type(e).__name__, str(e)[:300])]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=["build", "upload"])
    ap.add_argument("series")
    ap.add_argument("episodes", nargs="+")
    a = ap.parse_args(argv)
    load_series(a.series)
    unknown = [e for e in a.episodes if e not in PLAN]
    if unknown:
        ap.error("no cut plan for %s" % unknown)
    if a.action == "build":
        for ep_id in a.episodes:
            build(a.series, ep_id)
        return 0
    client = upload.Client(False, CHANNEL)
    for ep_id in a.episodes:
        upload_cut(client, a.series, ep_id)
    log("quota today (units, uploads): %s" % (upload.quota_used(),))
    return 0


if __name__ == "__main__":
    sys.exit(main())
