"""Uploader, against fakes only: with no OAuth client file it sends nothing and prints the exact requests; a "real" run
talks to FakeYouTube below in place of Google (nothing leaves the machine, no browser, no secrets/ folder). Channels,
tokens and slots are per language as the fixture series sets them. Runs against the tiny fixture series. Run with
.venv-comfy."""
import datetime
import io
import json
import os
import re
import shutil
import sys
import subprocess
import time
import unittest
import urllib.parse
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import common  # noqa: E402
import upload  # noqa: E402
import youtube_auth  # noqa: E402
from test_fixture_series import ENV, RUNS, fake_stills  # noqa: E402

TMP = common.ROOT / ".cache" / "test_tmp"
SECRETS = TMP / "no_secrets"
FAKE_SECRETS = TMP / "fake_secrets"
CONTROL = TMP / "control"
UTC = datetime.timezone.utc
NOW = datetime.datetime(2030, 1, 1, 8, 0, tzinfo=UTC)
SESSION = "https://fake.session/upload/"


def finished(ep):
    fake_stills(ep["key"], ep)
    for lang in ep["languages"]:
        ld = common.run_dir(ep["key"], lang)
        common.write_json(ld / "timeline.json", dict(shots=[dict(id=s["id"]) for b in ep["beats"] for s in b["shots"]]))
        (common.run_dir(ep["key"], lang, "render") / ("%s_%s.mp4" % (ep["id"], lang))).write_bytes(b"\0" * 4096)
        common.write_json(common.run_dir(ep["key"], lang, "check") / "report.json", dict(failed=[], notes=[]))


def record(ep_id, lang="en", channel="main", **rec):
    common.write_json(common.run_dir("tiny/" + ep_id, lang) / ("upload_%s.json" % channel), rec)


def read_record(ep_id, lang="en", channel="main"):
    return common.read_json(RUNS / "tiny" / ep_id / lang / ("upload_%s.json" % channel), {})


def bodies(out):
    """Every JSON body a dry run printed, in order."""
    found, start = [], 0
    while True:
        i = out.find("\n{\n", start)
        if i < 0:
            return found
        j = out.index("\n}\n", i)
        found.append(json.loads(out[i + 1:j + 2]))
        start = j


class Killed(BaseException):
    """Stands for the uploader being killed in the middle of a request."""


class FakeYouTube:
    """Answers the uploader's requests in place of Google: resumable sessions, processing, cover, playlist, update."""

    def __init__(self):
        self.calls = []      # (kind, method, url, headers)
        self.sessions = {}   # session URI -> dict(size, body, received, video)
        self.videos = {}     # video id -> the insert body it was made from
        self.fail = {}       # kind -> [(status, reason)] answered in place of the next calls of that kind; 0 = reset
        self.kill_after = None
        self.playlists = {}  # playlist id -> [dict(id, videoId, title)], newest first
        self.token_answer = None  # (status, JSON answer) or an exception, in place of a fresh token
        self.updates = []    # bodies of videos.update
        self.status_of = {}  # video id -> its status as videos.list part=status answers (default: private, no time)

    def __call__(self, method, url, headers, data=None, timeout=600):
        kind = self.kind(method, url, headers)
        self.calls.append((kind, method, url, dict(headers)))
        if kind == "token":
            return self.token(url, headers, data)
        assert headers.get("Authorization") == "Bearer fake-access", "no fake token sent"
        if self.fail.get(kind):
            status, reason = self.fail[kind].pop(0)
            if status == 0:
                raise ConnectionResetError("fake connection reset")
            error = dict(code=status, errors=[dict(reason=reason)] if reason else [])
            return status, {}, json.dumps(dict(error=error)).encode()
        return getattr(self, kind)(url, headers, data)

    def kind(self, method, url, headers):
        if url.startswith(upload.TOKEN_URI):
            return "token"
        if url.startswith(upload.API + "/channels"):
            return "channels"
        if url.startswith(upload.API + "/playlistItems") and method == "GET":
            return "playlist_list"
        if url.startswith(SESSION):
            return "query" if headers.get("Content-Range", "").startswith("bytes */") else "bytes"
        if url.startswith(upload.UPLOAD) and method == "POST":
            return "init"
        if url.startswith(upload.THUMB):
            return "thumb"
        if url.startswith(upload.API + "/playlistItems"):
            return "playlist"
        if url.startswith(upload.API + "/videos"):
            return "processing" if method == "GET" else "update"
        raise AssertionError("unexpected request %s %s" % (method, url))

    def count(self, kind):
        return sum(1 for c in self.calls if c[0] == kind)

    def new_session(self, body, size=4096, received=b""):
        uri = SESSION + str(len(self.sessions) + 1)
        self.sessions[uri] = dict(size=size, body=body, received=received, video=None)
        return uri

    def init(self, url, headers, data):
        return 200, {"Location": self.new_session(json.loads(data), int(headers["X-Upload-Content-Length"]))}, b""

    def progress(self, s):
        if s["video"]:
            return 201, {}, json.dumps(s["video"]).encode()
        return 308, ({"Range": "bytes=0-%d" % (len(s["received"]) - 1)} if s["received"] else {}), b""

    def query(self, url, headers, data):
        if url not in self.sessions:
            return 404, {}, b""
        return self.progress(self.sessions[url])

    def bytes(self, url, headers, data):
        s = self.sessions[url]
        start = int(re.match(r"bytes (\d+)-", headers["Content-Range"]).group(1))
        assert start == len(s["received"]), "resumed at %d, server has %d" % (start, len(s["received"]))
        if self.kill_after is not None:
            s["received"] += data[:self.kill_after]
            self.kill_after = None
            raise Killed()
        s["received"] += data
        if len(s["received"]) == s["size"]:
            vid = "VID%d" % (len(self.videos) + 1)
            self.videos[vid] = s["body"]
            s["video"] = dict(id=vid, snippet=s["body"]["snippet"], status=s["body"]["status"])
        return self.progress(s)

    def processing(self, url, headers, data):
        if "part=status" in url:
            vid = url.split("id=")[1].split("&")[0]
            return 200, {}, json.dumps(dict(items=[dict(status=self.status_of.get(vid, dict(privacyStatus="private")))])).encode()
        return 200, {}, json.dumps(dict(items=[dict(processingDetails=dict(processingStatus="succeeded"))])).encode()

    def thumb(self, url, headers, data):
        return 200, {}, b"{}"

    def playlist(self, url, headers, data):
        snippet = json.loads(data)["snippet"]
        item = dict(id="PLI%d" % self.count("playlist"), videoId=snippet["resourceId"]["videoId"], title="")
        self.playlists.setdefault(snippet["playlistId"], []).insert(0, item)
        return 200, {}, json.dumps(dict(id=item["id"])).encode()

    def playlist_list(self, url, headers, data):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        items = [i for i in self.playlists.get(q["playlistId"][0], []) if "videoId" not in q or i["videoId"] == q["videoId"][0]]
        items = items[:int(q.get("maxResults", ["5"])[0])]
        return 200, {}, json.dumps(dict(items=[dict(id=i["id"], snippet=dict(title=i["title"], resourceId=dict(
            kind="youtube#video", videoId=i["videoId"]))) for i in items])).encode()

    def channels(self, url, headers, data):
        cid = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)["id"][0]
        return 200, {}, json.dumps(dict(items=[dict(id=cid, contentDetails=dict(relatedPlaylists=dict(uploads="UU" + cid)))])).encode()

    def token(self, url, headers, data):
        if isinstance(self.token_answer, BaseException):
            raise self.token_answer
        status, answer = self.token_answer or (200, dict(access_token="fake-access", expires_in=3600))
        return status, {}, json.dumps(answer).encode()

    def update(self, url, headers, data):
        self.updates.append(json.loads(data))
        return 200, {}, b"{}"


