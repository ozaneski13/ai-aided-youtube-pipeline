"""How a spoken line is cut into on-screen caption chunks: one rule for the timeline's captions and the opening's
(ruling 64). No dependencies beyond the language table, so every environment can import it."""
from languages import upper

CAPTION_WORDS = 4
CAPTION_CHARS = 18
CLAUSE_END = ".,?!:;”\""
TITLES = {"mr.", "mrs.", "ms.", "dr."}


def caption_chunks(tokens):
    """Group the words of a line into short on-screen chunks, breaking at punctuation."""
    out, cur = [], []
    for tok in tokens:
        cur.append(tok)
        if tok["t"].lower() in TITLES:
            continue
        width = len(" ".join(t["t"] for t in cur))
        if len(cur) >= CAPTION_WORDS or width >= CAPTION_CHARS or (tok["t"][-1] in CLAUSE_END and len(cur) >= 2):
            out.append(cur)
            cur = []
    if cur:
        if out and len(cur) == 1 and len(out[-1]) < CAPTION_WORDS:
            out[-1].extend(cur)
        else:
            out.append(cur)
    return out


def caption_text(chunk, lang):
    text = upper(" ".join(t["t"] for t in chunk), lang)
    for ch in ".,:;“”\"":
        text = text.replace(ch, "")
    return text.strip()
