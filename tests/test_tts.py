"""F4a: a spoken line is redone when its text or speaker changed. Speech per language: outputs under <lang>/, a
second language's reference voice is cloned from the first language's, the recogniser hears the line's language.
Run with .venv-tts."""
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import stage_tts  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"
RUNS = common.ROOT / ".cache" / "test_tmp" / "tts_runs"
BEAT = {"id": "b01", "speaker": "clara", "text": "In forty minutes, I was supposed to become Mrs. Adrian Hale.",
        "tts_text": "In forty minutes, I was supposed to become Missus Adrian Hale."}


class LineDone(unittest.TestCase):
    def record(self, **kw):
        return dict({"id": "b01", "speaker": "clara", "text": BEAT["text"], "seed": 1}, **kw)

    def test_same_text_done(self):
        self.assertTrue(stage_tts.line_done(self.record(), BEAT, BEAT["text"]))

    def test_no_record(self):
        self.assertFalse(stage_tts.line_done(None, BEAT, BEAT["text"]))

    def test_edited_text(self):
        self.assertFalse(stage_tts.line_done(self.record(text="In thirty minutes, I was supposed to become Mrs. Adrian Hale."),
                                             BEAT, BEAT["text"]))

    def test_other_speaker(self):
        self.assertFalse(stage_tts.line_done(self.record(speaker="nora"), BEAT, BEAT["text"]))

    @unittest.skipUnless(common.run_path("vows/s01e01", "en", "tts").exists(), "runs/vows not moved into en/ yet")
    def test_real_lines_all_done(self):
        """Read-only: no English line of the finished episode would be spoken again."""
        ep = common.load_episode("vows", "s01e01")
        tts = common.run_path(ep["key"], "en", "tts")
        redo = [b["id"] for b in ep["beats"]
                if not stage_tts.line_done(common.read_json(tts / (b["id"] + ".json")), b, common.text_for(ep, b, "en"))]
        self.assertEqual(redo, [])


class FakeVoice:
    """Speaker and recogniser in one: it 'hears' exactly what it last said, at 2.5 words per second."""
    sr = 24000

    def __init__(self):
        self.said, self.heard, self.last = [], [], ""

    def say(self, text, seed, ref=None, ref_text=None):
        self.said.append(dict(text=text, ref=ref, ref_text=ref_text))
        self.last = text[text.index(")") + 1:] if text.startswith("(") else text
        return np.full(int(self.sr * len(self.last.split()) / 2.5), 0.1, dtype=np.float32)

    def hear(self, wav, sr, lang):
        self.heard.append((self.last, lang))
        return [(w, 0.4 * i, 0.4 * i + 0.3) for i, w in enumerate(self.last.split())]


class SpeechPerLanguage(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(RUNS, ignore_errors=True)
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(FIXTURES), "AIDIZI_RUNS": str(RUNS)})
        self.env.start()
        self.fake = FakeVoice()
        self.models = mock.patch.object(stage_tts, "load_models", lambda key: (self.fake, self.fake))
        self.models.start()
        self.ep = common.load_episode("tiny", "t01e01")

    def tearDown(self):
        self.models.stop()
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def test_second_language_clones_the_first_languages_voice(self):
        self.assertEqual(stage_tts.make(self.ep, ["tr"]), 0)
        en_voice, tr_voice = RUNS / "tiny" / "voices" / "en", RUNS / "tiny" / "voices" / "tr"
        self.assertTrue((en_voice / "kim.wav").exists())
        self.assertEqual(common.read_json(tr_voice / "kim.json")["text"], "Bu yalnızca bir fikstür.")
        said = {s["text"]: s for s in self.fake.said}
        self.assertIsNone(said["(A test voice)This is only a fixture."]["ref"])
        self.assertEqual(said["Bu yalnızca bir fikstür."]["ref"], en_voice / "kim.wav")
        self.assertEqual(said["Bu yalnızca bir fikstür."]["ref_text"], "This is only a fixture.")
        self.assertEqual(said["Laboratuvar sessizdi."]["ref"], tr_voice / "kim.wav")
        self.assertEqual(said["Laboratuvar sessizdi."]["ref_text"], "Bu yalnızca bir fikstür.")
        self.assertIn(("Laboratuvar sessizdi.", "tr"), self.fake.heard)
        self.assertIn(("This is only a fixture.", "en"), self.fake.heard)
        line = common.read_json(RUNS / "tiny" / "t01e01" / "tr" / "tts" / "b01.json")
        self.assertEqual(line["text"], "Laboratuvar sessizdi.")
        self.assertEqual([t["t"] for t in line["tokens"]], ["Laboratuvar", "sessizdi."])
        self.assertFalse((RUNS / "tiny" / "t01e01" / "en").exists())
        self.assertFalse((RUNS / "tiny" / "t01e01" / "tts").exists())
        stages = [r["stage"] for r in common.read_json(RUNS / "tiny" / "t01e01" / "tr" / "timings.json")]
        self.assertEqual(stages, ["tts.voices", "tts.lines"])

    def test_second_run_speaks_nothing(self):
        stage_tts.make(self.ep, ["en", "tr"])
        self.fake.said.clear()
        self.assertEqual(stage_tts.make(self.ep, ["en", "tr"]), 0)
        self.assertEqual(self.fake.said, [])
        self.assertTrue((RUNS / "tiny" / "t01e01" / "en" / "tts" / "b02.wav").exists())

    def test_missing_translation_fails_before_speaking(self):
        ep = dict(self.ep, beats=[dict(self.ep["beats"][0], text_i18n={})])
        with self.assertRaisesRegex(ValueError, "b01"):
            stage_tts.make(ep, ["tr"])
        self.assertEqual(self.fake.said, [])


