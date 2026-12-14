"""Language profiles (scripts/languages.py) and the per-language text helpers of common.py: upper case and word
normalisation per language, the caption font has every letter, and a missing translation fails with a clear error.
Run with .venv-tts (inflect spells English digits, fontTools reads the font)."""
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import common  # noqa: E402
import languages  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "series"


class Upper(unittest.TestCase):
    def test_turkish_dotted_and_dotless_i(self):
        self.assertEqual(languages.upper("istanbul ırmak", "tr"), "İSTANBUL IRMAK")
        self.assertEqual(languages.upper("Işık şimdi çiçek", "tr"), "IŞIK ŞİMDİ ÇİÇEK")
        self.assertEqual(languages.upper("Öteki Kız", "tr"), "ÖTEKİ KIZ")

    def test_english_as_before(self):
        self.assertEqual(languages.upper("Mrs. Hale, it's time", "en"), "MRS. HALE, IT'S TIME")


class NormWords(unittest.TestCase):
    def test_english_unchanged(self):
        """Outputs of the English-only normalisation before languages existed (stage_tts.norm_words, 2026-12-06)."""
        cases = {
            "In forty minutes, I was supposed to become Mrs. Adrian Hale.":
                ["in", "forty", "minutes", "i", "was", "supposed", "to", "become", "missus", "adrian", "hale"],
            "Inside was a photograph. My fiancé, in a hospital corridor, holding a newborn.":
                ["inside", "was", "a", "photograph", "my", "fiance", "in", "a", "hospital", "corridor", "holding",
                 "a", "newborn"],
            "It's 1925 - the ‘OK’ year, isn’t it?":
                ["it's", "one", "thousand", "nine", "hundred", "twenty", "five", "the", "okay", "year", "isn't", "it"],
            "Twenty-one Café ﬁles: 3,400 ½":
                ["twenty", "one", "cafe", "files", "three", "four", "hundred", "one", "two"],
        }
        for text, words in cases.items():
            self.assertEqual(languages.norm_words(text, "en"), words, text)

    def test_turkish_keeps_its_letters(self):
        self.assertEqual(languages.norm_words("İstanbul'da Işık, ırmağa baktı!", "tr"),
                         ["istanbulda", "ışık", "ırmağa", "baktı"])
        self.assertEqual(languages.norm_words("ÇİÇEK ÖĞÜŞ", "tr"), ["çiçek", "öğüş"])
        self.assertEqual(languages.norm_words("Kâğıt, hâlâ — Hale'in karısı.", "tr"), ["kağıt", "hala", "halein", "karısı"])

    def test_turkish_suffix_split_by_the_recogniser(self):
        self.assertEqual(languages.norm_words("Adrian 'ı gül bahçesinde buldum.", "tr"),
                         languages.norm_words("Adrian'ı gül bahçesinde buldum.", "tr"))
        self.assertEqual(languages.norm_words("Adrian Hale 'in karısı", "tr"), ["adrian", "halein", "karısı"])

    def test_turkish_digits_spelled(self):
        self.assertEqual(languages.norm_words("40 dakika", "tr"), ["kırk", "dakika"])
        self.assertEqual(languages.norm_words("1925", "tr"), ["bin", "dokuz", "yüz", "yirmi", "beş"])
        self.assertEqual(languages.norm_words("2000000", "tr"), ["iki", "milyon"])
        self.assertEqual(languages.norm_words("0 100 3016", "tr"), ["sıfır", "yüz", "üç", "bin", "on", "altı"])


class Profiles(unittest.TestCase):
    def test_every_language_has_every_key(self):
        keys = set(languages.PROFILES["en"])
        for lang, prof in languages.PROFILES.items():
            self.assertEqual(set(prof), keys, lang)
        self.assertEqual(languages.profile("tr")["whisper"], "tr")
        self.assertFalse(languages.profile("tr")["rtl"])
        with self.assertRaisesRegex(ValueError, "xx"):
            languages.profile("xx")

    def test_caption_font_has_every_letter(self):
        from fontTools.ttLib import TTFont
        for lang, prof in languages.PROFILES.items():
            cmap = TTFont(str(languages.font_path(lang))).getBestCmap()
            letters = prof["letters"] + languages.upper(prof["letters"], lang)
            missing = [c for c in letters if ord(c) not in cmap]
            self.assertEqual(missing, [], "%s: %s lacks %s" % (lang, prof["font"], missing))
        self.assertTrue(set("ÇĞİÖŞÜçğıöşü") <= set(languages.PROFILES["tr"]["letters"] +
                                                    languages.upper(languages.PROFILES["tr"]["letters"], "tr")))

    def test_labels(self):
        self.assertEqual(languages.profile("en")["episode"], "EPISODE")
        self.assertEqual(languages.profile("tr")["episode"], "BÖLÜM")
        self.assertEqual(languages.profile("tr")["next_episode"], "SONRAKİ BÖLÜM")


class TextFor(unittest.TestCase):
    def setUp(self):
        self.env = mock.patch.dict(os.environ, {"AIDIZI_SERIES": str(FIXTURES)})
        self.env.start()
        self.ep = common.load_episode("tiny", "t01e01")

    def tearDown(self):
        self.env.stop()

    def test_main_language_and_translation(self):
        beat = self.ep["beats"][0]
        self.assertEqual(common.text_for(self.ep, beat, "en"), "The lab was quiet.")
        self.assertEqual(common.text_for(self.ep, beat, "tr"), "Laboratuvar sessizdi.")
        self.assertEqual(common.field_for(self.ep, "title", "en"), "First Fixture")
        self.assertEqual(common.field_for(self.ep, "title", "tr"), "İlk Fikstür")
        self.assertEqual(common.field_for(self.ep, "series", "tr"), "Minik Fikstür")

    def test_missing_text_names_episode_beat_and_language(self):
        beat = dict(self.ep["beats"][1], text_i18n={})
        with self.assertRaises(ValueError) as cm:
            common.text_for(self.ep, beat, "tr")
        for part in ("tiny/t01e01", "b02", "tr"):
            self.assertIn(part, str(cm.exception))

    def test_missing_field_names_episode_key_and_language(self):
        ep = dict(self.ep, next_title_i18n={})
        with self.assertRaises(ValueError) as cm:
            common.field_for(ep, "next_title", "tr")
        for part in ("tiny/t01e01", "next_title", "tr"):
            self.assertIn(part, str(cm.exception))

    def test_episode_languages(self):
        self.assertEqual(common.episode_languages(self.ep), ["en", "tr"])
        self.assertEqual(common.episode_languages(self.ep, "tr"), ["tr"])
        self.assertEqual(common.episode_languages(self.ep, "tr,en"), ["en", "tr"])
        with self.assertRaisesRegex(ValueError, "ar"):
            common.episode_languages(self.ep, "ar")

    def test_language_paths(self):
        self.assertEqual(common.run_path("tiny/t01e01", "tr", "tts"), common.runs_root() / "tiny" / "t01e01" / "tr" / "tts")
        self.assertFalse(common.run_path("tiny/t01e01", "tr").exists())


if __name__ == "__main__":
    unittest.main()