class Base(unittest.TestCase):
    secrets = SECRETS

    def setUp(self):
        self.env = mock.patch.dict(os.environ, dict(ENV, AIDIZI_SECRETS=str(self.secrets), AIDIZI_CONTROL=str(CONTROL)))
        self.env.start()
        for d in (RUNS, SECRETS, FAKE_SECRETS, CONTROL):
            shutil.rmtree(d, ignore_errors=True)
        self.secrets.mkdir(parents=True, exist_ok=True)
        CONTROL.mkdir(parents=True, exist_ok=True)
        for ep_id in ("t01e01", "t01e02"):
            finished(common.load_episode("tiny", ep_id))

    def tearDown(self):
        self.env.stop()
        for d in (RUNS, SECRETS, FAKE_SECRETS, CONTROL):
            shutil.rmtree(d, ignore_errors=True)

    def run_upload(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = upload.main(["tiny", *args])
        return code, out.getvalue()


class DryRun(Base):
    def run_upload(self, *args):
        return super().run_upload(*args, "--dry-run")

    def test_no_client_file_means_dry_run_and_not_configured(self):
        code, out = Base.run_upload(self, "t01e01", "--publish-at", "2030-01-01T15:00:00Z")
        self.assertEqual(code, upload.EXIT_NOT_CONFIGURED)
        self.assertIn("upload NOT CONFIGURED: no OAuth client file client_secret.json in %s" % SECRETS, out)
        self.assertIn("POST https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet%2Cstatus", out)
        body = bodies(out)[0]
        self.assertEqual(body["snippet"]["title"], "Too quiet? | TINY Ep. 1")  # the cover hook first (ruling 65)
        self.assertEqual(body["status"], dict(privacyStatus="private", publishAt="2030-01-01T15:00:00Z",
                                              containsSyntheticMedia=True, selfDeclaredMadeForKids=False,
                                              embeddable=True, license="youtube"))
        self.assertEqual(body["snippet"]["tags"], ["fixture", "tiny"])
        self.assertEqual(body["snippet"]["categoryId"], "24")
        self.assertIn("Season playlist: https://www.youtube.com/playlist?list=PL_fixture_season_1", body["snippet"]["description"])
        self.assertIn("Next episode: Second Fixture, coming soon", body["snippet"]["description"])
        self.assertIn('"playlistId": "PL_fixture_season_1"', out)
        self.assertIn("POST https://youtube.googleapis.com/upload/youtube/v3/thumbnails/set?videoId=", out)
        self.assertIn("Authorization: Bearer <access token>", out)
        self.assertEqual((body["snippet"]["defaultLanguage"], body["snippet"]["defaultAudioLanguage"]), ("en", "en"))
        self.assertIn("<%d bytes of %s>" % (4096, RUNS / "tiny" / "t01e01" / "en" / "render" / "t01e01_en.mp4"), out)
        self.assertNotIn("PUT https://youtube.googleapis.com/youtube/v3/videos", out)
        with Image.open(RUNS / "tiny" / "t01e01" / "en" / "render" / "cover.jpg") as cover:
            self.assertEqual(cover.size, (1080, 1920))
        self.assertTrue(body["snippet"]["description"].endswith("\n\n#shorts #tiny"))
        self.assertFalse((RUNS / "tiny" / "t01e01" / "en" / "upload_main.json").exists())
        self.assertFalse((RUNS / "tiny" / "t01e01" / "tr" / "upload_tr.json").exists())

    def test_each_language_goes_to_its_own_channel(self):
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, 0)
        en, tr = [b for b in bodies(out) if "snippet" in b and "status" in b]
        self.assertEqual((tr["snippet"]["defaultLanguage"], tr["snippet"]["defaultAudioLanguage"]), ("tr", "tr"))
        self.assertEqual(tr["snippet"]["title"], "Fazla sessiz mi? | Minik Fikstür Bölüm 1")
        self.assertIn("Sezonun oynatma listesi: https://www.youtube.com/playlist?list=PL_fixture_tr_1", tr["snippet"]["description"])
        self.assertIn('"playlistId": "PL_fixture_tr_1"', out)
        self.assertEqual(en["status"]["publishAt"][11:], "09:00:00Z")
        self.assertEqual(tr["status"]["publishAt"][11:], "10:00:00Z")
        self.assertIn("dry run: channel tr has no token yet; a real run skips it", out)
        self.assertTrue((RUNS / "tiny" / "t01e01" / "tr" / "render" / "cover.jpg").exists())

    def test_language_without_a_channel_is_skipped(self):
        load = upload.load_episode

        def en_only(slug, ep_id):
            ep = load(slug, ep_id)
            ep["youtube"]["channels"] = {"en": ep["youtube"]["channels"]["en"]}
            return ep

        with mock.patch.object(upload, "load_episode", en_only):
            code, out = self.run_upload("t01e01", "--publish-at", "2030-01-01T15:00:00Z")
        self.assertEqual(code, 0)
        self.assertIn("tiny/t01e01 tr: the series file names no channel for this language (youtube.channels); skipped", out)
        self.assertNotIn('"defaultLanguage": "tr"', out)
        self.assertEqual(out.count("POST https://www.googleapis.com/upload/youtube/v3/videos"), 1)
        self.assertFalse((RUNS / "tiny" / "t01e01" / "tr" / "render" / "cover.jpg").exists())

    def test_texts_in_each_language(self):
        ep = common.load_episode("tiny", "t01e01")
        self.assertEqual(upload.video_title(ep, "tr"), "Fazla sessiz mi? | Minik Fikstür Bölüm 1")
        text = upload.description(ep, "tr")
        self.assertTrue(text.startswith("İlk Fikstür\n\nBir fikstür kancası.\n"))
        self.assertIn("Sonraki bölüm: İkinci Fikstür, yakında", text)
        self.assertIn("Sezonun oynatma listesi: https://www.youtube.com/playlist?list=PL_fixture_tr_1", text)
        self.assertTrue(text.endswith("\n\nFikstür altbilgisi.\n\n#shorts #minik"))
        en = upload.description(ep, "en")
        self.assertTrue(en.startswith("First Fixture\n\nA fixture hook.\n"))
        self.assertTrue(en.endswith("\n\nFixture footer.\n\n#shorts #tiny"))
        self.assertNotIn("hook", upload.description(common.load_episode("tiny", "t01e02"), "en"))
        body = upload.insert_body(ep, "tr", "2030-01-01T15:00:00Z")
        self.assertEqual((body["snippet"]["defaultLanguage"], body["snippet"]["defaultAudioLanguage"]), ("tr", "tr"))
        self.assertEqual(upload.channel_key(ep, "en"), "main")
        self.assertEqual(upload.channel_key(ep, "tr"), "tr")
        self.assertEqual(upload.channel_conf(ep, "tr")["times_utc"], ["10:00", "16:00"])
        self.assertEqual(upload.channel_conf(ep, "en")["times_utc"], ["09:00", "15:00", "21:00"])
        ep["next_title"] = ""
        self.assertNotIn("Next episode", upload.description(ep, "en"))

    def test_episode_cover_keeps_the_bottom_quarter_and_right_edge_clear(self):
        """A cover per episode, its hook in the upper middle, clear of the Shorts buttons."""
        ep = common.load_episode("tiny", "t01e01")
        out = TMP / "cover_test.jpg"
        upload.make_cover(ep, "tr", out)
        plain = upload.fit_picture(RUNS / "tiny" / "t01e01" / "stills" / "cover.png")
        with Image.open(out) as cover:
            self.assertEqual(cover.size, (1080, 1920))
            a, b = cover.convert("L"), plain.convert("L")
            bottom = [abs(x - y) for x, y in zip(a.crop((0, 1440, 1080, 1920)).getdata(), b.crop((0, 1440, 1080, 1920)).getdata())]
            self.assertLess(max(bottom), 12)
            top = [abs(x - y) for x, y in zip(a.crop((0, 250, 1080, 820)).getdata(), b.crop((0, 250, 1080, 820)).getdata())]
            self.assertGreater(max(top), 100)
        self.assertLess(out.stat().st_size, 2 * 1024 * 1024)
        self.assertEqual(upload.hook_for(ep, "tr"), "Fazla sessiz mi?")
        old = upload.make_cover(common.load_episode("tiny", "t01e02"), "en", TMP / "cover_old.jpg")
        self.assertTrue(old.exists())

    def test_hashtags_are_checked(self):
        ep = common.load_episode("tiny", "t01e01")
        self.assertEqual(upload.hashtags(ep, "tr"), ["#shorts", "#minik"])
        ep["youtube"]["hashtags"] = {"en": ["#a", "#b", "#c", "#d"]}
        with self.assertRaises(ValueError):
            upload.description(ep, "en")
        ep["youtube"]["hashtags"] = {"en": ["no hash"]}
        with self.assertRaises(ValueError):
            upload.description(ep, "en")

    def test_second_episode_links_back_and_updates_the_first(self):
        record("t01e01", video_id="VID1", publish_at="2030-01-01T09:00:00Z", title="TINY | Ep. 1: First Fixture")
        code, out = self.run_upload("t01e02", "--publish-at", "2030-01-01T15:00:00Z")
        self.assertEqual(code, 0)
        self.assertIn("Previous episode: https://www.youtube.com/shorts/VID1", out)
        self.assertIn("PUT https://youtube.googleapis.com/youtube/v3/videos?part=snippet", out)
        self.assertIn('"id": "VID1"', out)
        # the video on YouTube keeps the title it was uploaded with (ruling 65: no title changes without the owner)
        self.assertIn('"title": "TINY | Ep. 1: First Fixture"', out)
        self.assertNotIn("| TINY Ep. 1", out)
        self.assertIn("Next episode: https://www.youtube.com/shorts/<video id of t01e02>", out)

    def test_two_episodes_in_one_dry_run(self):
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, 0)
        stamps = re.findall(r'"publishAt": "([^"]+)"', out)
        self.assertEqual(len(stamps), 4)
        self.assertEqual(len(set(stamps)), 4)
        self.assertIn("Previous episode: https://www.youtube.com/shorts/<video id of t01e01>", out)
        self.assertIn('"id": "<video id of t01e01>"', out)

    def test_quota_log(self):
        self.run_upload("t01e01", "--publish-at", "2030-01-01T15:00:00Z")
        rows = [json.loads(l) for l in upload.quota_path().read_text(encoding="utf-8").splitlines()]
        self.assertEqual([r["method"] for r in rows], ["channels.list", "playlistItems.list", "videos.insert", "thumbnails.set",
                                                      "playlistItems.list", "playlistItems.insert"] * 2)
        self.assertTrue(all(r["dry_run"] for r in rows))
        self.assertEqual(sum(r["units"] for r in rows), 208)
        self.assertEqual(upload.quota_used(), (0, 0))

    def test_unchecked_episode_is_not_uploaded(self):
        common.write_json(RUNS / "tiny" / "t01e01" / "en" / "check" / "report.json", dict(failed=["loudness"]))
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, 1)
        self.assertNotIn('"defaultLanguage": "en"', out)
        self.assertIn('"defaultLanguage": "tr"', out)

    def test_pause_files(self):
        for name in ("PAUSE_UPLOAD", "PAUSE_ALL"):
            (CONTROL / name).write_text("", encoding="utf-8")
            code, out = self.run_upload("t01e01")
            self.assertEqual(code, 0)
            self.assertIn("%s is present: no upload this run" % (CONTROL / name), out)
            self.assertNotIn("POST", out)
            (CONTROL / name).unlink()

    def test_publish_at_in_the_past_is_refused(self):
        with self.assertRaises(SystemExit):
            self.run_upload("t01e01", "--publish-at", "2020-01-01T15:00:00Z")

    def test_next_free_slot(self):
        now = datetime.datetime(2030, 1, 1, 8, 0, tzinfo=UTC)
        times = ["09:00", "15:00", "21:00"]
        self.assertEqual(upload.next_slot("main", times, now), "2030-01-01T15:00:00Z")
        record("t01e01", publish_at="2030-01-01T15:00:00Z")
        self.assertEqual(upload.next_slot("main", times, now), "2030-01-01T21:00:00Z")
        self.assertEqual(upload.next_slot("tr", times, now), "2030-01-01T15:00:00Z")

    def test_publish_delay(self):
        times = ["09:00", "15:00", "21:00"]
        self.assertEqual(upload.next_slot("main", times, NOW, delay_days=1), "2030-01-02T09:00:00Z")
        self.assertEqual(upload.next_slot("main", times, NOW, delay_days=2), "2030-01-03T09:00:00Z")
        late = datetime.datetime(2030, 1, 1, 23, 30, tzinfo=UTC)
        self.assertEqual(upload.next_slot("main", times, late, delay_days=1), "2030-01-02T09:00:00Z")
        record("t01e01", publish_at="2030-01-02T09:00:00Z")
        self.assertEqual(upload.next_slot("main", times, NOW, delay_days=1), "2030-01-02T15:00:00Z")

    def test_a_slot_is_never_given_before_one_already_held(self):
        """2026-12-07: a free slot between held ones (left by a recomputed time) must not let a later episode go first."""
        times = ["09:00", "15:00", "21:00"]
        record("t01e01", publish_at="2030-01-02T15:00:00Z")
        self.assertEqual(upload.next_slot("main", times, NOW, delay_days=1), "2030-01-02T21:00:00Z")
        record("t01e01", publish_at="2029-12-30T15:00:00Z")  # held slots in the past do not count
        self.assertEqual(upload.next_slot("main", times, NOW, delay_days=1), "2030-01-02T09:00:00Z")

    def test_slots_are_shared_by_every_series_on_a_channel(self):
        common.write_json(common.run_dir("other/x01e01", "en") / "upload_main.json", dict(publish_at="2030-01-02T09:00:00Z"))
        times = ["09:00", "15:00"]
        self.assertEqual(upload.next_slot("main", times, NOW, delay_days=1), "2030-01-02T15:00:00Z")
        self.assertEqual(upload.next_slot("tr", times, NOW, delay_days=1), "2030-01-02T09:00:00Z")

    def test_pacific_day(self):
        self.assertEqual(upload.pacific_day(datetime.datetime(2026, 12, 6, 7, 59, tzinfo=UTC)), "2026-12-05")
        self.assertEqual(upload.pacific_day(datetime.datetime(2026, 12, 6, 8, 0, tzinfo=UTC)), "2026-12-06")
        self.assertEqual(upload.pacific_day(datetime.datetime(2026, 7, 1, 6, 59, tzinfo=UTC)), "2026-06-30")
        self.assertEqual(upload.pacific_day(datetime.datetime(2026, 7, 1, 7, 0, tzinfo=UTC)), "2026-07-01")

    def test_limits(self):
        with self.assertRaises(ValueError):
            upload.check_tags(["x" * 100] * 6)
        ep = common.load_episode("tiny", "t01e01")
        ep["youtube_i18n"]["en"]["title"] = "y" * 120
        with self.assertRaises(ValueError):
            upload.video_title(ep, "en")
        ep["youtube_i18n"]["en"]["title"] = "<b>Bold</b>"
        self.assertEqual(upload.video_title(ep, "en"), "bBold/b | TINY Ep. 1")

    def test_title_starts_with_the_youtube_title_then_the_cover_hook(self):
        """Ruling 65: the curiosity phrase first, then series and episode number."""
        ep = common.load_episode("tiny", "t01e01")
        self.assertEqual(upload.video_title(ep, "en"), "Too quiet? | TINY Ep. 1")
        ep["youtube_i18n"]["en"]["title"] = "Why is the lab so quiet?"
        ep["youtube_i18n"]["tr"]["title"] = "Laboratuvar neden bu kadar sessiz?"
        self.assertEqual(upload.video_title(ep, "en"), "Why is the lab so quiet? | TINY Ep. 1")
        self.assertEqual(upload.video_title(ep, "tr"), "Laboratuvar neden bu kadar sessiz? | Minik Fikstür Bölüm 1")
        del ep["cover"]
        del ep["youtube_i18n"]["en"]["title"]
        self.assertEqual(upload.video_title(ep, "en"), "First Fixture | TINY Ep. 1")


