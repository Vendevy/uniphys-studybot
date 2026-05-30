"""LlamaParse client + per-page parse cache for grounding lessons in the user's PDFs.

Lean by design (see [[feedback_llm_provider]]): talks to the LlamaParse **v1 REST
API** with `requests` (already a dependency) — no SDK. Flow per job:
    POST /api/parsing/upload   (multipart file + target_pages + parse_mode)
    GET  /api/parsing/job/{id} (poll until SUCCESS/ERROR)
    GET  /api/parsing/job/{id}/result/json  ({"pages": [{"md": ...}, ...]})

Pages are 0-indexed (LlamaParse `target_pages` convention) and cached in
`pdf_pages` keyed by (pdf_id, page_no) — parse-once-cache-forever, like lessons.
Default tier is agentic (`parse_page_with_agent`), validated to emit KaTeX LaTeX.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

from . import config
from .db import connect
from .logsetup import get_logger

log = get_logger(__name__)

_BASE = "https://api.cloud.llamaindex.ai/api/parsing"
AGENTIC_MODE = "parse_page_with_agent"  # highest math fidelity (KaTeX LaTeX)
_POLL_INTERVAL_S = 3.0
_POLL_TIMEOUT_S = 240.0
_DONE = {"SUCCESS", "COMPLETED", "PARTIAL_SUCCESS"}
_FAILED = {"ERROR", "FAILED", "CANCELLED"}


class LlamaParseError(RuntimeError):
    """Raised when parsing can't proceed (missing key, API error, timeout)."""


def api_key() -> str | None:
    """Key from env LLAMA_CLOUD_API_KEY/LLAMAPARSE_API_KEY, else the repo-root
    `llmaparse key` file (gitignored). Returns None if unconfigured."""
    for var in ("LLAMA_CLOUD_API_KEY", "LLAMAPARSE_API_KEY"):
        v = (os.environ.get(var) or "").strip()
        if v:
            return v
    key_file = config.ROOT / "llmaparse key"
    if key_file.exists():
        txt = key_file.read_text(encoding="utf-8", errors="ignore").strip()
        if txt:
            return txt
    return None


def is_configured() -> bool:
    return bool(api_key())


def _headers() -> dict:
    key = api_key()
    if not key:
        raise LlamaParseError(
            "No LlamaParse API key. Set LLAMA_CLOUD_API_KEY or add a repo-root "
            "'llmaparse key' file."
        )
    return {"Authorization": f"Bearer {key}", "accept": "application/json"}


_GS = shutil.which("gs")
# LlamaParse rejects very large uploads (HTTP 413). Slice locally below this.
_MAX_DIRECT_UPLOAD_BYTES = 40 * 1024 * 1024


def _target_pages_param(pages: list[int]) -> str:
    """0-indexed page list -> compact LlamaParse target_pages string (e.g. '3,4,5')."""
    return ",".join(str(p) for p in sorted(set(pages)))


def _page_md(rp: dict) -> str:
    return (rp.get("md") or rp.get("markdown") or rp.get("text") or "").strip()


def _extract_span_pdf(src: Path, first0: int, last0: int) -> Path | None:
    """Extract the 0-indexed page span [first0, last0] into a small temp PDF via
    Ghostscript, so we never upload a 400 MB textbook to parse 6 pages. Returns the
    temp path (caller deletes its parent dir) or None if gs is unavailable/fails."""
    if not _GS:
        return None
    tmpdir = Path(tempfile.mkdtemp(prefix="llp_"))
    out = tmpdir / "slice.pdf"
    try:
        subprocess.run(
            [_GS, "-sDEVICE=pdfwrite", "-dNOPAUSE", "-dBATCH", "-dQUIET",
             f"-dFirstPage={first0 + 1}", f"-dLastPage={last0 + 1}",
             "-o", str(out), str(src)],
            check=True, capture_output=True, timeout=300,
        )
        if out.exists() and out.stat().st_size > 0:
            return out
    except Exception as e:
        log.warning("gs page-extract failed for %s p%s-%s: %s", src.name, first0, last0, e)
    shutil.rmtree(tmpdir, ignore_errors=True)
    return None


def _run_parse_job(file_path: Path, *, target_pages: str | None, mode: str, label: str) -> list[dict]:
    """Upload a (small) PDF, poll the job, return its result `pages` list."""
    headers = _headers()
    with open(file_path, "rb") as fh:
        files = {"file": (file_path.name, fh, "application/pdf")}
        data = {"parse_mode": mode}
        if target_pages:
            data["target_pages"] = target_pages
        resp = requests.post(f"{_BASE}/upload", headers=headers, files=files, data=data, timeout=300)
    if resp.status_code != 200:
        raise LlamaParseError(f"upload failed ({resp.status_code}): {resp.text[:300]}")
    job_id = resp.json().get("id")
    if not job_id:
        raise LlamaParseError(f"upload returned no job id: {resp.text[:300]}")
    log.info("llamaparse job %s started: %s", job_id, label)

    deadline = time.monotonic() + _POLL_TIMEOUT_S
    status = "PENDING"
    while time.monotonic() < deadline:
        time.sleep(_POLL_INTERVAL_S)
        s = requests.get(f"{_BASE}/job/{job_id}", headers=headers, timeout=60)
        status = (s.json() or {}).get("status", "")
        if status in _DONE or status in _FAILED:
            break
    if status in _FAILED:
        raise LlamaParseError(f"parse job {job_id} ended {status}")
    if status not in _DONE:
        raise LlamaParseError(f"parse job {job_id} timed out (last status {status!r})")

    r = requests.get(f"{_BASE}/job/{job_id}/result/json", headers=headers, timeout=120)
    if r.status_code != 200:
        raise LlamaParseError(f"result fetch failed ({r.status_code}): {r.text[:300]}")
    return (r.json() or {}).get("pages") or []


