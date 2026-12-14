"""Language profiles: everything the pipeline does differently per language, in one table (docs/multilang.md).
No third-party packages at import time, both venvs import this; English digits are spelled by inflect, which only
the speech venv has."""
import re
import unicodedata
from pathlib import Path

FONTS = Path("C:/Windows/Fonts")
PROFILES = {
    "en": dict(
        whisper="en", letters="abcdefghijklmnopqrstuvwxyz", lower_map={}, upper_map={}, join_apostrophes=False,
        spelling={"mrs": "missus", "fiancee": "fiance", "ok": "okay"},
        font="Segoe UI Black", font_file="seguibl.ttf", rtl=False, pace=(1.3, 4.3),
        episode="EPISODE", next_episode="NEXT EPISODE", title="{hook} | {prefix} Ep. {number}",
        previous="Previous episode", next="Next episode", soon="coming soon", playlist="Season playlist",
        week_title="{prefix} | Week {week}: Episodes {first}–{last} (Full Story)",
        week_blurb="Every episode of week {week} in one video: episodes {first} to {last}.",
        week_cover="WEEK {week}", week_cover_sub="EPISODES {first}–{last}", chapter="Ep. {number}: {title}",
        week_playlist="Episode by episode", week_link="Watch all of week {week} in one video"),
    "tr": dict(
        whisper="tr", letters="abcçdefgğhıijklmnoöprsştuüvyzqwx", lower_map={"İ": "i", "I": "ı"},
        upper_map={"i": "İ", "ı": "I"}, join_apostrophes=True, spelling={},
        font="Segoe UI Black", font_file="seguibl.ttf", rtl=False, pace=(1.3, 4.3),
        episode="BÖLÜM", next_episode="SONRAKİ BÖLÜM", title="{hook} | {series} Bölüm {number}",
        previous="Önceki bölüm", next="Sonraki bölüm", soon="yakında", playlist="Sezonun oynatma listesi",
        week_title="{series} | {week}. Hafta: Bölüm {first}–{last} (Tamamı)",
        week_blurb="{week}. haftanın bütün bölümleri tek videoda: bölüm {first}–{last}.",
        week_cover="{week}. HAFTA", week_cover_sub="BÖLÜM {first}–{last}", chapter="Bölüm {number}: {title}",
        week_playlist="Bölüm bölüm izlemek için", week_link="{week}. haftanın tamamını tek videoda izle"),
}
_TR_ONES = "sıfır bir iki üç dört beş altı yedi sekiz dokuz".split()
_TR_TENS = " on yirmi otuz kırk elli altmış yetmiş seksen doksan".split(" ")
_INFLECT = []


def profile(lang):
    if lang not in PROFILES:
        raise ValueError("no language profile for %r (scripts/languages.py knows %s)" % (lang, ", ".join(PROFILES)))
    return PROFILES[lang]


def font_path(lang):
    return FONTS / profile(lang)["font_file"]


def upper(text, lang):
    """Upper case by the language's rules (Turkish: i to İ and ı to I)."""
    for a, b in profile(lang)["upper_map"].items():
        text = text.replace(a, b)
    return text.upper()


def spell_number(digits, lang):
    if lang == "tr":
        return _tr_number(int(digits))
    if not _INFLECT:
        import inflect
        _INFLECT.append(inflect.engine())
    return _INFLECT[0].number_to_words(digits, andword="").replace("-", " ").replace(",", "").split()


def _tr_number(n):
    if n == 0:
        return ["sıfır"]
    words = []
    for value, name in ((10 ** 6, "milyon"), (1000, "bin"), (100, "yüz")):
        q, n = divmod(n, value)
        if q:
            words += ([] if q == 1 and value < 10 ** 6 else _tr_number(q)) + [name]
    if n >= 10:
        words.append(_TR_TENS[n // 10])
        n %= 10
    return words + ([_TR_ONES[n]] if n else [])


def norm_words(text, lang):
    """Lowercase words without punctuation, the language's own letters kept and other accents dropped, digits
    spelled out: the form a script and a transcription are compared in."""
    p = profile(lang)
    for a, b in p["lower_map"].items():
        text = text.replace(a, b)
    text = unicodedata.normalize("NFC", text.lower())
    text = "".join(c if c in p["letters"] else
                   "".join(d for d in unicodedata.normalize("NFKD", c) if not unicodedata.combining(d)) for c in text)
    text = text.replace("’", "'").replace("-", " ")
    text = re.sub(r"[^%s0-9' ]+" % p["letters"], " ", text)
    if p["join_apostrophes"]:
        text = re.sub(r"(\w) +'(\w)", r"\1'\2", text)
    words = []
    for tok in text.split():
        tok = tok.strip("'")
        if p["join_apostrophes"]:
            tok = tok.replace("'", "")
        if not tok:
            continue
        if tok.isdigit():
            words.extend(spell_number(tok, lang))
        else:
            words.append(p["spelling"].get(tok, tok))
    return words