class TurkishSpeech(unittest.TestCase):
    """The Turkish voice sounded foreign. Per language in the series file (speech_i18n): names spoken
    in a Turkish spelling (captions keep the name), and a voice designed in that language instead of cloned from the
    first language's."""

    def setUp(self):
        shutil.rmtree(RUNS, ignore_errors=True)
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(FIXTURES), "AIDIZI_RUNS": str(RUNS)})
        self.env.start()
        self.fake = FakeVoice()
        self.models = mock.patch.object(stage_tts, "load_models", lambda key: (self.fake, self.fake))
        self.models.start()
        self.ep = common.load_episode("tiny", "t01e01")

    def tearDown(self):
        self.models.stop()
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def with_speech(self, **tr):
        return dict(self.ep, speech_i18n={"tr": tr})

    def test_names_are_spoken_in_the_language_spelling(self):
        beat = dict(id="b09", speaker="kim", text="x", text_i18n={"tr": "Clara'nın annesi Hales değil, Hale."})
        ep = self.with_speech(spoken_names={"Clara": "Klara", "Hale": "Heyl"})
        self.assertEqual(stage_tts.tts_text_for(ep, beat, "tr"), "Klara'nın annesi Hales değil, Heyl.")
        self.assertEqual(stage_tts.tts_text_for(ep, dict(beat, text="Clara Hale."), "en"), "Clara Hale.")

    def test_designed_voice_is_not_cloned_from_the_first_language(self):
        ep = self.with_speech(voice="design")
        self.assertEqual(stage_tts.make(ep, ["tr"]), 0)
        said = {s["text"]: s for s in self.fake.said}
        self.assertIn("(A test voice)Bu yalnızca bir fikstür.", said)
        self.assertIsNone(said["(A test voice)Bu yalnızca bir fikstür."]["ref"])
        self.assertFalse((RUNS / "tiny" / "voices" / "en").exists())
        self.assertEqual(common.read_json(RUNS / "tiny" / "voices" / "tr" / "kim.json")["mode"], "design")

    def test_switching_to_a_designed_voice_respeaks_that_language_only(self):
        stage_tts.make(self.ep, ["en", "tr"])
        self.fake.said.clear()
        self.assertEqual(stage_tts.make(self.with_speech(voice="design"), ["en", "tr"]), 0)
        said = [s["text"] for s in self.fake.said]
        self.assertEqual(sorted(said), sorted(["(A test voice)Bu yalnızca bir fikstür.",
                                               "(Another test voice)Burada hiçbir şey konuşulmaz.",
                                               "Laboratuvar sessizdi.", "Fazla sessiz."]))
        self.fake.said.clear()
        stage_tts.make(self.with_speech(voice="design"), ["en", "tr"])
        self.assertEqual(self.fake.said, [])

    def test_new_spoken_names_respeak_only_the_lines_they_change(self):
        stage_tts.make(self.ep, ["tr"])
        self.fake.said.clear()
        stage_tts.make(self.with_speech(spoken_names={"Fazla": "Fazlaa"}), ["tr"])
        self.assertEqual([s["text"] for s in self.fake.said], ["Fazlaa sessiz."])
        line = common.read_json(RUNS / "tiny" / "t01e01" / "tr" / "tts" / "b02.json")
        self.assertEqual([t["t"] for t in line["tokens"]], ["Fazla", "sessiz."])