def parse_pages(pdf_path: str | Path, pages: list[int], *, mode: str = AGENTIC_MODE) -> dict[int, str]:
    """Parse the given 0-indexed pages of a PDF; return {page_no: markdown}.

    For all but tiny PDFs we extract just the requested page span into a temp slice
    with Ghostscript and upload that (LlamaParse 413s on huge files). Falls back to a
    whole-file upload with `target_pages` when gs is unavailable. Raises
    LlamaParseError on failure."""
    pages = sorted(set(int(p) for p in pages if p is not None and p >= 0))
    if not pages:
        return {}
    pdf_path = Path(pdf_path)
    if not pdf_path.exists():
        raise LlamaParseError(f"PDF not found: {pdf_path}")
    lo, hi = pages[0], pages[-1]

    # Preferred path: slice the [lo, hi] span locally, upload the small slice, and
    # map slice page i -> original page (lo + i).
    big = pdf_path.stat().st_size > _MAX_DIRECT_UPLOAD_BYTES
    slice_pdf = _extract_span_pdf(pdf_path, lo, hi) if (big or _GS) else None
    if slice_pdf:
        try:
            result_pages = _run_parse_job(
                slice_pdf, target_pages=None, mode=mode,
                label=f"{hi - lo + 1} pages (slice {lo}-{hi}) of {pdf_path.name}",
            )
            return {p: (_page_md(result_pages[p - lo]) if 0 <= p - lo < len(result_pages) else "")
                    for p in pages}
        finally:
            shutil.rmtree(slice_pdf.parent, ignore_errors=True)

    if big:  # too large to upload whole and no gs to slice it
        raise LlamaParseError(
            f"{pdf_path.name} is {pdf_path.stat().st_size // (1024 * 1024)} MB — too large to "
            f"upload whole, and Ghostscript ('gs') isn't installed to extract just the pages."
        )
    # Small file, no gs: upload whole with target_pages (legacy path).
    result_pages = _run_parse_job(
        pdf_path, target_pages=_target_pages_param(pages), mode=mode,
        label=f"{len(pages)} pages of {pdf_path.name}",
    )
    return {req: _page_md(rp) for req, rp in zip(pages, result_pages)}


# ---------------------------------------------------------------------------
# Per-page cache (pdf_pages) — parse only what isn't cached yet.
# ---------------------------------------------------------------------------
def _pdf_filepath(conn, pdf_id: int) -> str:
    row = conn.execute("SELECT filepath FROM pdfs WHERE id = ?", (pdf_id,)).fetchone()
    if not row:
        raise LlamaParseError(f"pdf {pdf_id} not found")
    return row["filepath"]


def cached_pages(pdf_id: int, pages: list[int]) -> dict[int, str]:
    """Return {page_no: md} for pages already parsed and cached."""
    pages = sorted(set(int(p) for p in pages))
    if not pages:
        return {}
    qmarks = ",".join("?" * len(pages))
    with connect() as conn:
        rows = conn.execute(
            f"SELECT page_no, md FROM pdf_pages WHERE pdf_id = ? AND page_no IN ({qmarks})",
            (pdf_id, *pages),
        ).fetchall()
    return {r["page_no"]: (r["md"] or "") for r in rows}


def parsed_page_count(pdf_id: int) -> int:
    with connect() as conn:
        r = conn.execute("SELECT COUNT(*) c FROM pdf_pages WHERE pdf_id = ?", (pdf_id,)).fetchone()
    return r["c"] if r else 0


def ensure_pages_parsed(pdf_id: int, pages: list[int], *, mode: str = AGENTIC_MODE) -> dict[int, str]:
    """Return {page_no: md} for the requested pages, parsing+caching any not yet stored.

    Only the missing pages are sent to LlamaParse, so re-grounding overlapping
    chapters costs nothing."""
    pages = sorted(set(int(p) for p in pages if p is not None and p >= 0))
    if not pages:
        return {}
    have = cached_pages(pdf_id, pages)
    missing = [p for p in pages if p not in have]
    if missing:
        with connect() as conn:
            path = _pdf_filepath(conn, pdf_id)
        fresh = parse_pages(path, missing, mode=mode)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        with connect() as conn:
            for page_no, md in fresh.items():
                conn.execute(
                    "INSERT INTO pdf_pages (pdf_id, page_no, md, parsed_at) VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(pdf_id, page_no) DO UPDATE SET md = excluded.md, parsed_at = excluded.parsed_at",
                    (pdf_id, page_no, md, now),
                )
            conn.commit()
        have.update(fresh)
    return {p: have.get(p, "") for p in pages}
