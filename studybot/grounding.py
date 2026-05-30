"""Ground Learn-tab lessons in the user's own textbook PDFs.

Pipeline (see [[project_llamaparse_grounding]]):
  1. find books    — match a topic's chapter-refs to the user's UPLOADED PDFs by
                     filename alias (Riley/Sadri/HRK are already uploaded; Feynman
                     stays online-only). Root textbooks register as a fallback.
  2. build_toc()   — parse a book's TOC once → chapter→printed-page map + offset.
                     EXPLICIT (credit-aware): never auto-fires on topic view.
  3. suggest range — chapter-ref → a *suggested* 0-indexed PDF page range to confirm.
  4. parse + cache — caller parses the confirmed pages (agentic) via llamaparse.
  5. retrieve      — subject-wide TF retrieval over cached pages → excerpt + citations.
"""
from __future__ import annotations

import json
import re
from typing import Any

from . import config, llamaparse
from .db import connect
from .llm_dispatch import dispatch_json, resolve_provider_and_model
from .logsetup import get_logger

log = get_logger(__name__)

# Books we can ground from, keyed by the ref slot in topic content (parse_refs).
# `aliases` match against the uploaded PDF's filename (lowercased substring).
# `root` is a fallback file at the repo root to register if not already uploaded.
KNOWN_BOOKS = [
    {"ref_key": "riley", "display": "Riley, Hobson & Bence",
     "aliases": ["riley", "hobson", "bence"], "root": "riley_hobson_bence.pdf"},
    {"ref_key": "sadri", "display": "Hassani (Sadri)",
     "aliases": ["sadri", "hassani"], "root": "Mathematical Mehods Sadri.pdf"},
    {"ref_key": "hrk", "display": "Halliday, Resnick & Krane",
     "aliases": ["halliday", "resnick", "krane", "hrk"], "root": None},
    {"ref_key": "boas", "display": "Boas",
     "aliases": ["boas"], "root": None},
]

_TOC_SCAN_PAGES = list(range(0, 18))  # leading PDF pages to read for the contents listing
_DEFAULT_SPAN = 6                     # pages to suggest when only a chapter (no section) is known


# ---------------------------------------------------------------------------
# Topic references
# ---------------------------------------------------------------------------
def parse_refs(content: str | None) -> dict:
    """Lightweight copy of dashboard._parse_textbook_refs. Topic content looks like:
        "Title | HRK ch. 2 | Feynman Vol 1, Ch 8 | Ref: Riley Ch 2 | Mode: x"
    """
    refs = {"hrk": None, "feynman": None, "riley": None, "sadri": None,
            "boas": None, "other": None}
    if not content:
        return refs
    for part in (p.strip() for p in content.split("|")):
        if part.startswith("HRK ch."):
            refs["hrk"] = part.replace("HRK ch.", "").strip()
        elif part.startswith("Feynman"):
            refs["feynman"] = part.replace("Feynman", "").strip()
        elif part.startswith("Ref:"):
            t = part.replace("Ref:", "").strip()
            if "Riley" in t:
                refs["riley"] = t.replace("Riley", "").strip()
            elif "Sadri" in t:
                refs["sadri"] = t.replace("Sadri", "").strip()
            elif "Boas" in t:
                refs["boas"] = t.replace("Boas", "").strip()
            else:
                refs["other"] = t
    return refs


def _first_chapter_number(ref: str | None) -> int | None:
    """'12.3' / 'Ch 4, 5' / '18' -> the leading chapter integer."""
    if not ref:
        return None
    m = re.search(r"\d+", ref)
    return int(m.group()) if m else None


# ---------------------------------------------------------------------------
# Source resolution: match refs to uploaded PDFs
# ---------------------------------------------------------------------------
def find_pdfs_for_ref(conn, ref_key: str) -> list:
    """All pdfs rows whose filename matches the book's aliases (uploads first)."""
    book = next((b for b in KNOWN_BOOKS if b["ref_key"] == ref_key), None)
    if not book:
        return []
    rows = conn.execute("SELECT * FROM pdfs ORDER BY (kind='upload') DESC, id").fetchall()
    return [r for r in rows if any(a in (r["filename"] or "").lower() for a in book["aliases"])]