class RealRun(Base):
    """A run with a client file and tokens, every request answered by FakeYouTube."""
    secrets = FAKE_SECRETS
    MAIN_ONLY = upload.EXIT_NOT_CONFIGURED  # with tokens("main") alone the tr channel is not configured

    def setUp(self):
        super().setUp()
        common.write_json(FAKE_SECRETS / "client_secret.json",
                          dict(installed=dict(client_id="fake-id", client_secret="fake-secret", auth_uri="https://fake.auth/")))
        self.tokens("main", "tr")
        self.fake, self.sleeps = FakeYouTube(), []
        self.patches = [mock.patch.object(upload, "http_send", self.fake), mock.patch.object(upload, "wait", self.sleeps.append),
                        mock.patch.object(upload, "utc_now", lambda: NOW)]
        for p in self.patches:
            p.start()

    def tearDown(self):
        for p in self.patches:
            p.stop()
        super().tearDown()

    def tokens(self, *channels, expires_at=None):
        for f in FAKE_SECRETS.glob("token_*.json"):
            f.unlink()
        for ch in channels:
            common.write_json(upload.token_path(ch), dict(access_token="fake-access", refresh_token="fake-refresh",
                                                          expires_at=time.time() + 10 ** 9 if expires_at is None else expires_at))

    def inserted(self, lang):
        return [b for b in self.fake.videos.values() if b["snippet"]["defaultLanguage"] == lang]

    def test_upload_to_both_channels(self):
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(self.fake.videos), 4)
        en1, tr1 = read_record("t01e01"), read_record("t01e01", "tr", "tr")
        self.assertEqual(en1["publish_at"], "2030-01-02T09:00:00Z")
        self.assertEqual(read_record("t01e02")["publish_at"], "2030-01-02T15:00:00Z")
        self.assertEqual(tr1["publish_at"], "2030-01-02T10:00:00Z")
        self.assertEqual(read_record("t01e02", "tr", "tr")["publish_at"], "2030-01-02T16:00:00Z")
        for rec in (en1, tr1):
            self.assertTrue(rec["video_id"].startswith("VID"))
            self.assertNotIn("upload_session", rec)
            self.assertTrue(rec["thumbnail"])
        self.assertEqual(read_record("t01e02")["previous_linked"], en1["video_id"])
        tr = self.inserted("tr")
        self.assertEqual([b["snippet"]["defaultAudioLanguage"] for b in tr], ["tr", "tr"])
        self.assertEqual(tr[0]["snippet"]["title"], "Fazla sessiz mi? | Minik Fikstür Bölüm 1")
        playlists = [c for c in self.fake.calls if c[0] == "playlist"]
        self.assertEqual(len(playlists), 4)
        self.assertEqual(self.fake.count("init"), 4)
        rows = [json.loads(l) for l in upload.quota_path().read_text(encoding="utf-8").splitlines()]
        self.assertEqual(sum(1 for r in rows if r["method"] == "videos.insert" and not r["dry_run"]), 4)

    def test_channel_without_a_token_is_not_configured(self):
        self.tokens("main")
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, upload.EXIT_NOT_CONFIGURED, out)
        self.assertEqual(out.count("upload NOT CONFIGURED: channel tr has no token file: run scripts/youtube_auth.py tr"), 1)
        self.assertEqual(len(self.fake.videos), 2)
        self.assertEqual(read_record("t01e01", "tr", "tr"), {})

    def test_recorded_video_is_never_uploaded_again(self):
        self.tokens("main")
        record("t01e01", video_id="VIDX", publish_at="2030-01-02T09:00:00Z", thumbnail=True, playlist_item="P1")
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init") + self.fake.count("bytes"), 0)
        self.assertEqual(self.fake.videos, {})

    def test_changed_cover_is_set_again(self):
        self.tokens("main")
        record("t01e01", video_id="VIDX", publish_at="2030-01-02T09:00:00Z", thumbnail=True, playlist_item="P1")
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("thumb"), 1)
        digest = read_record("t01e01")["thumbnail"]
        self.assertEqual(len(digest), 16)
        self.run_upload("t01e01")
        self.assertEqual(self.fake.count("thumb"), 1)

    def test_test_upload_without_a_publish_time_is_scheduled(self):
        """The first private test upload (2026-12-07) had its publishAt cleared; going live gives it a slot."""
        self.tokens("main")
        record("t01e01", video_id="VIDT", publish_at=None, thumbnail=True, playlist_item="P1",
               test_upload_schedule_cleared="2030-01-01T13:00:00Z")
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        updates = [c for c in self.fake.calls if c[0] == "update"]
        self.assertEqual(len(updates), 1)
        self.assertIn("part=status", updates[0][2])
        self.assertEqual(self.fake.updates[-1], dict(id="VIDT", status=upload.status_body("2030-01-02T09:00:00Z")))
        self.assertEqual(read_record("t01e01")["publish_at"], "2030-01-02T09:00:00Z")
        self.assertIn("VIDT had no publish time (a test upload); scheduled for 2030-01-02T09:00:00Z", out)
        self.assertEqual(self.fake.count("init"), 0)

    def test_rehearsal_uploads_have_no_publish_time_and_going_live_only_schedules_them(self):
        """control/REHEARSAL (2026-12-07): private uploads with no publish time; killed mid-upload, the next run sends
        the rest of the same session; once the file is gone the videos get slots in episode order, never a new upload."""
        self.tokens("main")
        (CONTROL / "REHEARSAL").write_text("", encoding="utf-8")
        self.fake.kill_after = 1000
        with self.assertRaises(Killed):
            self.run_upload("t01e01", "t01e02")
        rec = read_record("t01e01")
        self.assertIsNone(rec["publish_at"])
        self.assertTrue(rec["upload_session"].startswith(SESSION))
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init"), 2)
        self.assertEqual(len(self.fake.videos), 2)
        for body in self.fake.videos.values():
            self.assertEqual(body["status"]["privacyStatus"], "private")
            self.assertNotIn("publishAt", body["status"])
        self.assertIn("uploaded as VID1, private with no publish time", out)
        self.assertEqual([read_record(e).get("publish_at") for e in ("t01e01", "t01e02")], [None, None])
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertIn("has no publish time and keeps none (control/REHEARSAL)", out)
        self.assertFalse([c for c in self.fake.calls if c[0] == "update" and "part=status" in c[2]])
        (CONTROL / "REHEARSAL").unlink()
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init"), 2, "going live uploads nothing again")
        self.assertEqual([read_record(e)["publish_at"] for e in ("t01e01", "t01e02")],
                         ["2030-01-02T09:00:00Z", "2030-01-02T15:00:00Z"])
        self.assertEqual([u["status"]["publishAt"] for u in self.fake.updates if "status" in u],
                         ["2030-01-02T09:00:00Z", "2030-01-02T15:00:00Z"])

    def test_killed_upload_resumes_the_same_session(self):
        self.tokens("main")
        self.fake.kill_after = 1000
        with self.assertRaises(Killed):
            self.run_upload("t01e01")
        rec = read_record("t01e01")
        self.assertTrue(rec["upload_session"].startswith(SESSION))
        self.assertNotIn("video_id", rec)
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init"), 1)
        last = [c for c in self.fake.calls if c[0] == "bytes"][-1]
        self.assertEqual(last[3]["Content-Range"], "bytes 1000-4095/4096")
        self.assertEqual(len(self.fake.videos), 1)
        rec = read_record("t01e01")
        self.assertEqual(rec["video_id"], "VID1")
        self.assertNotIn("upload_session", rec)

    def test_completed_session_is_not_sent_again(self):
        self.tokens("main")
        uri = self.fake.new_session(dict(snippet=dict(defaultLanguage="en"), status={}))
        self.fake.sessions[uri].update(received=b"\0" * 4096, video=dict(id="VIDDONE"))
        record("t01e01", publish_at="2030-01-02T09:00:00Z", upload_session=uri)
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init") + self.fake.count("bytes"), 0)
        self.assertEqual(read_record("t01e01")["video_id"], "VIDDONE")
        self.assertNotIn("NEEDS ATTENTION", out)

    def test_finished_upload_past_its_publish_time_needs_attention(self):
        self.tokens("main")
        uri = self.fake.new_session(dict(snippet=dict(defaultLanguage="en"), status={}))
        self.fake.sessions[uri].update(received=b"\0" * 4096, video=dict(id="VIDLATE"))
        record("t01e01", publish_at="2029-12-31T15:00:00Z", upload_session=uri)
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertIn("tiny/t01e01 en NEEDS ATTENTION: uploaded by an earlier run for 2029-12-31T15:00:00Z", out)
        self.assertEqual(read_record("t01e01")["video_id"], "VIDLATE")

    def test_past_publish_time_is_recomputed(self):
        self.tokens("main")
        record("t01e01", publish_at="2029-12-31T15:00:00Z")
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        (body,) = self.fake.videos.values()
        self.assertEqual(body["status"]["publishAt"], "2030-01-02T09:00:00Z")
        self.assertEqual(read_record("t01e01")["publish_at"], "2030-01-02T09:00:00Z")
        self.assertIn("the recorded publish time 2029-12-31T15:00:00Z is less than 2 hours ahead", out)

    def test_session_with_a_stale_publish_time_is_replaced(self):
        self.tokens("main")
        old = self.fake.new_session(dict(snippet={}, status=dict(publishAt="2030-01-01T09:00:00Z")), received=b"\0" * 100)
        record("t01e01", publish_at="2030-01-01T09:00:00Z", upload_session=old)
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init"), 1)
        (body,) = self.fake.videos.values()
        self.assertEqual(body["status"]["publishAt"], "2030-01-02T09:00:00Z")
        self.assertIsNone(self.fake.sessions[old]["video"])

    def test_failed_episode_stops_its_channel_only(self):
        self.fake.fail["init"] = [(400, "invalidTitle")]
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, 1)
        self.assertIn("upload tiny/t01e01 en FAILED", out)
        self.assertIn("tiny/t01e02 en: not uploaded, an earlier episode of channel main did not upload", out)
        self.assertEqual(read_record("t01e02"), {})
        self.assertEqual(len(self.inserted("tr")), 2)
        self.assertEqual(len(self.inserted("en")), 0)

    def test_server_and_network_errors_are_retried(self):
        self.tokens("main")
        self.fake.fail["bytes"] = [(503, None), (0, None)]
        self.fake.fail["playlist"] = [(500, None)]
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.sleeps, [upload.BACKOFF_S[0], upload.BACKOFF_S[1], upload.BACKOFF_S[0]])
        self.assertEqual(self.fake.count("init"), 1)
        self.assertEqual(len(self.fake.videos), 1)

    def test_quota_exhausted_is_deferred_to_the_next_run(self):
        self.tokens("main")
        self.fake.fail["init"] = [(403, "quotaExceeded")] * (len(upload.BACKOFF_S) + 1)
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, upload.EXIT_DEFERRED)
        self.assertEqual(self.sleeps, list(upload.BACKOFF_S))
        self.assertIn("upload tiny/t01e01 en DEFERRED to the next run", out)
        self.assertIn("tiny/t01e02 en: not uploaded, an earlier episode of channel main did not upload", out)
        self.assertEqual(self.fake.count("init"), len(upload.BACKOFF_S) + 1)
        self.assertEqual(self.fake.videos, {})

    def test_channel_upload_limit_is_deferred_at_once(self):
        """Rehearsal 2026-12-07: the 9th upload in a day got HTTP 400 uploadLimitExceeded; not worth a retry today."""
        self.tokens("main")
        self.fake.fail["init"] = [(400, "uploadLimitExceeded")]
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, upload.EXIT_DEFERRED, out)
        self.assertEqual(self.sleeps, [])
        self.assertEqual(self.fake.count("init"), 1)
        self.assertIn("upload tiny/t01e01 en DEFERRED to the next run", out)
        self.assertIn("tiny/t01e02 en: not uploaded, an earlier episode of channel main did not upload", out)

    def test_interrupted_upload_that_keeps_failing_is_deferred_with_its_session(self):
        self.tokens("main")
        self.fake.fail["bytes"] = [(502, None)] * (len(upload.BACKOFF_S) + 1)
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, upload.EXIT_DEFERRED)
        self.assertTrue(read_record("t01e01")["upload_session"].startswith(SESSION))
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init"), 1)
        self.assertEqual(len(self.fake.videos), 1)

    def test_quota_check_covers_a_whole_episode(self):
        self.tokens("main")
        with open(upload.quota_path(), "a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(method="videos.update", units=upload.DAILY_UNITS - 155, dry_run=False)) + "\n")
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, upload.EXIT_DEFERRED, out)
        self.assertIn("quota for today would run out", out)
        self.assertEqual(self.fake.calls, [])

    def test_video_already_in_the_playlist_is_not_added_again(self):
        self.tokens("main")
        record("t01e01", video_id="VIDX", publish_at="2030-01-02T09:00:00Z", thumbnail=True)
        self.fake.playlists["PL_fixture_season_1"] = [dict(id="PLIOLD", videoId="VIDX", title="")]
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("playlist"), 0)
        self.assertEqual(read_record("t01e01")["playlist_item"], "PLIOLD")
        listed = [c[2] for c in self.fake.calls if c[0] == "playlist_list"]
        self.assertEqual(len(listed), 1)
        self.assertIn("playlistId=PL_fixture_season_1", listed[0])
        self.assertIn("videoId=VIDX", listed[0])

    def test_lost_record_finds_the_uploaded_video_by_title(self):
        self.tokens("main")
        title = upload.video_title(common.load_episode("tiny", "t01e01"), "en")
        self.fake.playlists["UUUC_fixture_channel"] = [dict(id="U2", videoId="VIDNEWER", title="Something else"),
                                                       dict(id="U1", videoId="VIDLOST", title=title)]
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init") + self.fake.count("bytes"), 0)
        rec = read_record("t01e01")
        self.assertEqual(rec["video_id"], "VIDLOST")
        self.assertTrue(rec["thumbnail"])
        self.assertIn("already has a video titled", out)
        self.assertIn("maxResults=50", [c[2] for c in self.fake.calls if c[0] == "playlist_list"][0])

    def test_lost_record_of_a_public_video_is_not_rescheduled(self):
        """Review 2026-12-07: a video found by title keeps the state it has on YouTube."""
        self.tokens("main")
        title = upload.video_title(common.load_episode("tiny", "t01e01"), "en")
        self.fake.playlists["UUUC_fixture_channel"] = [dict(id="U1", videoId="VIDPUB", title=title)]
        self.fake.status_of["VIDPUB"] = dict(privacyStatus="public")
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertFalse([u for u in self.fake.updates if "status" in u], "a public video is never made private again")
        self.assertTrue(read_record("t01e01")["published"])
        self.fake.playlists["UUUC_fixture_channel"].append(dict(id="U2", videoId="VIDSCH", title=upload.video_title(
            common.load_episode("tiny", "t01e02"), "en")))
        self.fake.status_of["VIDSCH"] = dict(privacyStatus="private", publishAt="2030-01-03T09:00:00Z")
        self.run_upload("t01e02")
        self.assertEqual(read_record("t01e02")["publish_at"], "2030-01-03T09:00:00Z")
        self.assertFalse([u for u in self.fake.updates if "status" in u])

    def test_slot_written_but_not_recorded_is_read_back_not_set_again(self):
        """Review 2 (2026-12-07): the scheduling update reached YouTube, then the run died before the record."""
        self.tokens("main")
        record("t01e01", video_id="VIDT", publish_at=None, thumbnail=True, playlist_item="P1")
        self.fake.status_of["VIDT"] = dict(privacyStatus="private", publishAt="2030-01-02T09:00:00.000Z")
        self.run_upload("t01e01")
        self.assertEqual(read_record("t01e01")["publish_at"], "2030-01-02T09:00:00Z")
        self.assertFalse([u for u in self.fake.updates if "status" in u])
        record("t01e02", video_id="VIDP", publish_at=None, thumbnail=True, playlist_item="P2")
        self.fake.status_of["VIDP"] = dict(privacyStatus="public")
        code, out = self.run_upload("t01e02")
        self.assertTrue(read_record("t01e02")["published"])
        self.assertFalse([u for u in self.fake.updates if "status" in u], "a public video is never made private")
        self.assertIn("VIDP already is public on YouTube", out)

    def test_video_that_cannot_get_its_publish_time_stops_its_channel(self):
        """Review 2026-12-07: going live, e01 has a video but no time; if its update fails, e02 must not go first."""
        self.tokens("main")
        record("t01e01", video_id="VIDT", publish_at=None, thumbnail=True, playlist_item="P1")
        self.fake.fail["update"] = [(400, "invalidPublishAt")]
        code, out = self.run_upload("t01e01", "t01e02")
        self.assertEqual(code, 1, out)
        self.assertEqual(self.fake.count("init"), 0)
        self.assertIn("t01e02 en: not uploaded, an earlier episode of channel main did not upload (t01e01 failed)", out)

    def test_recut_keeps_the_old_slot_and_warns_that_the_old_copy_still_publishes(self):
        self.tokens("main")
        record("t01e01", video_id="VIDOLD", publish_at="2030-01-03T09:00:00Z", thumbnail=True, playlist_item="P1",
               replace="re-cut")
        code, out = self.run_upload("t01e01")
        self.assertEqual(read_record("t01e01")["publish_at"], "2030-01-03T09:00:00Z")
        (body,) = self.fake.videos.values()
        self.assertEqual(body["status"]["publishAt"], "2030-01-03T09:00:00Z")
        self.assertIn("until deleted it still publishes at its own time, 2030-01-03T09:00:00Z", out)
        self.assertEqual(self.fake.updates[0], dict(id="VIDOLD", status=upload.status_body(None)))
        self.assertNotIn("publishAt", self.fake.updates[0]["status"])

    def test_recut_replaces_the_test_video_without_deleting_it(self):
        """2026-12-07: s01e01 was re-cut (cold open); its private test video must go up again as a new video."""
        self.tokens("main")
        title = upload.video_title(common.load_episode("tiny", "t01e01"), "en")
        self.fake.playlists["UUUC_fixture_channel"] = [dict(id="U1", videoId="VIDOLD", title=title)]
        record("t01e01", video_id="VIDOLD", publish_at=None, thumbnail=True, playlist_item="P1",
               replace="re-cut with a cold open")
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("init"), 1)
        rec = read_record("t01e01")
        self.assertNotEqual(rec["video_id"], "VIDOLD")
        self.assertEqual(rec["superseded"], ["VIDOLD"])
        self.assertNotIn("replace", rec)
        old = common.read_json(RUNS / "tiny" / "t01e01" / "en" / "upload_main.replaced-VIDOLD.json")
        self.assertEqual(old["video_id"], "VIDOLD")
        self.assertIn("NEEDS ATTENTION: VIDOLD is replaced by a new upload", out)
        self.assertFalse([c for c in self.fake.calls if c[1] == "DELETE"], "code never deletes a video")
        self.run_upload("t01e01")
        self.assertEqual(self.fake.count("init"), 1, "a second run does not upload again")

    def test_token_refresh_network_trouble_is_deferred(self):
        for answer in (ConnectionResetError("fake reset"), (503, dict(error="backendError"))):
            self.tokens("main", expires_at=0)
            self.fake.token_answer = answer
            code, out = self.run_upload("t01e01")
            self.assertEqual(code, upload.EXIT_DEFERRED, out)
            self.assertIn("upload tiny/t01e01 en DEFERRED to the next run", out)
            self.assertEqual(self.fake.videos, {})

    def test_revoked_sign_in_fails_and_names_the_auth_script(self):
        self.tokens("main", expires_at=0)
        self.fake.token_answer = (400, dict(error="invalid_grant", error_description="Token has been expired or revoked."))
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, 1, out)
        self.assertIn("upload tiny/t01e01 en FAILED", out)
        self.assertIn("invalid_grant", out)
        self.assertIn("run scripts/youtube_auth.py main", out)

    def test_refreshed_token_is_used(self):
        self.tokens("main", expires_at=0)
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(self.fake.count("token"), 1)
        self.assertEqual(len(self.fake.videos), 1)

    def test_lock_held_by_another_run_defers_the_upload(self):
        self.tokens("main")
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        lock = RUNS / "morning.lock"
        try:
            RUNS.mkdir(parents=True, exist_ok=True)
            common.write_json(lock, upload.morning_run.lock_record(other.pid))
            code, out = self.run_upload("t01e01")
        finally:
            other.kill()
            other.wait()
        self.assertEqual(code, upload.EXIT_DEFERRED, out)
        self.assertIn("is held by pid %d" % other.pid, out)
        self.assertIn("upload DEFERRED to the next run: another run holds the lock", out)
        self.assertEqual(self.fake.calls, [])
        self.assertEqual(common.read_json(lock)["pid"], other.pid)

    def test_upload_runs_under_the_lock_owner_named_in_its_environment(self):
        self.tokens("main")
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
        lock = RUNS / "morning.lock"
        try:
            RUNS.mkdir(parents=True, exist_ok=True)
            rec = upload.morning_run.lock_record(other.pid)
            common.write_json(lock, rec)
            with mock.patch.dict(os.environ, {"AIDIZI_LOCK_OWNER": "%d:%d" % (other.pid, rec["created"])}),                     mock.patch.object(upload.morning_run.night_run, "ancestors", lambda: []):
                code, out = self.run_upload("t01e01")
        finally:
            other.kill()
            other.wait()
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(len(self.fake.videos), 1)
        self.assertEqual(common.read_json(lock)["pid"], other.pid)

    def test_upload_holds_the_lock_and_releases_it(self):
        self.tokens("main")
        seen = []
        real = self.fake.init

        def init(*a):
            seen.append(common.read_json(RUNS / "morning.lock")["pid"])
            return real(*a)

        self.fake.init = init
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(seen, [os.getpid()])
        self.assertFalse((RUNS / "morning.lock").exists())

    def test_upload_runs_under_the_morning_run_that_holds_the_lock(self):
        self.tokens("main")
        RUNS.mkdir(parents=True, exist_ok=True)
        common.write_json(RUNS / "morning.lock", upload.morning_run.lock_record(os.getppid()))
        code, out = self.run_upload("t01e01")
        self.assertEqual(code, self.MAIN_ONLY, out)
        self.assertEqual(len(self.fake.videos), 1)
        self.assertEqual(common.read_json(RUNS / "morning.lock")["pid"], os.getppid())


class Auth(unittest.TestCase):
    def test_token_per_channel(self):
        with mock.patch.dict(os.environ, {"AIDIZI_SECRETS": str(SECRETS)}):
            self.assertEqual(upload.token_path("tr"), SECRETS / "token_tr.json")
            self.assertEqual(upload.token_path("main"), SECRETS / "token_main.json")

    def test_sign_in_needs_a_plain_channel_key(self):
        with mock.patch.dict(os.environ, {"AIDIZI_SECRETS": str(SECRETS)}):
            for bad in (["../main"], ["Main"], []):
                with self.assertRaises(SystemExit):
                    youtube_auth.main(bad)


if __name__ == "__main__":
    unittest.main()
