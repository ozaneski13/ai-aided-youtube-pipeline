"""YouTube Analytics section of the morning report (ruling 62) against a fake API: the queries sent, the latest
processed day, the per-video table, the live counter, and "not configured" with no analytics sign-in. Also the
separate analytics sign-in of youtube_auth.py. Nothing leaves the machine. Run with .venv-comfy."""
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
import upload  # noqa: E402
import youtube_auth  # noqa: E402
from test_fixture_series import FIXTURES  # noqa: E402

TMP = common.ROOT / ".cache" / "test_tmp" / "analytics"
SERIES, RUNS, SECRETS = TMP / "series", TMP / "runs", TMP / "secrets"
TODAY = datetime.date(2030, 1, 10)


class FakeAnalytics:
    def __init__(self, processed_until=datetime.date(2030, 1, 7)):
        self.queries, self.tokens_used, self.processed_until = [], [], processed_until

    def __call__(self, method, url, headers, data=None, timeout=600):
        if url.startswith(upload.TOKEN_URI):
            return 200, {}, json.dumps(dict(access_token="fresh", expires_in=3600)).encode()
        self.tokens_used.append(headers["Authorization"])
        q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(url).query).items()}
        if url.startswith(upload.API + "/videos"):
            items = [dict(id=v, statistics=dict(viewCount="5%d" % i)) for i, v in enumerate(q["id"].split(","))]
            return 200, {}, json.dumps(dict(items=items)).encode()
        assert url.startswith(analytics.REPORTS), url
        self.queries.append(q)
        end = min(datetime.date.fromisoformat(q["endDate"]), self.processed_until)
        if q["dimensions"] == "day":
            heads = ["day"] + analytics.DAY_METRICS
            days = [datetime.date.fromisoformat(q["startDate"]) + datetime.timedelta(days=i) for i in range(20)]
            rows = [[d.isoformat(), 100, 80, 50.0, 3, 1] for d in days if d <= end]
        else:
            heads = ["video"] + analytics.METRICS
            span = (end - datetime.date.fromisoformat(q["startDate"])).days + 1
            rows = [["V1", 40 * span, 30 * span, 60.5, 75.2, 61.0, 2, 0], ["OTHER", 5, 4, 1.0, 10.0, 20.0, 0, 0]]
        return 200, {}, json.dumps(dict(columnHeaders=[dict(name=h) for h in heads], rows=rows)).encode()


class Analytics(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(TMP, ignore_errors=True)
        shutil.copytree(FIXTURES / "tiny", SERIES / "tiny")
        for d in (RUNS, SECRETS):
            d.mkdir(parents=True)
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(SERIES), "AIDIZI_RUNS": str(RUNS),
                                                "AIDIZI_SECRETS": str(SECRETS)})
        self.env.start()
        common.write_json(SECRETS / "client_secret.json", dict(installed=dict(client_id="i", client_secret="s")))
        common.write_json(common.run_dir("tiny/t01e01", "en") / "upload_main.json", dict(video_id="V1"))
        self.fake = FakeAnalytics()
        self.patch = mock.patch.object(upload, "http_send", self.fake)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        self.env.stop()
        shutil.rmtree(TMP, ignore_errors=True)

    def sign_in(self, *names):
        for name in names:
            common.write_json(SECRETS / name, dict(access_token="tok-" + name, refresh_token="r", expires_at=time.time() + 10 ** 9))

    def test_not_configured_without_the_analytics_sign_in(self):
        self.sign_in("token_main.json")
        lines = analytics.report_lines("tiny", today=TODAY)
        self.assertIn("- en (channel main): not configured: no analytics sign-in (run scripts/youtube_auth.py main "
                      "--analytics)", lines)
        self.assertEqual(self.fake.queries, [])

    def test_latest_processed_day_and_seven_days_per_video(self):
        self.sign_in("token_main.json", "token_main_analytics.json", "token_tr_analytics.json")
        text = "\n".join(analytics.report_lines("tiny", today=TODAY))
        self.assertIn("yesterday (2030-01-09) is not processed yet (YouTube is 48-72 h late); latest day with data: 2030-01-07", text)
        self.assertIn("- channel main on 2030-01-07: 100 views, 80 engaged, 50 min watched, subscribers +2", text)
        self.assertIn("| t01e01 | V1 | 40 views, 30 engaged, 60 min watched, avg 75 s (61%), subscribers +2 | 50 |", text)
        self.assertIn("en, 7 days 2030-01-01 to 2030-01-07:", text)
        self.assertIn("| t01e01 | V1 | 280 views, 210 engaged,", text)
        self.assertIn("| 1 other video(s) of the channel | | | |", text)
        self.assertIn("tr (channel tr): no uploaded video yet", text)
        self.assertTrue(text.endswith(analytics.NOT_IN_API))
        video = [q for q in self.fake.queries if q["dimensions"] == "video"][0]
        self.assertEqual((video["ids"], video["sort"], video["maxResults"]), ("channel==MINE", "-views", "200"))
        self.assertEqual(video["metrics"].split(","), analytics.METRICS)
        self.assertIn("Bearer tok-token_main_analytics.json", self.fake.tokens_used)  # analytics asked with its own token
        self.assertIn("Bearer tok-token_main.json", self.fake.tokens_used)  # the live counter with the upload token

    def test_nothing_processed_yet(self):
        self.fake.processed_until = datetime.date(2029, 1, 1)
        self.sign_in("token_main_analytics.json")
        self.assertIn("- en (channel main): YouTube has no processed data for the last 10 days yet",
                      analytics.report_lines("tiny", today=TODAY))

    def test_a_failure_becomes_a_line(self):
        self.sign_in("token_main_analytics.json")
        with mock.patch.object(upload, "http_send", lambda *a, **k: (403, {}, b'{"error": {"errors": [{"reason": "forbidden"}]}}')):
            lines = analytics.report_lines("tiny", today=TODAY)
        self.assertTrue(any(l.startswith("- en (channel main): not available: GET ") and "HTTP 403" in l for l in lines), lines)

    def test_analytics_sign_in_is_separate_from_the_upload_one(self):
        scopes, path = youtube_auth.sign_in_for("main", True)
        self.assertEqual((scopes, path.name), (["https://www.googleapis.com/auth/yt-analytics.readonly"], "token_main_analytics.json"))
        scopes, path = youtube_auth.sign_in_for("main", False)
        self.assertEqual((scopes, path.name), (upload.SCOPES, "token_main.json"))


if __name__ == "__main__":
    unittest.main()
