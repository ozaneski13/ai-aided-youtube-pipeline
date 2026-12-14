"""60-second test cuts (ruling 67): the pieces taken from the final file, the title and description, records the
episode pipeline never sees, and the morning report section against a fake API. Nothing leaves the machine. Run with
.venv-comfy."""
import datetime
import json
import os
import shutil
import sys
import time
import unittest
import urllib.parse
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import analytics  # noqa: E402
import common  # noqa: E402
import cuts  # noqa: E402
import upload  # noqa: E402
from test_fixture_series import FIXTURES  # noqa: E402

TMP = common.ROOT / ".cache" / "test_tmp" / "cuts"
SERIES, RUNS, SECRETS = TMP / "series", TMP / "runs", TMP / "secrets"


def beat(i, start, end, speech_end=None):
    return dict(id="b%02d" % i, start=start, end=end, speech_start=start + 0.1,
                speech_end=end - 0.5 if speech_end is None else speech_end)


TIMELINE = dict(seconds=40.0, end_card_seconds=2.6, beats=[
    beat(1, 0.0, 10.0), beat(2, 10.0, 20.0), beat(3, 20.0, 30.0), beat(4, 30.0, 40.0, speech_end=36.0)])


class Pieces(unittest.TestCase):
    def test_opening_then_beats_shifted_merged_and_the_card_left_out(self):
        spans = cuts.segments(TIMELINE, 2.0, ["b01", "b03", "b04"])
        self.assertEqual(spans, [(0.0, 2.0), (2.0, 12.0), (22.0, 39.4)])  # card starts at 37.4 in the episode

    def test_the_last_line_is_never_cut(self):
        late = dict(TIMELINE, beats=TIMELINE["beats"][:3] + [beat(4, 30.0, 40.0, speech_end=39.0)])
        self.assertEqual(cuts.segments(late, 0.0, ["b04"])[-1], (30.0, 39.4))

    def test_beats_out_of_story_order_are_refused(self):
        with self.assertRaises(ValueError):
            cuts.segments(TIMELINE, 2.0, ["b03", "b01"])

    def test_command_joins_the_pieces_with_short_fades_and_fades_out(self):
        cmd = cuts.build_command("in.mp4", [(0.0, 2.0), (22.0, 39.4)], "out.mp4")
        graph = cmd[cmd.index("-filter_complex") + 1]
        self.assertIn("atrim=start=22.000:end=39.400,asetpts=PTS-STARTPTS,afade=t=in:d=0.05[a1]", graph)
        self.assertIn("afade=t=out:st=1.950:d=0.05[a0]", graph)
        self.assertIn("concat=n=2:v=1:a=1[cv][ca]", graph)
        self.assertIn("[cv]fade=t=out:st=19.000:d=0.4[v]", graph)  # 2.0 + 17.4 = 19.4 s long

    def test_the_plan_is_one_cut_a_day_off_the_episode_slots(self):
        times = sorted(p["publish_at"] for p in cuts.PLAN.values())
        self.assertEqual(times, ["2026-12-12T15:30:00Z", "2026-12-13T15:30:00Z", "2026-12-14T15:30:00Z"])


class FakeApi:
    def __call__(self, method, url, headers, data=None, timeout=600):
        if url.startswith(upload.TOKEN_URI):
            return 200, {}, json.dumps(dict(access_token="fresh", expires_in=3600)).encode()
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
        if url.startswith(upload.API + "/videos"):
            counts = dict(CUT="7", FULL="40")
            return 200, {}, json.dumps(dict(items=[dict(id=v, statistics=dict(viewCount=counts[v]))
                                                   for v in q["id"].split(",")])).encode()
        start, end = datetime.date.fromisoformat(q["startDate"]), datetime.date.fromisoformat(q["endDate"])
        end = min(end, datetime.date(2030, 1, 7))
        days = [start + datetime.timedelta(days=i) for i in range((end - start).days + 1)]
        if "filters" not in q:
            heads, rows = ["day"] + analytics.DAY_METRICS, [[d.isoformat(), 1, 1, 1.0, 0, 0] for d in days]
        else:
            per_day = 3 if q["filters"] == "video==CUT" else 10
            heads, rows = ["day", "views"], [[d.isoformat(), per_day] for d in days]
        return 200, {}, json.dumps(dict(columnHeaders=[dict(name=h) for h in heads], rows=rows)).encode()


