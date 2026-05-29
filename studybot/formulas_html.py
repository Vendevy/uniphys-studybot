"""Formula sheet — searchable KaTeX-rendered list of every equation pulled
from generated lessons. Populates itself as lessons are generated."""

import html as _html
import json as _json

from .search_js import SEARCH_PALETTE_HTML


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def get_formulas_html(subject_name: str, subject_id: int, subjects: list, formulas: list) -> str:
    """Render the formula sheet page.

    `formulas` is a list of {topic_id, topic_title, module, name, latex, vars} dicts.
    """
    subject_options = "".join(
        f'<option value="{s["id"]}"{" selected" if s["id"] == subject_id else ""}>{_esc(s["name"])}</option>'
        for s in subjects
    )

    by_module: dict[str, list] = {}
    for f in formulas:
        by_module.setdefault(f.get("module") or "Other", []).append(f)

    sections_html = ""
    if not formulas:
        sections_html = (
            '<div class="empty">'
            '<h3>No formulas yet</h3>'
            '<p>Generate lessons in the Learn tab — every equation will land here automatically.</p>'
            '<a class="btn btn-primary" href="/learn?subject=' + str(subject_id) + '">Open Learn</a>'
            '</div>'
        )
    else:
        for module, items in sorted(by_module.items()):
            cards = ""
            for f in items:
                vars_obj = f.get("vars") or {}
                vars_html = ""
                if vars_obj:
                    vars_html = '<div class="eq-vars">' + "".join(
                        f'<span><span class="eq-var-sym">${_esc(k)}$</span> = {_esc(v)}</span>'
                        for k, v in vars_obj.items()
                    ) + '</div>'
                cards += (
                    f'<div class="eq-card" data-search="{_esc((f["name"] + " " + f["topic_title"] + " " + " ".join(vars_obj.keys())).lower())}">'
                    f'<div class="eq-header">'
                    f'<div class="eq-name">{_esc(f["name"])}</div>'
                    f'<a class="eq-topic" href="/learn?subject={subject_id}&topic={f["topic_id"]}">{_esc(f["topic_title"])}</a>'
                    f'</div>'
                    f'<div class="eq-latex">$${f["latex"]}$$</div>'
                    f'{vars_html}'
                    f'<div class="eq-actions">'
                    f'<a class="btn btn-sanity" href="/drill?subject={subject_id}&kind=sanity_check&formula={f["id"]}">⚖ Sanity check</a>'
                    f'<a class="btn btn-derive" href="/derive?subject={subject_id}&formula={f["id"]}">✦ Derive it</a>'
                    f'</div>'
                    f'</div>'
                )
            sections_html += (
                f'<section class="module-section" data-module="{_esc(module).lower()}">'
                f'<h3 class="module-title">{_esc(module)}</h3>'
                f'<div class="eq-grid">{cards}</div>'
                f'</section>'
            )

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Formulas — UniPhys</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.css">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/contrib/auto-render.min.js"
        onload="renderMathInElement(document.body, {{delimiters: [
          {{left: '$$', right: '$$', display: true}},
          {{left: '$', right: '$', display: false}}
        ]}})"></script>
<style>
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
body {{
    font-family:'Inter',-apple-system,BlinkMacSystemFont,sans-serif;
    background:#0a0a0a; color:#e4e4e7; min-height:100vh; line-height:1.55;
    -webkit-font-smoothing:antialiased;
}}
.header {{ position:sticky; top:0; z-index:50;
    background:rgba(10,10,10,0.9); backdrop-filter:blur(12px);
    border-bottom:1px solid rgba(255,255,255,0.06); }}
