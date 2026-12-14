"""Weekly compilation (ruling 61) against a copy of the tiny fixture series with two-episode weeks: which episodes make
a week, where each is cut, chapters and texts, the publish time, the build (real ffmpeg on small made-up episodes) and
the upload against the fake YouTube of test_upload (nothing leaves the machine). Run with .venv-comfy."""
import datetime
import io
import json
import os
import shutil
import sys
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
import compilation  # noqa: E402
import upload  # noqa: E402
from test_fixture_series import FIXTURES, fake_stills  # noqa: E402
from test_upload import FakeYouTube  # noqa: E402

TMP = common.ROOT / ".cache" / "test_tmp" / "compilation"
SERIES, RUNS, CONTROL, SECRETS = TMP / "series", TMP / "runs", TMP / "control", TMP / "secrets"
UTC = datetime.timezone.utc
NOW = datetime.datetime(2030, 1, 1, 8, 0, tzinfo=UTC)
TIMELINE = dict(seconds=4.0, end_card_seconds=1.0, beats=[dict(id="b01", speech_start=0.2, speech_end=2.5)])


def make_episode_file(path, seconds):
    common.run_quiet(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                      "testsrc2=size=180x320:rate=24:duration=%s" % seconds, "-f", "lavfi", "-i",
                      "sine=frequency=330:sample_rate=48000:duration=%s" % seconds, "-c:v", "libx264", "-pix_fmt",
                      "yuv420p", "-c:a", "aac", "-ac", "2", "-shortest", str(path)])


class Base(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.copytree(FIXTURES / "tiny", SERIES / "tiny")
        for d in (RUNS, CONTROL, SECRETS):
            d.mkdir(parents=True)
        path = SERIES / "tiny" / "series.json"
        series = json.loads(path.read_text(encoding="utf-8"))
        series["youtube"]["compilation"] = dict(episodes=2, schedule=False)
        series["youtube"]["channels"].pop("tr")  # one channel is enough here; parked languages have none
        path.write_text(json.dumps(series, ensure_ascii=False, indent=1), encoding="utf-8")
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(SERIES), "AIDIZI_RUNS": str(RUNS),
                                                "AIDIZI_CONTROL": str(CONTROL), "AIDIZI_SECRETS": str(SECRETS)})
        self.env.start()

    def tearDown(self):
        self.env.stop()
        shutil.rmtree(TMP, ignore_errors=True)

    def series(self):
        return common.load_series("tiny")

    def finish(self, ep_id, publish_at="2030-01-02T09:00:00Z", seconds=4.0):
        ep = common.load_episode("tiny", ep_id)
        fake_stills(ep["key"], ep)
        ld = common.run_dir(ep["key"], "en")
        common.write_json(ld / "timeline.json", dict(TIMELINE, seconds=seconds))
        make_episode_file(common.run_dir(ep["key"], "en", "render") / ("%s_en.mp4" % ep_id), seconds)
        common.write_json(common.run_dir(ep["key"], "en", "check") / "report.json", dict(failed=[]))
        common.write_json(ld / "upload_main.json", dict(video_id="SHORT_" + ep_id, publish_at=publish_at,
                                                        thumbnail="x", playlist_item="p"))

    def run_main(self, *args):
        out = io.StringIO()
        with redirect_stdout(out):
            code = compilation.main(["tiny", *args])
        return code, out.getvalue()