def register_library() -> list[dict]:
    """Fallback: register a KNOWN_BOOK's root file as kind='library' ONLY if no
    uploaded PDF already matches its aliases. No-op when the user has uploaded them."""
    out: list[dict] = []
    with connect() as conn:
        subj = conn.execute("SELECT id FROM subjects ORDER BY id LIMIT 1").fetchone()
        if not subj:
            return out
        for book in KNOWN_BOOKS:
            if not book.get("root"):
                continue
            if find_pdfs_for_ref(conn, book["ref_key"]):
                continue  # already have it (uploaded or previously registered)
            path = config.ROOT / book["root"]
            if not path.exists():
                continue
            conn.execute(
                "INSERT INTO pdfs (subject_id, filename, filepath, size, kind) "
                "VALUES (?, ?, ?, ?, 'library')",
                (subj["id"], book["root"], str(path), path.stat().st_size),
            )
            pid = conn.execute("SELECT last_insert_rowid() AS id").fetchone()["id"]
            out.append({"pdf_id": pid, "file": book["root"], "display": book["display"]})
        conn.commit()
    return out


def _display_for_pdf(filename: str) -> str:
    low = (filename or "").lower()
    for b in KNOWN_BOOKS:
        if any(a in low for a in b["aliases"]):
            return b["display"]
    return filename


# ---------------------------------------------------------------------------
# Table of contents (explicit, credit-aware)
# ---------------------------------------------------------------------------
_TOC_SYSTEM = (
    "You extract a textbook's table of contents from parsed front-matter markdown. "
    "Return the numbered chapters with their printed start page numbers exactly as listed. "
    "Also estimate front_matter_pdf_pages: how many physical PDF pages (cover, title, "
    "preface, the contents listing itself — typically the roman-numeral pages) come before "
    "printed page 1 of the main text. Do not invent chapters."
)
_TOC_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "chapters": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "label": {"type": "string"},
                    "title": {"type": "string"},
                    "printed_page": {"type": "integer"},
                },
                "required": ["label", "printed_page"],
            },
        },
        "front_matter_pdf_pages": {"type": "integer"},
    },
    "required": ["chapters", "front_matter_pdf_pages"],
}


def get_toc(pdf_id: int) -> dict | None:
    with connect() as conn:
        row = conn.execute("SELECT * FROM pdf_toc WHERE pdf_id = ?", (pdf_id,)).fetchone()
    if not row:
        return None
    return {"pdf_id": pdf_id, "chapters": json.loads(row["toc_json"] or "[]"),
            "page_offset": row["page_offset"], "built_at": row["built_at"]}


def _toc_input(pages: dict[int, str], budget: int = 15000) -> str:
    """Build the LLM input from front-matter pages, prioritising the ones that look
    like a contents listing so a verbose preface (e.g. HRK) can't push the actual
    table of contents past the char budget."""
    def score(md: str) -> int:
        low = md.lower()
        return low.count("chapter") + (8 if "contents" in low else 0)
    ordered = sorted((p for p in pages if (pages.get(p) or "").strip()),
                     key=lambda p: (score(pages[p]), -p), reverse=True)
    out, used = [], 0
    for p in ordered:
        if used >= budget:
            break
        chunk = pages[p][: budget - used]
        out.append(chunk)
        used += len(chunk)
    return "\n\n".join(out).strip()


def _store_toc(pdf_id: int, chapters: list[dict], offset: int) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO pdf_toc (pdf_id, toc_json, page_offset) VALUES (?, ?, ?) "
            "ON CONFLICT(pdf_id) DO UPDATE SET toc_json = excluded.toc_json, "
            "page_offset = excluded.page_offset, built_at = CURRENT_TIMESTAMP",
            (pdf_id, json.dumps(chapters, separators=(",", ":")), int(offset)),
        )
        conn.commit()


