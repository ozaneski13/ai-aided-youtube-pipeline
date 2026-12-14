"""YouTube Analytics for the morning report (ruling 62): per channel, the latest day YouTube has processed and the 7 days
ending on it, per video (episodes and weekly compilations), plus each episode's public view counter now. Read only;
no third-party packages; no language model.

Sign-in: a token of its own per channel, secrets/youtube/token_<key>_analytics.json, scope yt-analytics.readonly,
written once by the owner with `python scripts/youtube_auth.py <key> --analytics`; the upload token is not touched. With no
such token the section says so and nothing is asked. The live counter (videos.list part=statistics, 1 unit per 50
videos) uses the upload token.

What the API gives (developers.google.com/youtube/analytics, read 2026-12-07): views, engagedViews,
estimatedMinutesWatched, averageViewDuration, averageViewPercentage, subscribersGained, subscribersLost per video
("Top videos" channel report: dimension video, sort, maxResults <= 200). Data comes 48 to 72 hours late and the end
date is cut to the last fully processed day, so "yesterday" is usually not there yet: the report names the day it
shows. Not in the API (Studio only): the Shorts feed's "chose to view" against "swiped away", and views by audio
track or dubbed language.
"""
import datetime
import json
import sys
import urllib.parse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import upload  # noqa: E402
from common import list_episodes, load_series, read_json, runs_root  # noqa: E402

SCOPE = "https://www.googleapis.com/auth/yt-analytics.readonly"
REPORTS = "https://youtubeanalytics.googleapis.com/v2/reports"
METRICS = ["views", "engagedViews", "estimatedMinutesWatched", "averageViewDuration", "averageViewPercentage",
           "subscribersGained", "subscribersLost"]
DAY_METRICS = ["views", "engagedViews", "estimatedMinutesWatched", "subscribersGained", "subscribersLost"]
LOOK_BACK_DAYS = 10
NOT_IN_API = ("Not in the API (Studio only): Shorts feed 'chose to view' vs 'swiped away'; views by audio track or "
              "dubbed language.")


def token_path(channel):
    return upload.secrets_dir() / ("token_%s_analytics.json" % channel)


def videos_of(slug, lang, channel):
    """{video id: label} of a channel's episodes and weekly compilations, from the upload records."""
    found = {}
    for ep_id in list_episodes(slug):
        rec = upload.upload_record(slug, ep_id, lang, channel)
        if rec.get("video_id"):
            found[rec["video_id"]] = ep_id
    for path in sorted((runs_root() / slug / "_weekly").glob("week-*/%s/compilation_%s.json" % (lang, channel))):
        rec = read_json(path, {})
        if rec.get("video_id"):
            found[rec["video_id"]] = path.parent.parent.name
    return found


def query(client, start, end, dimensions, metrics, **extra):
    params = dict(ids="channel==MINE", startDate=start.isoformat(), endDate=end.isoformat(), dimensions=dimensions,
                  metrics=",".join(metrics), **extra)
    _, _, answer = client.call("GET", REPORTS, params=params)
    names = [h["name"] for h in answer.get("columnHeaders", [])]
    return [dict(zip(names, row)) for row in answer.get("rows", [])]


def last_day(client, today):
    """(the latest day with channel data in the last LOOK_BACK_DAYS, that day's channel row), or (None, None)."""
    rows = query(client, today - datetime.timedelta(days=LOOK_BACK_DAYS), today - datetime.timedelta(days=1), "day",
                 DAY_METRICS, sort="day")
    rows = [r for r in rows if any(r.get(m) for m in DAY_METRICS)]
    if not rows:
        return None, None
    return datetime.date.fromisoformat(rows[-1]["day"]), rows[-1]


def per_video(client, start, end):
    return {r["video"]: r for r in query(client, start, end, "video", METRICS, sort="-views", maxResults=200)}


def live_counts(client, ids):
    """{video id: public view count now} by videos.list part=statistics (upload token, 1 unit per 50 ids)."""
    counts, ids = {}, list(ids)
    for i in range(0, len(ids), 50):
        _, _, answer = client.call("GET", upload.API + "/videos", params=dict(part="statistics", id=",".join(ids[i:i + 50])),
                                   api="videos.list", episode="analytics")
        for item in answer.get("items", []):
            counts[item["id"]] = item.get("statistics", {}).get("viewCount")
    return counts