.header-inner {{ max-width:1200px; margin:0 auto; padding:14px 24px;
    display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
.header-left h1 {{ font-size:15px; font-weight:600; }}
.header-left p {{ font-size:12px; color:#71717a; margin-top:2px; }}
.header-actions {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; }}
.subject-select, .search-input {{
    background:#18181b; border:1px solid rgba(255,255,255,0.06);
    color:#e4e4e7; padding:7px 12px; border-radius:6px;
    font-family:inherit; font-size:13px; outline:none;
}}
.search-input {{ width:260px; }}
.search-input:focus {{ border-color:#6366f1; }}
.btn {{ display:inline-flex; align-items:center; padding:7px 14px; border-radius:6px;
    border:1px solid rgba(255,255,255,0.06); background:#18181b; color:#a1a1aa;
    font-family:inherit; font-size:12px; font-weight:500; text-decoration:none; cursor:pointer;
    transition:all 0.15s; }}
.btn:hover {{ background:#27272a; color:#e4e4e7; }}
.btn-primary {{ background:#6366f1; color:#fff; border-color:#6366f1; }}
.btn-primary:hover {{ background:#4f46e5; color:#fff; }}
.container {{ max-width:1200px; margin:0 auto; padding:32px 24px 80px; }}
.empty {{ text-align:center; padding:80px 24px; }}
.empty h3 {{ font-size:18px; color:#a1a1aa; margin-bottom:8px; }}
.empty p {{ font-size:13px; color:#71717a; max-width:420px; margin:0 auto 20px; }}
.module-section {{ margin-bottom:36px; }}
.module-title {{
    font-size:11px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.08em; color:#71717a;
    padding-bottom:10px; margin-bottom:14px;
    border-bottom:1px solid rgba(255,255,255,0.06);
}}
.eq-grid {{ display:grid; grid-template-columns:repeat(auto-fill, minmax(320px, 1fr)); gap:14px; }}
.eq-card {{
    background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.06);
    border-radius:8px; padding:14px 16px;
}}
.eq-header {{ display:flex; justify-content:space-between; align-items:baseline;
    gap:10px; margin-bottom:8px; }}
.eq-name {{ font-size:13px; font-weight:600; color:#a5b4fc; }}
.eq-topic {{ font-size:11px; color:#71717a; text-decoration:none; }}
.eq-topic:hover {{ color:#a5b4fc; text-decoration:underline; }}
.eq-latex {{ font-size:14px; margin:6px 0; min-height:24px; }}
.eq-vars {{ display:flex; flex-wrap:wrap; gap:6px 14px; padding-top:8px;
    border-top:1px solid rgba(255,255,255,0.04); font-size:11px; color:#a1a1aa; }}
.eq-var-sym {{ color:#e4e4e7; font-weight:500; }}
.eq-actions {{ display:flex; justify-content:flex-end; gap:8px; padding-top:10px; margin-top:8px;
    border-top:1px solid rgba(255,255,255,0.04); }}
.eq-actions .btn {{ font-size:11px; }}
.btn-derive {{ color:#a5b4fc; border-color:rgba(129,140,248,0.3); }}
.btn-derive:hover {{ background:#6366f1; color:#fff; border-color:#6366f1; }}
.btn-sanity {{ color:#6ee7b7; border-color:rgba(16,185,129,0.3); }}
.btn-sanity:hover {{ background:#10b981; color:#fff; border-color:#10b981; }}
.hidden {{ display:none !important; }}
</style>
</head><body>
<div class="header"><div class="header-inner">
    <div class="header-left"><h1>Formulas</h1><p>{_esc(subject_name)}</p></div>
    <input type="text" id="search" class="search-input" placeholder="Search by name, symbol, topic…" oninput="filterFormulas(this.value)">
    <div class="header-actions">
        <select class="subject-select" onchange="location.href='/formulas?subject='+this.value">{subject_options}</select>
        <a href="/?subject={subject_id}" class="btn">Dashboard</a>
        <a href="/learn?subject={subject_id}" class="btn">Learn</a>
        <a href="/study?subject={subject_id}" class="btn">Study</a>
    </div>
</div></div>
<div class="container">{sections_html}</div>
<script>
function filterFormulas(q) {{
    q = q.trim().toLowerCase();
    document.querySelectorAll('.eq-card').forEach(card => {{
        const hay = card.dataset.search || '';
        card.classList.toggle('hidden', q && !hay.includes(q));
    }});
    document.querySelectorAll('.module-section').forEach(sec => {{
        const visible = sec.querySelectorAll('.eq-card:not(.hidden)').length;
        sec.classList.toggle('hidden', visible === 0);
    }});
}}
window.APP = {{subject_id: {subject_id}}};
</script>
__SEARCH_PALETTE__
</body></html>"""
    return page.replace("__SEARCH_PALETTE__", SEARCH_PALETTE_HTML)