def build_toc(pdf_id: int, *, model: str | None = None, force: bool = False) -> dict:
    """Build the chapter→printed-page map + front-matter offset (printed page 1 ==
    PDF index `page_offset`) and cache it. Prefers a pasted TOC text file at the repo
    root (one calibration page parsed); otherwise parses ~18 front-matter pages."""
    if not force:
        cached = get_toc(pdf_id)
        if cached:
            return cached
    with connect() as conn:
        prow = conn.execute("SELECT filename FROM pdfs WHERE id = ?", (pdf_id,)).fetchone()
    pasted = _pasted_toc_text(prow["filename"]) if prow else None
    if pasted:
        return build_toc_from_text(pdf_id, pasted, model=model)

    pages = llamaparse.ensure_pages_parsed(pdf_id, _TOC_SCAN_PAGES)
    toc_md = _toc_input(pages)
    if not toc_md:
        raise llamaparse.LlamaParseError("no front-matter text parsed for TOC")
    provider, use_model = resolve_provider_and_model(model)
    raw = dispatch_json(provider=provider, model=use_model, system=_TOC_SYSTEM,
                        user_text="Front-matter markdown:\n\n" + toc_md, schema=_TOC_SCHEMA)
    chapters = [c for c in (raw.get("chapters") or []) if c.get("printed_page") is not None]
    offset = int(raw.get("front_matter_pdf_pages") or 0)
    _store_toc(pdf_id, chapters, offset)
    log.info("built TOC for pdf %s: %s chapters, offset %s", pdf_id, len(chapters), offset)
    return get_toc(pdf_id)


# ---------------------------------------------------------------------------
# Pasted table of contents (skip the front-matter parse)
# ---------------------------------------------------------------------------
# A line like "2 Differentiation 43" — integer chapter label, title, printed page.
# Sub-sections ("1.1 …") and part headers ("I …", "xvi CONTENTS") never match.
_TOC_CHAPTER_LINE = re.compile(r"^(\d+)\s+(.+?)\s+(\d+)$")
_FOLIO_SYSTEM = (
    "You are given the parsed markdown of one physical page from a textbook. Report the "
    "printed page number (the folio) shown on that page as an integer. Ignore chapter "
    "numbers, section numbers, and equation numbers. Return null if no page number is visible."
)
_FOLIO_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"printed_page": {"type": ["integer", "null"]}},
    "required": ["printed_page"],
}


def _pasted_toc_text(filename: str | None) -> str | None:
    """Text of a repo-root TOC file the user pasted for this book, matched by the
    book's filename aliases (e.g. 'Sadri TOC' for 'Mathematical Mehods Sadri.pdf')."""
    low = (filename or "").lower()
    book = next((b for b in KNOWN_BOOKS if any(a in low for a in b["aliases"])), None)
    if not book:
        return None
    try:
        for f in config.ROOT.iterdir():
            name = f.name.lower()
            if f.is_file() and "toc" in name and any(a in name for a in book["aliases"]):
                return f.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return None
    return None


def _parse_toc_text(text: str) -> list[dict]:
    """Pasted contents listing → [{label, title, printed_page}], chapters only."""
    out, seen = [], set()
    for raw in text.splitlines():
        m = _TOC_CHAPTER_LINE.match(raw.strip())
        if not m:
            continue
        label = m.group(1)
        if label in seen:
            continue
        seen.add(label)
        out.append({"label": label, "title": m.group(2).rstrip(". ").strip(),
                    "printed_page": int(m.group(3))})
    out.sort(key=lambda c: c["printed_page"])
    return out


def _read_folio(md: str) -> int | None:
    """A folio printed on its own line near the top/bottom of a page (strong signal)."""
    lines = [re.sub(r"^[#>*\-\s]+", "", ln).strip() for ln in (md or "").splitlines()]
    lines = [ln for ln in lines if ln]
    for ln in lines[:3] + lines[-3:]:
        if re.fullmatch(r"\d{1,4}", ln):
            return int(ln)
    return None


def _read_folio_llm(md: str, model: str | None) -> int | None:
    """Fallback: let the model read the folio from a noisy running header."""
    try:
        provider, use_model = resolve_provider_and_model(model)
        raw = dispatch_json(provider=provider, model=use_model, system=_FOLIO_SYSTEM,
                            user_text="Parsed page markdown:\n\n" + (md or "")[:6000],
                            schema=_FOLIO_SCHEMA)
        v = raw.get("printed_page")
        return int(v) if isinstance(v, int) else None
    except Exception as e:
        log.warning("folio LLM read failed for pdf page: %s", e)
        return None