class Plan(Base):
    def test_weeks_are_blocks_and_the_season_end_is_not_left_short(self):
        series = self.series()
        self.assertEqual(compilation.block_numbers("tiny", series, 1), [1, 2])
        series["youtube"]["compilation"] = {}
        self.assertEqual(compilation.block_numbers("tiny", series, 1), list(range(1, 22)))
        self.assertEqual(compilation.block_numbers("tiny", series, 2), list(range(22, 45)))  # 44 is the season's last
        self.assertEqual(compilation.block_numbers("tiny", series, 3), [])

    def test_cut_point_drops_the_next_episode_card_but_never_a_line(self):
        t = dict(seconds=142.375, end_card_seconds=2.6, beats=[dict(speech_end=100.0), dict(speech_end=139.338)])
        self.assertEqual(compilation.cut_point(t, 142.4, last=False), 139.775)
        self.assertEqual(compilation.cut_point(t, 142.4, last=True), 142.4)
        late = dict(t, beats=[dict(speech_end=141.0)])
        self.assertEqual(compilation.cut_point(late, 142.4, last=False), 141.4)
        self.assertEqual(compilation.cut_point(dict(t, beats=[dict(speech_end=142.3)]), 142.4, last=False), 142.4)

    def test_texts_chapters_and_no_shorts_hashtag(self):
        ep = common.load_episode("tiny", "t01e01")
        ch = upload.channel_conf(self.series(), "en")
        self.assertEqual(compilation.timestamp(65.9), "1:05")
        self.assertEqual(compilation.timestamp(3725), "1:02:05")
        self.assertEqual(compilation.week_title(ep, "en", 1, 1, 21), "TINY | Week 1: Episodes 1–21 (Full Story)")
        self.assertEqual(compilation.week_title(ep, "tr", 2, 22, 42), "Minik Fikstür | 2. Hafta: Bölüm 22–42 (Tamamı)")
        chapters = compilation.chapter_lines("tiny", ["t01e01", "t01e02"], [0, 3.2], "en")
        self.assertEqual(chapters, ["0:00 Ep. 1: First Fixture", "0:03 Ep. 2: Second Fixture"])
        text = compilation.week_description(ep, "en", ch, 1, 1, 2, chapters)
        self.assertTrue(text.startswith("Every episode of week 1 in one video: episodes 1 to 2.\n\n0:00 Ep. 1"), text)
        self.assertIn("Episode by episode: https://www.youtube.com/playlist?list=PL_fixture_season_1", text)
        self.assertTrue(text.endswith("Fixture footer.\n\n#tiny"), text)
        self.assertNotIn("#shorts", text)

    def test_publish_time_comes_after_the_weeks_last_episode(self):
        s = self.series()
        now = datetime.datetime(2030, 1, 2, 8, 0, tzinfo=UTC)
        self.assertEqual(compilation.publish_slot(s, "2030-01-07T21:00:00Z", now), "2030-01-08T20:30:00Z")
        self.assertEqual(compilation.publish_slot(s, "2030-01-07T13:00:00Z", now), "2030-01-07T20:30:00Z")
        late = datetime.datetime(2030, 1, 7, 19, 0, tzinfo=UTC)
        self.assertEqual(compilation.publish_slot(s, "2030-01-07T13:00:00Z", late), "2030-01-08T20:30:00Z")

    def test_week_waits_until_every_episode_is_up_with_a_time(self):
        self.finish("t01e01")
        code, out = self.run_main("--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("compilation week 1 en: waits (t01e02 is not uploaded with a publish time yet)", out)
        self.assertIn("- week 1 en: waits (t01e02 is not uploaded with a publish time yet)", "\n".join(compilation.report_lines("tiny")))


class Build(Base):
    def test_episodes_are_joined_cut_and_not_built_twice(self):
        self.finish("t01e01")
        self.finish("t01e02", publish_at="2030-01-02T15:00:00Z")
        out, meta = compilation.build("tiny", 1, "en", ["t01e01", "t01e02"], dry=False)
        self.assertEqual(meta["cuts"][0], 3.0)  # 4 s, card 1 s: cut at 3 s (the line ends at 2.5 s)
        self.assertAlmostEqual(meta["cuts"][1], 4.0, delta=0.05)  # the week's last keeps its card
        self.assertEqual(meta["starts"], [0, 3.0])
        self.assertAlmostEqual(compilation.probe_seconds(out), meta["seconds"], delta=0.15)
        mtime = out.stat().st_mtime_ns
        compilation.build("tiny", 1, "en", ["t01e01", "t01e02"], dry=False)
        self.assertEqual(out.stat().st_mtime_ns, mtime)
        cover = compilation.make_cover("tiny", ["t01e01", "t01e02"], "en", 1, 1, 2, TMP / "cover.jpg")
        with Image.open(cover) as img:
            self.assertEqual(img.size, (1280, 720))
        self.assertLess(cover.stat().st_size, 2 * 1024 * 1024)


    def test_each_episodes_opening_is_left_out(self):
        """Ruling 64: a final file that starts with a 1.5 s opening is joined from after it."""
        self.finish("t01e01", seconds=5.5)
        common.write_json(compilation.final_file("tiny", "t01e01", "en").parent / "opening.json", dict(seconds=1.5))
        common.write_json(common.run_dir("tiny/t01e01", "en") / "timeline.json", dict(TIMELINE, seconds=4.0))
        self.finish("t01e02", publish_at="2030-01-02T15:00:00Z")
        out, meta = compilation.build("tiny", 1, "en", ["t01e01", "t01e02"], dry=False)
        self.assertEqual((meta["skips"], meta["cuts"][0], meta["starts"]), ([1.5, 0.0], 3.0, [0, 3.0]))
        self.assertAlmostEqual(compilation.probe_seconds(out), 7.0, delta=0.15)
        cmd = compilation.build_command([("a.mp4", 1.5, 3.0, False), ("b.mp4", 1.5, 4.0, True)], "o.mp4")
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("[0:v]trim=start=1.500:end=4.500,setpts", graph)
        self.assertIn("[1:a]atrim=start=1.500,asetpts", graph)


class Upload(Base):
    def setUp(self):
        super().setUp()
        common.write_json(SECRETS / "client_secret.json",
                          dict(installed=dict(client_id="fake-id", client_secret="fake-secret", auth_uri="https://fake.auth/")))
        common.write_json(upload.token_path("main"), dict(access_token="fake-access", refresh_token="r",
                                                          expires_at=time.time() + 10 ** 9))
        self.fake, self.sleeps = FakeYouTube(), []
        self.patches = [mock.patch.object(upload, "http_send", self.fake), mock.patch.object(upload, "wait", self.sleeps.append),
                        mock.patch.object(upload, "utc_now", lambda: NOW)]
        for p in self.patches:
            p.start()
        self.finish("t01e01")
        self.finish("t01e02", publish_at="2030-01-02T15:00:00Z")

    def tearDown(self):
        for p in self.patches:
            p.stop()
        super().tearDown()

    def record(self):
        return common.read_json(compilation.record_path("tiny", 1, "en", "main"), {})

    def schedule(self, on):
        path = SERIES / "tiny" / "series.json"
        s = json.loads(path.read_text(encoding="utf-8"))
        s["youtube"]["compilation"]["schedule"] = on
        path.write_text(json.dumps(s, ensure_ascii=False), encoding="utf-8")

    def test_first_week_goes_up_private_with_no_time_until_the_owner_says_so(self):
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake.count("init"), 1)
        body = list(self.fake.videos.values())[0]
        self.assertNotIn("publishAt", body["status"])
        self.assertEqual(body["status"]["privacyStatus"], "private")
        self.assertTrue(body["status"]["containsSyntheticMedia"])
        self.assertEqual(body["snippet"]["title"], "TINY | Week 1: Episodes 1–2 (Full Story)")
        self.assertIn("0:00 Ep. 1: First Fixture\n0:03 Ep. 2: Second Fixture", body["snippet"]["description"])
        self.assertIn("it waits for the owner to look at it in Studio", out)
        rec = self.record()
        self.assertEqual((rec["video_id"], rec["publish_at"], rec["episodes"]), ("VID1", None, ["t01e01", "t01e02"]))
        self.assertTrue(rec["thumbnail"])
        lines = "\n".join(compilation.report_lines("tiny"))
        self.assertIn("week 1 en (channel main): video VID1, private with no publish time: waits for the owner's look", lines)
        self.assertIn("episode descriptions: not linked yet (the line is added once the video is public)", lines)
        self.assertNotIn(None, upload.used_slots("main"))
        code, out = self.run_main()
        self.assertEqual((code, self.fake.count("init")), (0, 1))  # done: not uploaded again

        self.schedule(True)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake.count("init"), 1)
        self.assertEqual(self.fake.updates[-1], dict(id="VID1", status=upload.status_body("2030-01-02T20:30:00Z")))
        self.assertEqual(self.record()["publish_at"], "2030-01-02T20:30:00Z")
        self.assertNotIn("2030-01-02T20:30:00Z", upload.used_slots("main"))  # the Shorts' slots are not taken
        updates = len(self.fake.updates)
        self.run_main()
        self.assertEqual(len(self.fake.updates), updates)

    def test_with_scheduling_on_a_new_week_goes_up_with_its_time(self):
        self.schedule(True)
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(list(self.fake.videos.values())[0]["status"]["publishAt"], "2030-01-02T20:30:00Z")

    def test_channel_upload_limit_defers(self):
        self.fake.fail["init"] = [(400, "uploadLimitExceeded")]
        code, out = self.run_main()
        self.assertEqual(code, upload.EXIT_DEFERRED, out)
        self.assertIn("compilation week 1 en DEFERRED to the next run", out)
        self.assertFalse(self.record().get("video_id"))

    def test_found_by_title_is_not_uploaded_again(self):
        self.fake.playlists["UUUC_fixture_channel"] = [dict(id="x", videoId="OLD1", title="TINY | Week 1: Episodes 1–2 (Full Story)")]
        code, out = self.run_main()
        self.assertEqual(code, 0, out)
        self.assertEqual(self.fake.count("init"), 0)
        self.assertEqual(self.record()["video_id"], "OLD1")

    def test_pause_upload_does_nothing(self):
        (CONTROL / "PAUSE_UPLOAD").write_text("")
        code, out = self.run_main()
        self.assertEqual((code, self.fake.calls), (0, []))



