"""Length safety of the timeline: over the limit, the pauses shrink first, then speech is sped up by at most 8 %; past
that the episode fails. Pure layout arithmetic, no audio. Run with .venv-tts."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import stage_timeline as st  # noqa: E402


def episode(n, seconds_each):
    beats = [dict(id="b%02d" % (i + 1), speaker="kim", kind="dialogue", shots=[dict(id="b%02da" % (i + 1), move="hold")])
             for i in range(n)]
    lines = {b["id"]: dict(duration=seconds_each, tokens=[dict(t="word", start=0.0, end=seconds_each)]) for b in beats}
    return dict(beats=beats, end_card_seconds=2.6), lines


def natural(n, d):
    return st.LEAD_IN + (n - 1) * st.SPEECH_OFFSET + n * (d + st.PAD_AFTER) + 2.6


class Fit(unittest.TestCase):
    def test_under_the_limit_is_untouched(self):
        ep, lines = episode(20, 6.0)
        pad, speed, beats, shots, spoken, frames = st.fit_timeline(ep, lines)
        self.assertEqual((pad, speed), (st.PAD_AFTER, 1.0))
        self.assertAlmostEqual(frames / st.FPS, natural(20, 6.0), delta=0.05)

    def test_slightly_over_shrinks_the_pauses_only(self):
        ep, lines = episode(24, 6.75)         # natural length about 178.6 s
        self.assertGreater(natural(24, 6.75), st.MAX_SECONDS)
        pad, speed, beats, shots, spoken, frames = st.fit_timeline(ep, lines)
        self.assertLess(pad, st.PAD_AFTER)
        self.assertGreaterEqual(pad, st.MIN_PAD)
        self.assertEqual(speed, 1.0)
        self.assertLessEqual(frames / st.FPS, st.MAX_SECONDS)

    def test_more_over_speeds_speech_within_eight_percent(self):
        ep, lines = episode(24, 7.0)          # about 184.6 s, 177.4 s with the shortest pauses
        pad, speed, beats, shots, spoken, frames = st.fit_timeline(ep, lines)
        self.assertEqual(pad, st.MIN_PAD)
        self.assertGreater(speed, 1.0)
        self.assertLessEqual(speed, st.MAX_SPEEDUP)
        self.assertLessEqual(frames / st.FPS, st.MAX_SECONDS)
        first = spoken[0][2][0]
        self.assertAlmostEqual(first["end"], 7.0 / speed, places=3)
        self.assertAlmostEqual(beats[0]["speech_end"] - beats[0]["speech_start"], 7.0 / speed, places=2)

    def test_far_over_fails(self):
        ep, lines = episode(24, 8.5)
        with self.assertRaises(SystemExit):
            st.fit_timeline(ep, lines)


class Pauses(unittest.TestCase):
    """Turkish: a fixed pause after every line sounds flat. With `pauses`, the pause after a line
    depends on what follows: the same speaker, another speaker, or another place."""
    PAUSES = dict(same_speaker=0.3, new_speaker=0.6, new_place=0.9)

    def test_pause_depends_on_the_next_line(self):
        ep, lines = episode(4, 3.0)
        for b, (who, loc) in zip(ep["beats"], [("kim", "lab"), ("kim", "lab"), ("lee", "lab"), ("lee", "hall")]):
            b.update(speaker=who, loc=loc)
        pad, speed, beats, shots, spoken, frames = st.fit_timeline(ep, lines, self.PAUSES)
        gaps = [round(b["end"] - b["speech_end"], 3) for b in beats]
        self.assertEqual(gaps[:3], [0.3, 0.6, 0.9])
        self.assertAlmostEqual(gaps[3], st.PAD_AFTER + 2.6, places=3)

    def test_over_the_limit_falls_back_to_one_shrunk_pause(self):
        ep, lines = episode(24, 6.75)
        for b in ep["beats"]:
            b["loc"] = b["id"]
        pad, speed, beats, shots, spoken, frames = st.fit_timeline(ep, lines, self.PAUSES)
        self.assertLess(pad, st.PAD_AFTER)
        self.assertEqual(len({round(b["end"] - b["speech_end"], 3) for b in beats[:-1]}), 1)
        self.assertLessEqual(frames / st.FPS, st.MAX_SECONDS)


if __name__ == "__main__":
    unittest.main()