class Records(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.copytree(FIXTURES / "tiny", SERIES / "tiny")
        for d in (RUNS, SECRETS):
            d.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(SERIES), "AIDIZI_RUNS": str(RUNS),
                                                "AIDIZI_SECRETS": str(SECRETS)})
        self.env.start()
        common.write_json(SECRETS / "client_secret.json", dict(installed=dict(client_id="i", client_secret="s")))
        for name in ("token_main.json", "token_main_analytics.json"):
            common.write_json(SECRETS / name, dict(access_token="t", refresh_token="r", expires_at=time.time() + 10 ** 9))
        common.write_json(common.run_dir("tiny/t01e01", "en") / "upload_main.json",
                          dict(video_id="FULL", publish_at="2030-01-01T13:00:00Z"))
        cuts.cut_dir("tiny", "t01e01").mkdir(parents=True)
        common.write_json(cuts.record_path("tiny", "t01e01"),
                          dict(video_id="CUT", publish_at="2030-01-05T15:30:00Z", seconds=57.0))
        self.patch = mock.patch.object(upload, "http_send", FakeApi())
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.env.stop()
        shutil.rmtree(TMP, ignore_errors=True)

    def test_the_episode_pipeline_never_sees_a_cut(self):
        self.assertEqual(upload.used_slots("main"), {"2030-01-01T13:00:00Z"})
        self.assertEqual(upload.upload_record("tiny", "t01e01", "en", "main")["video_id"], "FULL")
        self.assertEqual(analytics.videos_of("tiny", "en", "main"), {"FULL": "t01e01"})

    def test_title_and_description_point_to_the_full_episode(self):
        ep = common.load_episode("tiny", "t01e01")
        self.assertTrue(cuts.title(ep).endswith(" (1 min)"))
        self.assertTrue(cuts.title(ep).startswith(upload.video_title(ep, "en")))
        self.assertEqual(cuts.describe(ep, "FULL").split("\n")[0], "Full episode: https://www.youtube.com/shorts/FULL")
        self.assertTrue(cuts.body(ep, "FULL", "2030-01-05T15:30:00Z")["status"]["containsSyntheticMedia"])

    def test_report_row_views_age_and_the_same_first_days(self):
        lines = cuts.report_lines("tiny", today=datetime.date(2030, 1, 10),
                                  now=datetime.datetime(2030, 1, 7, 15, 30, tzinfo=upload.UTC))
        row = [l for l in lines if l.startswith("| t01e01")][0]
        # cut public 48 h, 7 views; full episode 146 h, 40 views; Analytics up to 1-7: cut days 1-5..1-7 (3 x 3),
        # the full episode's first 3 days (3 x 10)
        self.assertEqual(row, "| t01e01 (57 s) | CUT | 48 h | 7 | FULL | 146 h | 40 | 3 day(s): 9 / 30 |")

    def test_report_before_the_cut_is_public_and_without_cuts(self):
        lines = cuts.report_lines("tiny", today=datetime.date(2030, 1, 4),
                                  now=datetime.datetime(2030, 1, 4, 15, 30, tzinfo=upload.UTC))
        self.assertIn("| t01e01 (57 s) | CUT | in 24 h | 7 | FULL | 74 h | 40 | - |", lines)
        shutil.rmtree(RUNS / "tiny" / "_cuts")
        self.assertEqual(cuts.report_lines("tiny"), ["- no test cut uploaded"])


if __name__ == "__main__":
    unittest.main()
