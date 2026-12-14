"""One-time move of a series' language-dependent outputs into language folders (docs/multilang.md):
runs/<series>/<ep>/{tts, voice.wav, timeline.json, fit, render, check} -> runs/<series>/<ep>/<lang>/,
runs/<series>/<ep>/upload.json -> runs/<series>/<ep>/<lang>/upload_main.json, and the voice clips
runs/<series>/voices/*.* -> runs/<series>/voices/<lang>/. <lang> is the series' first language.
Only moves: nothing is deleted or overwritten. What has moved already is skipped, so a second run changes nothing; a
source whose destination exists too is a clash, reported and left as it is (exit code 1). Stills, clips, music,
timings.json and trial renders (render_<tag>) stay where they are. No third-party packages.

Usage: python scripts/migrate_lang_dirs.py <series> [--dry-run]
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from common import list_episodes, load_series, log, runs_root  # noqa: E402

PER_EPISODE = {"tts": "tts", "voice.wav": "voice.wav", "timeline.json": "timeline.json", "fit": "fit",
               "render": "render", "check": "check", "upload.json": "upload_main.json"}


def planned_moves(slug, lang):
    """(source, destination) for everything still in the one-language layout."""
    root = runs_root() / slug
    moves = [(root / ep / old, root / ep / lang / new) for ep in list_episodes(slug) for old, new in PER_EPISODE.items()]
    voices = root / "voices"
    if voices.exists():
        moves += [(p, voices / lang / p.name) for p in sorted(voices.iterdir()) if p.is_file()]
    return [(src, dst) for src, dst in moves if src.exists()]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("series")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    lang = load_series(args.series)["languages"][0]
    moves = planned_moves(args.series, lang)
    if not moves:
        log("%s: nothing to move" % args.series)
        return 0
    clashes = 0
    for src, dst in moves:
        if dst.exists():
            clashes += 1
            log("CLASH, left as it is: %s and %s both exist" % (src, dst))
            continue
        log("%s %s -> %s" % ("would move" if args.dry_run else "move", src, dst))
        if not args.dry_run:
            dst.parent.mkdir(parents=True, exist_ok=True)
            src.rename(dst)
    return 1 if clashes else 0


if __name__ == "__main__":
    sys.exit(main())