def fmt_row(label, vid, row, live):
    if row is None:
        data = "no data"
    else:
        subs = int(row.get("subscribersGained", 0)) - int(row.get("subscribersLost", 0))
        data = "%d views, %d engaged, %.0f min watched, avg %.0f s (%.0f%%), subscribers %+d" % (
            row.get("views", 0), row.get("engagedViews", 0), row.get("estimatedMinutesWatched", 0),
            row.get("averageViewDuration", 0), row.get("averageViewPercentage", 0), subs)
    return "| %s | %s | %s | %s |" % (label, vid, data, live if live is not None else "-")


def channel_lines(client, live_client, slug, lang, ch, today):
    vids = videos_of(slug, lang, ch["key"])
    if not vids:
        return ["- %s (channel %s): no uploaded video yet" % (lang, ch["key"])]
    day, total = last_day(client, today)
    if day is None:
        return ["- %s (channel %s): YouTube has no processed data for the last %d days yet" % (lang, ch["key"], LOOK_BACK_DAYS)]
    lines = []
    if day < today - datetime.timedelta(days=1):
        lines.append("- %s (channel %s): yesterday (%s) is not processed yet (YouTube is 48-72 h late); latest day "
                     "with data: %s" % (lang, ch["key"], today - datetime.timedelta(days=1), day))
    subs = int(total.get("subscribersGained", 0)) - int(total.get("subscribersLost", 0))
    lines.append("- channel %s on %s: %d views, %d engaged, %.0f min watched, subscribers %+d" % (
        ch["key"], day, total.get("views", 0), total.get("engagedViews", 0), total.get("estimatedMinutesWatched", 0), subs))
    one, week = per_video(client, day, day), per_video(client, day - datetime.timedelta(days=6), day)
    live = live_counts(live_client, vids) if live_client else {}
    for title, rows in (("%s" % day, one), ("7 days %s to %s" % (day - datetime.timedelta(days=6), day), week)):
        lines += ["", "%s, %s:" % (lang, title), "", "| Video | Id | YouTube Analytics | Views now |", "|---|---|---|---|"]
        shown = [v for v in vids if v in rows] or []
        for vid in sorted(shown, key=lambda v: vids[v]):
            lines.append(fmt_row(vids[vid], vid, rows[vid], live.get(vid)))
        other = len(rows) - len(shown)
        if not shown:
            lines.append("| (none of this series' videos has data for these days) | | | |")
        if other > 0:
            lines.append("| %d other video(s) of the channel | | | |" % other)
    return lines


def report_lines(slug, dry=False, today=None):
    """The report section; never raises (a failure becomes a line)."""
    today = today or datetime.date.today()
    try:
        series = load_series(slug)
    except Exception as e:  # noqa: BLE001
        return ["- not available: %s" % e]
    lines = []
    for lang in series["languages"]:
        ch = upload.channel_conf(series, lang)
        if not ch:
            continue
        tok = token_path(ch["key"])
        if dry:
            lines.append("- %s (channel %s): dry run, nothing asked" % (lang, ch["key"]))
            continue
        if not tok.exists() or not (upload.secrets_dir() / "client_secret.json").exists():
            lines.append("- %s (channel %s): not configured: no analytics sign-in (run scripts/youtube_auth.py %s "
                         "--analytics)" % (lang, ch["key"], ch["key"]))
            continue
        try:
            client = upload.Client(False, ch["key"], token_file=tok)
            live = upload.Client(False, ch["key"]) if upload.token_path(ch["key"]).exists() else None
            lines += channel_lines(client, live, slug, lang, ch, today)
        except Exception as e:  # noqa: BLE001 - the report goes on without it
            why = str(e).replace("youtube_auth.py %s" % ch["key"], "youtube_auth.py %s --analytics" % ch["key"])
            lines.append("- %s (channel %s): not available: %s" % (lang, ch["key"], why[:300]))
    if not lines:
        return ["- no channel in the series file"]
    return lines + ["", NOT_IN_API]


def main(argv=None):
    """Print the section (python scripts/analytics.py <series>): to see what the morning report will show."""
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    argv = sys.argv[1:] if argv is None else argv
    print("\n".join(report_lines(argv[0])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