class LinkApi:
    """videos.list (status, snippet) and videos.update for the week line; nothing else is expected."""
    def __init__(self, descriptions):
        self.status = {}
        self.snippets = {v: dict(title="T " + v, description=d, tags=["a", "b"], categoryId="24", defaultLanguage="en",
                                 defaultAudioLanguage="en", channelId="UC", thumbnails={}) for v, d in descriptions.items()}
        self.calls, self.updates = [], []

    def __call__(self, method, url, headers, data=None, timeout=600):
        if url.startswith(upload.TOKEN_URI):
            return 200, {}, json.dumps(dict(access_token="fresh", expires_in=3600)).encode()
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
        assert url.startswith(upload.API + "/videos"), url
        self.calls.append((method, q.get("part")))
        if method == "PUT":
            body = json.loads(data)
            self.updates.append(body)
            self.snippets[body["id"]] = body["snippet"]
            return 200, {}, json.dumps(body).encode()
        if q["part"] == "status":
            return 200, {}, json.dumps(dict(items=[dict(status=self.status.get(q["id"], dict(privacyStatus="private")))])).encode()
        return 200, {}, json.dumps(dict(items=[dict(id=q["id"], snippet=self.snippets[q["id"]])])).encode()


class Links(Base):
    """Ruling 68: a public week's episodes link to it in their descriptions, nothing else changes, never twice."""
    LINE = "Watch all of week 1 in one video: https://youtu.be/WK"

    def setUp(self):
        super().setUp()
        common.write_json(SECRETS / "client_secret.json", dict(installed=dict(client_id="i", client_secret="s")))
        common.write_json(SECRETS / "token_main.json", dict(access_token="t", refresh_token="r", expires_at=time.time() + 10 ** 9))
        for e in ("t01e01", "t01e02"):
            common.write_json(common.run_dir("tiny/" + e, "en") / "upload_main.json", dict(video_id="S_" + e))
        self.path = compilation.record_path("tiny", 1, "en", "main")
        self.path.parent.mkdir(parents=True)
        common.write_json(self.path, dict(video_id="WK", publish_at="2030-01-02T20:30:00Z", episodes=["t01e01", "t01e02"]))
        ep = common.load_episode("tiny", "t01e01")
        self.before = upload.description(ep, "en", next_id="S_t01e02")
        self.api = LinkApi({"S_t01e01": self.before, "S_t01e02": "Second\n\nSeason playlist: x\n\n#tiny"})
        self.patch = mock.patch.object(upload, "http_send", self.api)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        super().tearDown()

    def link(self, now):
        ch = upload.channel_conf(self.series(), "en")
        compilation.link_week(upload.Client(False, "main"), "tiny", 1, "en", ch, self.path, False, now)
        return common.read_json(self.path)

    def test_nothing_before_the_publish_time_nor_while_youtube_says_private(self):
        rec = self.link(datetime.datetime(2030, 1, 2, 20, 0, tzinfo=UTC))
        self.assertEqual((self.api.calls, rec.get("public_seen")), ([], None))
        rec = self.link(datetime.datetime(2030, 1, 2, 21, 0, tzinfo=UTC))
        self.assertEqual(self.api.calls, [("GET", "status")])
        self.assertEqual((self.api.updates, rec.get("public_seen"), rec.get("linked")), ([], None, None))
        lines = "\n".join(compilation.report_lines("tiny"))
        self.assertIn("episode descriptions: not linked yet (the line is added once the video is public)", lines)

    def test_public_week_links_each_episode_once_and_changes_nothing_else(self):
        self.api.status["WK"] = dict(privacyStatus="public")
        rec = self.link(datetime.datetime(2030, 1, 2, 21, 0, tzinfo=UTC))
        self.assertEqual(rec["public_seen"], "2030-01-02T21:00:00Z")
        self.assertEqual(rec["linked"], {"t01e01": "S_t01e01", "t01e02": "S_t01e02"})
        first, second = self.api.updates
        rows = self.before.split("\n")
        at = [i for i, r in enumerate(rows) if r.startswith("Season playlist:")][0]
        self.assertEqual(first["snippet"]["description"], "\n".join(rows[:at + 1] + [self.LINE] + rows[at + 1:]))
        self.assertEqual(second["snippet"]["description"], "Second\n\nSeason playlist: x\n" + self.LINE + "\n\n#tiny")
        self.assertEqual({k: v for k, v in first["snippet"].items() if k != "description"},
                         dict(title="T S_t01e01", tags=["a", "b"], categoryId="24", defaultLanguage="en",
                              defaultAudioLanguage="en"))
        self.assertEqual([u.get("status") for u in self.api.updates], [None, None])
        # a later rebuild of the description (the next episode's link) keeps the line where it was put
        ep = common.load_episode("tiny", "t01e01")
        self.assertEqual(upload.description(ep, "en", next_id="S_t01e02"), first["snippet"]["description"])
        self.assertIn("episode descriptions: all 2 link to it", "\n".join(compilation.report_lines("tiny")))
        calls = len(self.api.calls)
        self.link(datetime.datetime(2030, 1, 3, 6, 0, tzinfo=UTC))
        self.assertEqual(len(self.api.calls), calls)  # recorded: nothing asked or sent again

    def test_a_description_that_has_the_line_is_not_sent_again(self):
        self.api.status["WK"] = dict(privacyStatus="public")
        self.api.snippets["S_t01e02"]["description"] = "x\n" + self.LINE
        rec = self.link(datetime.datetime(2030, 1, 2, 21, 0, tzinfo=UTC))
        self.assertEqual([u["id"] for u in self.api.updates], ["S_t01e01"])
        self.assertEqual(rec["linked"]["t01e02"], "S_t01e02")

    def test_a_week_with_no_public_record_is_not_in_new_descriptions(self):
        ep = common.load_episode("tiny", "t01e02")
        self.assertNotIn("youtu.be/WK", upload.description(ep, "en"))
        rec = common.read_json(self.path)
        rec["public_seen"] = "2030-01-02T21:00:00Z"
        common.write_json(self.path, rec)
        self.assertIn(self.LINE, upload.description(ep, "en"))


if __name__ == "__main__":
    unittest.main()