class DeliveryNotes(unittest.TestCase):
    """Turkish voice, option C: where speech_i18n.<lang>.delivery is on, every line of that language
    is cloned from the reference clip alone (the model card's style-controlled cloning) with the beat's note in
    brackets before the text."""

    def setUp(self):
        shutil.rmtree(RUNS, ignore_errors=True)
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(FIXTURES), "AIDIZI_RUNS": str(RUNS)})
        self.env.start()
        self.fake = FakeVoice()
        self.models = mock.patch.object(stage_tts, "load_models", lambda key: (self.fake, self.fake))
        self.models.start()
        ep = common.load_episode("tiny", "t01e01")
        self.ep = dict(ep, beats=[dict(ep["beats"][0], delivery="quiet, tense"), ep["beats"][1]])

    def tearDown(self):
        self.models.stop()
        self.env.stop()
        shutil.rmtree(RUNS, ignore_errors=True)

    def lines_said(self):
        return {s["text"]: s for s in self.fake.said if s["ref"] and "voices" in str(s["ref"])
                and s["text"] in ("(quiet, tense)Laboratuvar sessizdi.", "Fazla sessiz.", "Laboratuvar sessizdi.",
                                  "The lab was quiet.", "Too quiet.", "(quiet, tense)The lab was quiet.")}

    def test_notes_on_in_one_language_only(self):
        ep = dict(self.ep, speech_i18n={"tr": {"delivery": True}})
        stage_tts.make(ep, ["en", "tr"])
        said = self.lines_said()
        self.assertEqual(said["(quiet, tense)Laboratuvar sessizdi."]["ref_text"], None)
        self.assertEqual(said["Fazla sessiz."]["ref_text"], None)
        self.assertIn("The lab was quiet.", said)
        self.assertIsNotNone(said["The lab was quiet."]["ref_text"])
        line = common.read_json(RUNS / "tiny" / "t01e01" / "tr" / "tts" / "b01.json")
        self.assertEqual([t["t"] for t in line["tokens"]], ["Laboratuvar", "sessizdi."])

    def test_turning_notes_on_respeaks_that_language(self):
        stage_tts.make(self.ep, ["en", "tr"])
        self.fake.said.clear()
        stage_tts.make(dict(self.ep, speech_i18n={"tr": {"delivery": True}}), ["en", "tr"])
        self.assertEqual(sorted(s["text"] for s in self.fake.said), ["(quiet, tense)Laboratuvar sessizdi.", "Fazla sessiz."])


class HearsTheWrittenForm(unittest.TestCase):
    """s01e01 tr remake 2026-12-06: the recogniser writes a name it knows in its usual spelling ("Clara" when "Klara"
    was said) and a Turkish suffix as a word of its own ("Adrian 'ı"); neither is a speech error."""
    NAMES = {"Clara": "Klara", "Hale": "Heyl"}

    def test_suffix_joined_and_names_written_as_in_the_captions(self):
        heard = [(" Klara,", 0.0, 0.4), (" Adrian", 0.5, 0.9), (" 'ı", 0.9, 1.0), (" Heyl'in", 1.1, 1.5)]
        self.assertEqual(stage_tts.heard_as_written(heard, self.NAMES, "tr"),
                         [(" Clara,", 0.0, 0.4), (" Adrian'ı", 0.5, 1.0), (" Hale'in", 1.1, 1.5)])
        self.assertEqual(stage_tts.heard_as_written([(" Adrian", 0, 1), (" 's", 1, 2)], {}, "en"),
                         [(" Adrian", 0, 1), (" 's", 1, 2)])

    def test_take_accepted_when_heard_in_the_written_form(self):
        class Fake(FakeVoice):
            def hear(self, wav, sr, lang):
                return [(" Clara,", 0.0, 0.4), (" Adrian", 0.5, 0.9), (" 'ı", 0.9, 1.0), (" buldum.", 1.1, 1.5)]

        fake = Fake()
        take = stage_tts.best_take(fake, fake, "Klara, Adrian'ı buldum.", 1, 0, "tr", target="Clara, Adrian'ı buldum.",
                                   names=self.NAMES)
        self.assertEqual((take["errors"], take["accepted"], take["attempts"]), (0, True, 1))


class RealLines(unittest.TestCase):
    @unittest.skipUnless(common.run_path("vows/s01e01", "en", "tts").exists(), "no real English speech")
    def test_real_english_lines_stay_done(self):
        """Read-only: records written before this change still count as done in English."""
        ep = common.load_episode("vows", "s01e01")
        tts = common.run_path(ep["key"], "en", "tts")
        redo = [b["id"] for b in ep["beats"]
                if not stage_tts.line_done(common.read_json(tts / (b["id"] + ".json")), b, common.text_for(ep, b, "en"),
                                           *stage_tts.line_wants(ep, b, "en"))]
        self.assertEqual(redo, [])


class LoadModelsGate(unittest.TestCase):
    def test_speech_needs_seven_gib_of_vram(self):
        gate = mock.Mock(side_effect=RuntimeError("memory gate: stop here"))
        with mock.patch.object(stage_tts, "memory_gate", gate), mock.patch.object(stage_tts, "_MODELS", []):
            with self.assertRaises(RuntimeError):
                stage_tts.load_models("tiny/s01e01")
        gate.assert_called_once_with(min_vram_gb=7.0)


if __name__ == "__main__":
    unittest.main()
