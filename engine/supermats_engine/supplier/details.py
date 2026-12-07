"""Product details from text: code, name, sheet size, thickness, finish.

The text comes from a product page or from labels read off a catalogue page.
Everything found is a suggestion the user can correct in the panel.
"""

from __future__ import annotations

import re

# Supplier codes: letters and digits in dash-joined groups with at least one
# digit, e.g. M30104, A5-2821, E3-9607-VB, 7803 F.
_CODE = re.compile(r"^(?=.*\d)[A-Z0-9]{1,6}(?:[-/.:][A-Z0-9]{1,6}){0,3}$")
_SIZE = re.compile(
    r"(\d{2,4}(?:[.,]\d+)?)\s*(mm|cm|m)?\s*[x×X*]\s*(\d{2,4}(?:[.,]\d+)?)\s*(mm|cm|m)\b",
)
_THICK = re.compile(
    r"thick(?:ness)?\s*[:\-]?\s*(\d+(?:[.,]\d+)?)\s*mm|(\d+(?:[.,]\d+)?)\s*mm\s*thick", re.I
)
_FINISH = re.compile(r"finish(?:es)?\s*[:\-]\s*([^\n•|;]{2,60})", re.I)
_NOISE = {"NEW", "NEW!", "NEWI", "NEW1", "SCAN TO VIEW", "FULL IMAGES"}

_UNIT_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0}


def is_code(text: str) -> bool:
    return bool(_CODE.match(text.strip().upper().replace(" ", "")))


_LETTER_AS_DIGIT = str.maketrans(
    {"I": "1", "L": "1", "T": "1", "Z": "2", "S": "5", "O": "0", "B": "8", "G": "6", "Q": "0"}
)

_PREFIX_DIGIT = str.maketrans({"I": "1", "L": "1", "T": "1", "Z": "2", "S": "5"})


def tidy_code(text: str) -> str:
    """'e3:960b.vb' -> 'E3-9608-VB'.

    Text readers often mistake a dash for a dot or colon, and digits for
    look-alike letters (1/I/L/T, 2/Z, 5/S, 0/O, 8/B). Groups that are mostly
    digits, and the digit after a leading letter (A1, E3, B2), are corrected;
    letter suffixes such as VB stay as they are.
    """
    code = re.sub(r"[.:]", "-", text.strip().upper().replace(" ", ""))
    groups = code.split("-")
    fixed = []
    for i, g in enumerate(groups):
        digits = sum(c.isdigit() for c in g)
        if i == 0 and len(g) == 2 and g[0].isalpha() and len(groups) > 1:
            # Only letters that look like nothing but a digit here: "AB" or
            # "MM" prefixes are real, "AI", "AL", "AZ" are misread A1, A2.
            g = g[0] + g[1].translate(_PREFIX_DIGIT)
        elif digits and digits * 2 >= len(g) and len(g) >= 3:
            g = g.translate(_LETTER_AS_DIGIT)
        fixed.append(g)
    return "-".join(fixed)


# Words seen in material names, used to put back spaces the text reader
# drops ("NATURALWHITBY") and to fix G read as C ("CREY" -> "GREY").
_WORDS = set(
    """
    natural white whitby grey gray green blue black red yellow orange pink rose deep dark light pale
    navy apple lime canary vibrant oriental spruce turquoise caribbean opal cassis chocolate cocoa
    graphite nickel brown beige cream ivory sand stone marble granite slate concrete cement terrazzo
    oak walnut teak ash maple cherry beech wenga wenge pine birch elm cedar zebra
    palissandro rosewood
    bamboo fineline striped strand sherwood primeval antique virginia mocca mocha
    firwood flower trendy
    almond coimbra classic plank wood grain brush brushed matt matte gloss silk satin metal metallic
    steel silver gold copper bronze mirror linen fabric leather weave pattern premium soft royal
    supreme nature jamaica smoked rustic vintage arctic golden brooklyn austin canadian modern pure
    woodgrain solid colour color classical aesthetic wave authentic sleek native horizontal
    finland coral irmak livia baris nuray amabel cripus
    """.split()
)


def _split_word(word: str, depth: int = 0) -> list[str]:
    low = word.lower()
    if low in _WORDS or len(low) < 6 or depth > 3:
        return [word]
    best = None
    for i in range(3, len(low) - 2):
        head, tail = low[:i], low[i:]
        if head in _WORDS or tail in _WORDS:
            if head in _WORDS:
                parts = [word[:i], *_split_word(word[i:], depth + 1)]
            else:
                parts = [*_split_word(word[:i], depth + 1), word[i:]]
            known = sum(len(p) for p in parts if p.lower() in _WORDS)
            if best is None or known > best[0]:
                best = (known, parts)
    return best[1] if best else [word]


def _fix_word(word: str) -> str:
    low = word.lower()
    if low not in _WORDS and low[:1] == "c" and "g" + low[1:] in _WORDS:
        return ("G" if word[0].isupper() else "g") + word[1:]
    return word


def tidy_name(text: str) -> str:
    """'BAMBOOSTRIPED' -> 'Bamboo Striped'; mixed case is left alone."""
    text = re.sub(r"\s+", " ", text).strip(" -·•|")
    if not text.isupper():
        return text
    words = [_fix_word(p) for w in text.split(" ") for p in _split_word(_fix_word(w))]
    return " ".join(words).title()


def sizes_mm(text: str) -> list[tuple[float, float]]:
    """Sheet or tile sizes such as '2440mm x 1220mm' or '60 x 60 cm', in mm."""
    found = []
    for a, unit_a, b, unit_b in _SIZE.findall(text):
        scale = _UNIT_MM[(unit_b or unit_a).lower()]
        w = float(a.replace(",", ".")) * _UNIT_MM.get((unit_a or unit_b).lower(), scale)
        h = float(b.replace(",", ".")) * scale
        if 20 <= w <= 6000 and 20 <= h <= 6000 and (w, h) not in found:
            found.append((w, h))
    return found


def thickness_mm(text: str) -> float | None:
    m = _THICK.search(text)
    if not m:
        return None
    return float((m.group(1) or m.group(2)).replace(",", "."))


def finish(text: str) -> str | None:
    m = _FINISH.search(text)
    return m.group(1).strip() if m else None


def width_for_image(image_size: tuple[int, int], sheets: list[tuple[float, float]]) -> float | None:
    """The real width of a picture that shows a whole sheet or tile.

    A sheet listed as 2440 x 1220 mm and a 1220 x 2440 px picture have the
    same shape, so the picture's width is the sheet's 1220 mm side. Pictures
    whose shape matches none of the sizes (a close-up, a room scene) get None.
    """
    w, h = image_size
    if not w or not h:
        return None
    aspect = w / h
    for a, b in sheets:
        for sw, sh in ((a, b), (b, a)):
            if abs(aspect - sw / sh) / (sw / sh) < 0.04:
                return sw
    return None


def label_from_lines(lines: list[str]) -> dict:
    """Code and name from the text printed under a swatch."""
    code = None
    name_parts = []
    for raw in lines:
        text = raw.strip()
        if not text or text.upper() in _NOISE:
            continue
        if code is None and is_code(text):
            code = tidy_code(text)
        else:
            name_parts.append(text)
    name = tidy_name(" ".join(name_parts))
    return {"code": code, "name": name or None}


def title_for(code: str | None, name: str | None) -> str:
    return " ".join(p for p in (code, name) if p) or "Supplier material"