def _calibrate_offset(pdf_id: int, chapters: list[dict], *, model: str | None = None) -> int:
    """Pin the printed→PDF offset by parsing ONE mid-book body page and reading its
    folio: offset = pdf_index - (folio - 1). Independent of the initial guess `_G0`,
    which only has to place the probe inside the arabic-numbered body."""
    _G0 = 14  # rough front-matter size; the folio read corrects any error exactly
    printed = sorted(c["printed_page"] for c in chapters)
    target_printed = printed[len(printed) // 2]  # mid-book chapter start
    idx = max(0, _G0 + (target_printed - 1))
    try:
        md = llamaparse.ensure_pages_parsed(pdf_id, [idx]).get(idx, "")
    except llamaparse.LlamaParseError as e:
        log.warning("offset calibration parse failed for pdf %s p%s: %s", pdf_id, idx, e)
        return _G0
    folio = _read_folio(md) or _read_folio_llm(md, model)
    if folio and folio > 0:
        cand = idx - (folio - 1)
        if 0 <= cand <= 60:  # sane front-matter range; reject a misread folio
            return cand
    return _G0


def build_toc_from_text(pdf_id: int, toc_text: str, *, model: str | None = None) -> dict:
    """Build & cache a book's index from pasted TOC text. Costs ONE parsed page
    (offset calibration) instead of ~18 for the front-matter parse."""
    chapters = _parse_toc_text(toc_text)
    if not chapters:
        raise llamaparse.LlamaParseError("could not parse any chapters from the pasted TOC")
    offset = _calibrate_offset(pdf_id, chapters, model=model)
    _store_toc(pdf_id, chapters, offset)
    log.info("built TOC for pdf %s from pasted text: %s chapters, offset %s",
             pdf_id, len(chapters), offset)
    return get_toc(pdf_id)


def _printed_to_pdf_index(printed_page: int, offset: int) -> int:
    """Printed page P -> 0-indexed PDF page. Printed page 1 lives at PDF index `offset`."""
    return max(0, offset + (printed_page - 1))


def suggest_range_for_chapter(toc: dict, chapter_no: int, *, span: int = _DEFAULT_SPAN) -> dict | None:
    chapters = toc.get("chapters") or []
    offset = toc.get("page_offset") or 0
    match = next((c for c in chapters if _first_chapter_number(c.get("label")) == chapter_no), None)
    if not match:
        return None
    start_pdf = _printed_to_pdf_index(match["printed_page"], offset)
    nxt = next((c for c in chapters if c.get("printed_page", 0) > match["printed_page"]), None)
    if nxt:
        end_pdf = min(_printed_to_pdf_index(nxt["printed_page"], offset) - 1, start_pdf + span - 1)
    else:
        end_pdf = start_pdf + span - 1
    end_pdf = max(start_pdf, end_pdf)
    return {"start": start_pdf, "end": end_pdf, "pages": list(range(start_pdf, end_pdf + 1)),
            "printed_page": match["printed_page"], "chapter_label": match.get("label"),
            "chapter_title": match.get("title")}


def topic_grounding_status(topic_id: int) -> dict:
    """Everything the Learn UI needs to offer grounding for a topic:
      - suggestions: referenced books whose TOC is built → suggested page range + parsed?
      - needs_index: referenced books not yet indexed (offer a one-time 'build index')
      - grounded:    whether the lesson already carries source citations
    Never parses anything (read-only / cheap)."""
    with connect() as conn:
        trow = conn.execute("SELECT content FROM topics WHERE id = ?", (topic_id,)).fetchone()
        if not trow:
            return {"suggestions": [], "needs_index": [], "grounded": False}
        refs = parse_refs(trow["content"])
        lrow = conn.execute("SELECT sources_json FROM lessons WHERE topic_id = ?", (topic_id,)).fetchone()
        grounded = bool(lrow and lrow["sources_json"] and json.loads(lrow["sources_json"]))

        suggestions, needs_index, seen = [], [], set()
        for book in KNOWN_BOOKS:
            ref_val = refs.get(book["ref_key"])
            chap = _first_chapter_number(ref_val)
            if chap is None:
                continue
            for pdf in find_pdfs_for_ref(conn, book["ref_key"]):
                if pdf["id"] in seen:
                    continue
                toc = get_toc(pdf["id"])
                if not toc:
                    needs_index.append({"pdf_id": pdf["id"], "file": pdf["filename"],
                                        "display": book["display"], "ref": ref_val})
                    seen.add(pdf["id"])
                    continue
                rng = suggest_range_for_chapter(toc, chap)
                if not rng:
                    continue
                seen.add(pdf["id"])
                parsed = len(llamaparse.cached_pages(pdf["id"], rng["pages"])) == len(rng["pages"])
                suggestions.append({
                    "pdf_id": pdf["id"], "file": pdf["filename"], "display": book["display"],
                    "ref": ref_val, **rng, "parsed": parsed,
                    "label": f"{book['display']} §{rng['chapter_label']} · p.{rng['start'] + 1}–{rng['end'] + 1}",
                })
                break  # one suggestion per book
        return {"suggestions": suggestions, "needs_index": needs_index, "grounded": grounded}


# ---------------------------------------------------------------------------
# Retrieval
# ---------------------------------------------------------------------------
_WORD = re.compile(r"[a-zA-Z][a-zA-Z\-']+")
_STOP = {"the", "and", "for", "with", "from", "this", "that", "are", "was", "its",
         "into", "via", "per", "use", "used", "using", "between", "their", "which",
         "where", "when", "what", "how", "why", "law", "laws", "theory", "general"}


def _terms(*texts: str) -> set[str]:
    out: set[str] = set()
    for t in texts:
        for w in _WORD.findall((t or "").lower()):
            if len(w) >= 3 and w not in _STOP:
                out.add(w)
    return out


def retrieve_grounding(topic_id: int, *, max_chars: int = 8000, top_k: int = 6) -> dict:
    """Subject-wide TF retrieval over cached PDF pages, scored against the topic's
    title + equation names. Restricts to referenced books when any are named;
    otherwise all parsed pages. Empty markdown when nothing relevant is cached."""
    with connect() as conn:
        trow = conn.execute("SELECT title, content FROM topics WHERE id = ?", (topic_id,)).fetchone()
        if not trow:
            return {"markdown": "", "sources": []}
        eqs = conn.execute("SELECT name FROM formulas WHERE topic_id = ?", (topic_id,)).fetchall()
        eq_names = " ".join(e["name"] for e in eqs)
        refs = parse_refs(trow["content"])

        ref_pdf_ids: list[int] = []
        for book in KNOWN_BOOKS:
            if refs.get(book["ref_key"]):
                ref_pdf_ids += [p["id"] for p in find_pdfs_for_ref(conn, book["ref_key"])]
        ref_pdf_ids = list(dict.fromkeys(ref_pdf_ids))

        if ref_pdf_ids:
            qmarks = ",".join("?" * len(ref_pdf_ids))
            rows = conn.execute(
                f"SELECT p.pdf_id, p.page_no, p.md, f.filename FROM pdf_pages p "
                f"JOIN pdfs f ON f.id = p.pdf_id WHERE p.pdf_id IN ({qmarks})",
                tuple(ref_pdf_ids)).fetchall()
        else:
            rows = conn.execute(
                "SELECT p.pdf_id, p.page_no, p.md, f.filename FROM pdf_pages p "
                "JOIN pdfs f ON f.id = p.pdf_id").fetchall()
        # front-matter offset per book, to drop TOC/preface pages from retrieval
        offsets = {r["pdf_id"]: r["page_offset"]
                   for r in conn.execute("SELECT pdf_id, page_offset FROM pdf_toc").fetchall()}

    terms = _terms(trow["title"], eq_names)
    scored = []
    for r in rows:
        md = r["md"] or ""
        if not md.strip():
            continue
        if r["page_no"] < offsets.get(r["pdf_id"], 0):
            continue  # skip front matter (cover/preface/contents listing)
        low = md.lower()
        score = sum(low.count(t) for t in terms) if terms else 1
        if score > 0:
            scored.append((score, r["filename"], r["pdf_id"], r["page_no"], md))
    scored.sort(key=lambda x: x[0], reverse=True)

    chosen, sources, used = [], [], 0
    for score, fname, pdf_id, page_no, md in scored[:top_k]:
        if used + len(md) > max_chars and chosen:
            break
        snippet = md[: max(0, max_chars - used)]
        chosen.append(f"[{_display_for_pdf(fname)} · p.{page_no + 1}]\n{snippet}")
        sources.append({"file": fname, "display": _display_for_pdf(fname),
                        "pdf_id": pdf_id, "page": page_no + 1, "score": score})
        used += len(snippet)
    return {"markdown": "\n\n---\n\n".join(chosen), "sources": sources}
