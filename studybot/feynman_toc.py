"""Parse the saved Feynman Lectures TOC HTML files into an authoritative
(volume, chapter) -> {url, title, sections} map.

The TOC files are at the project root:
- `FLP Vol. I Table of Contents.html`
- `FLP Vol. II Table of Contents.html`
- `FLP Vol. III Table of Contents.html`

The TOC uses JavaScript pseudo-links of the form `href="javascript:Goto(V,N)"`
for chapters and `href="javascript:Goto(V,N,S)"` for sections. The published URL
pattern is `https://www.feynmanlectures.caltech.edu/{ROMAN}_{NN}.html#Ch{N}-S{M}`
with the chapter number zero-padded to 2 digits.
"""
from __future__ import annotations

import html as _html
import re
from pathlib import Path
from urllib.parse import quote_plus

BASE_URL = "https://www.feynmanlectures.caltech.edu"

_VOL_TO_ROMAN = {1: "I", 2: "II", 3: "III"}
_ROMAN_TO_VOL = {v: k for k, v in _VOL_TO_ROMAN.items()}

_REPO_ROOT = Path(__file__).resolve().parent.parent
_TOC_FILES = {
    1: _REPO_ROOT / "FLP Vol. I Table of Contents.html",
    2: _REPO_ROOT / "FLP Vol. II Table of Contents.html",
    3: _REPO_ROOT / "FLP Vol. III Table of Contents.html",
}

# Match a chapter <a>: href="javascript:Goto(V,N)" (exactly two args), then any
# attrs, then <span class="tag">Chapter N.</span>TITLE</a>
_CHAPTER_RE = re.compile(
    r'href="javascript:Goto\((\d+),(\d+)\)"[^>]*>'
    r'\s*<span class="tag">[^<]*</span>'
    r'([^<]+?)</a>',
    re.IGNORECASE,
)
# Match a section <a>: href="javascript:Goto(V,N,S)" then <span class="tag">N-S</span>TITLE</a>
_SECTION_RE = re.compile(
    r'href="javascript:Goto\((\d+),(\d+),(\d+)\)"[^>]*>'
    r'\s*<span class="tag">[^<]*</span>'
    r'([^<]+?)</a>',
    re.IGNORECASE,
)


def _strip(s: str) -> str:
    return _html.unescape(s).replace("\xa0", " ").strip()


def _chapter_url(vol_num: int, ch: int) -> str:
    roman = _VOL_TO_ROMAN[vol_num]
    return f"{BASE_URL}/{roman}_{ch:02d}.html"


def _section_anchor(ch: int, section: int) -> str:
    return f"Ch{ch}-S{section}"


def _parse_one(vol_num: int, html_path: Path) -> dict:
    """Return {ch_num: {title, url, sections: {sec_num: title}}} for one volume."""
    if not html_path.exists():
        return {}
    text = html_path.read_text(encoding="utf-8", errors="replace")

    chapters: dict[int, dict] = {}
    for m in _CHAPTER_RE.finditer(text):
        v, ch, title = int(m.group(1)), int(m.group(2)), _strip(m.group(3))
        if v != vol_num:
            continue
        chapters.setdefault(ch, {"title": title, "url": _chapter_url(vol_num, ch), "sections": {}})

    for m in _SECTION_RE.finditer(text):
        v, ch, sec, title = int(m.group(1)), int(m.group(2)), int(m.group(3)), _strip(m.group(4))
        if v != vol_num:
            continue
        entry = chapters.setdefault(ch, {"title": "", "url": _chapter_url(vol_num, ch), "sections": {}})
        entry["sections"][sec] = title

    return chapters


# Lazy-loaded module-level cache: {1: {ch: {...}}, 2: {...}, 3: {...}}
_TOC_CACHE: dict[int, dict] | None = None


def _load_all() -> dict[int, dict]:
    global _TOC_CACHE
    if _TOC_CACHE is None:
        _TOC_CACHE = {v: _parse_one(v, p) for v, p in _TOC_FILES.items()}
    return _TOC_CACHE


# ------- public API -------


def _normalize_vol(vol) -> int | None:
    """Accept 1/'1'/'I'/'i'/'Vol 1'/'Volume I' etc."""
    if isinstance(vol, int):
        return vol if vol in _VOL_TO_ROMAN else None
    s = str(vol).strip().lower()
    if not s:
        return None
    # try Roman
    if s.upper() in _ROMAN_TO_VOL:
        return _ROMAN_TO_VOL[s.upper()]
    # extract digit
    m = re.search(r"\b([123])\b", s)
    if m:
        return int(m.group(1))
    # roman embedded
    for roman, n in _ROMAN_TO_VOL.items():
        if re.search(rf"\b{roman.lower()}\b", s):
            return n
    return None


def chapter_url(vol, ch: int, section: int | None = None) -> str | None:
    """Build the canonical Feynman chapter URL (with optional section anchor)."""
    v = _normalize_vol(vol)
    if v is None:
        return None
    chapters = _load_all().get(v, {})
    entry = chapters.get(int(ch))
    if not entry:
        # Chapter not in our parsed TOC — still emit the URL by spec; let the
        # site 404 only if it's genuinely a bogus chapter number.
        url = _chapter_url(v, int(ch))
    else:
        url = entry["url"]
    if section is not None:
        url += "#" + _section_anchor(int(ch), int(section))
    return url


def chapter_title(vol, ch: int) -> str | None:
    v = _normalize_vol(vol)
    if v is None:
        return None
    entry = _load_all().get(v, {}).get(int(ch))
    return entry["title"] if entry else None


def all_chapters() -> list[dict]:
    """Flat list of {vol, ch, title, url} for every parsed chapter — feed to audits."""
    out: list[dict] = []
    for v, chs in _load_all().items():
        for ch, entry in sorted(chs.items()):
            out.append({
                "vol": _VOL_TO_ROMAN[v],
                "ch": ch,
                "title": entry["title"],
                "url": entry["url"],
            })
    return out


# --- helpers for parsing existing free-form `feynman_ref` strings ---

_REF_VOL_RE = re.compile(r"vol(?:ume)?\s*([1-3]|i{1,3})", re.IGNORECASE)
_REF_CH_RE = re.compile(r"ch(?:apter|\.)?\s*(\d+)", re.IGNORECASE)


def parse_ref(feynman_ref: str | None) -> tuple[int, int] | None:
    """Pull (vol_num, first_chapter) out of strings like 'Vol 1, Ch 8',
    'Vol 1, Ch 8-9', 'Volume II Chapter 4', 'Vol 2 Ch 4, 14'.

    Returns the FIRST chapter number when the ref names a range or list.
    """
    if not feynman_ref:
        return None
    vol_m = _REF_VOL_RE.search(feynman_ref)
    ch_m = _REF_CH_RE.search(feynman_ref)
    if not vol_m or not ch_m:
        return None
    v = _normalize_vol(vol_m.group(1))
    if v is None:
        return None
    return v, int(ch_m.group(1))


def ref_to_url(feynman_ref: str | None) -> str | None:
    """Convert a free-form ref string directly to a URL, or None if unparseable."""
    parsed = parse_ref(feynman_ref)
    if not parsed:
        return None
    return chapter_url(parsed[0], parsed[1])


def search_fallback_url(topic_title: str) -> str:
    """Google site-search fallback for topics that lack a Feynman mapping."""
    q = quote_plus(f"site:feynmanlectures.caltech.edu {topic_title}")
    return f"https://www.google.com/search?q={q}"
