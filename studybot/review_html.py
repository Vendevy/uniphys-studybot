"""Review tab — surfaces SRS-due topics from mastery.next_review.

Each row offers "Quick review" (jump into Study with that topic) or
"Mark reviewed" (bump next_review forward without a session)."""

import html as _html
from .search_js import SEARCH_PALETTE_HTML


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def get_review_html(subject_name: str, subject_id: int, subjects: list, due: dict,
                    practice: list | None = None) -> str:
    subject_options = "".join(
        f'<option value="{s["id"]}"{" selected" if s["id"] == subject_id else ""}>{_esc(s["name"])}</option>'
        for s in subjects
    )

    # Practice queue — due derivations / misconception cards / sanity checks.
    practice = practice or []
    _KIND_LABEL = {"derivation": "Derive", "misconception": "Misconception", "sanity_check": "Sanity check"}

    def _practice_href(p: dict) -> str:
        if p.get("kind") == "derivation" and p.get("formula_id"):
            return f'/derive?subject={subject_id}&formula={p["formula_id"]}'
        return f'/drill?subject={subject_id}&item={p["id"]}'

    if practice:
        prows = "".join(
            f'<div class="row">'
            f'<div class="row-main"><span class="row-title">{_esc(p.get("prompt_md") or _KIND_LABEL.get(p.get("kind"), "Practice"))}</span>'
            f'<span class="row-meta"><span class="kbadge kb-{_esc(p.get("kind"))}">{_esc(_KIND_LABEL.get(p.get("kind"), p.get("kind")))}</span> '
            f'{_esc(p.get("topic_title",""))} · next: {_esc(p.get("next_review") or "now")}</span></div>'
            f'<div class="row-actions"><a class="btn btn-sm btn-primary" href="{_practice_href(p)}">Practice</a></div>'
            f'</div>'
            for p in practice
        )
        practice_section = (
            f'<section class="bucket"><h3 style="color:#a5b4fc">Practice queue '
            f'<span class="bucket-count">{len(practice)}</span>'
            f'<button class="btn btn-sm" style="margin-left:auto" onclick="harvestDrills()">↻ Refresh drills</button></h3>{prows}</section>'
        )
    else:
        practice_section = (
            '<section class="bucket"><h3 style="color:#a5b4fc">Practice queue '
            '<button class="btn btn-sm" style="margin-left:auto" onclick="harvestDrills()">↻ Refresh drills</button></h3>'
            '<p class="empty-sm">No derivations or drills due. Use “Derive it” / “Sanity check” on the '
            '<a href="/formulas?subject=' + str(subject_id) + '" style="color:#a5b4fc">Formulas</a> tab, '
            'or refresh misconception drills from your recent mistakes.</p></section>'
        )

    def render_bucket(label: str, items: list, color: str) -> str:
        if not items:
            return f'<section class="bucket"><h3 style="color:{color}">{_esc(label)}</h3><p class="empty-sm">Nothing here.</p></section>'
        rows = "".join(
            f'<div class="row" data-topic-id="{r["topic_id"]}">'
            f'<div class="row-main"><span class="row-title">{_esc(r["title"])}</span>'
            f'<span class="row-meta">next: {_esc(r.get("next_review",""))} · ease {r.get("ease",2.5):.2f} · interval {r.get("interval_days",0)}d</span></div>'
            f'<div class="row-actions">'
            f'<a class="btn btn-sm btn-primary" href="/study?subject={subject_id}&topic={r["topic_id"]}">Quick review</a>'
            f'<button class="btn btn-sm" onclick="markReviewed({r["topic_id"]})">Mark reviewed</button>'
            f'</div></div>'
            for r in items
        )
        return f'<section class="bucket"><h3 style="color:{color}">{_esc(label)} <span class="bucket-count">{len(items)}</span></h3>{rows}</section>'

    body = (
        practice_section
        + render_bucket("Overdue", due.get("overdue", []), "#ef4444")
        + render_bucket("Due today", due.get("today", []), "#eab308")
        + render_bucket("This week", due.get("this_week", []), "#a1a1aa")
    )

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Review — UniPhys</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:'Inter',sans-serif; background:#0a0a0a; color:#e4e4e7; min-height:100vh; line-height:1.55; }}
.header {{ position:sticky; top:0; z-index:50; background:rgba(10,10,10,0.9); backdrop-filter:blur(12px);
    border-bottom:1px solid rgba(255,255,255,0.06); }}
.header-inner {{ max-width:900px; margin:0 auto; padding:14px 24px;
    display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
.header-left h1 {{ font-size:15px; font-weight:600; }}
.header-left p {{ font-size:12px; color:#71717a; margin-top:2px; }}
.header-actions {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; }}
.subject-select {{ background:#18181b; border:1px solid rgba(255,255,255,0.06);
    color:#e4e4e7; padding:7px 12px; border-radius:6px; font-family:inherit; font-size:13px; outline:none; }}
.btn {{ display:inline-flex; align-items:center; padding:6px 12px; border-radius:6px;
    border:1px solid rgba(255,255,255,0.06); background:#18181b; color:#a1a1aa;
    font-family:inherit; font-size:12px; font-weight:500; text-decoration:none; cursor:pointer; transition:all 0.15s; }}
.btn:hover {{ background:#27272a; color:#e4e4e7; }}
.btn-sm {{ padding:4px 10px; font-size:11px; }}
.btn-primary {{ background:#6366f1; color:#fff; border-color:#6366f1; }}
.btn-primary:hover {{ background:#4f46e5; }}
.container {{ max-width:900px; margin:0 auto; padding:32px 24px 80px; }}
.bucket {{ background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.06);
    border-radius:10px; padding:18px 20px; margin-bottom:20px; }}
.bucket h3 {{ font-size:11px; font-weight:600; text-transform:uppercase; letter-spacing:0.08em;
    margin-bottom:14px; display:flex; align-items:center; gap:8px; }}
.bucket-count {{ background:#27272a; padding:1px 6px; border-radius:10px; font-size:10px; color:#a1a1aa; font-weight:500; }}
.row {{ display:flex; justify-content:space-between; align-items:center; gap:12px;
    padding:10px 12px; border-radius:6px; transition:background 0.1s; }}
.row:hover {{ background:rgba(255,255,255,0.03); }}
.row-main {{ display:flex; flex-direction:column; gap:2px; flex:1; min-width:0; }}
.row-title {{ font-size:13px; color:#e4e4e7; font-weight:500; }}
.row-meta {{ font-size:11px; color:#71717a; }}
.row-actions {{ display:flex; gap:6px; flex-shrink:0; }}
.empty-sm {{ color:#52525b; font-size:12px; padding:8px 4px; }}
.bucket h3 {{ width:100%; }}
.kbadge {{ font-size:9px; text-transform:uppercase; letter-spacing:0.04em; padding:1px 5px; border-radius:4px; margin-right:4px; }}
.kb-derivation {{ background:rgba(99,102,241,0.15); color:#a5b4fc; }}
.kb-misconception {{ background:rgba(239,68,68,0.15); color:#fca5a5; }}
.kb-sanity_check {{ background:rgba(16,185,129,0.15); color:#6ee7b7; }}
</style></head><body>
<div class="header"><div class="header-inner">
    <div class="header-left"><h1>Review</h1><p>{_esc(subject_name)}</p></div>
    <div class="header-actions">
        <select class="subject-select" onchange="location.href='/review?subject='+this.value">{subject_options}</select>
        <a href="/?subject={subject_id}" class="btn">Dashboard</a>
        <a href="/learn?subject={subject_id}" class="btn">Learn</a>
        <a href="/study?subject={subject_id}" class="btn">Study</a>
        <a href="/roadmap?subject={subject_id}" class="btn">Roadmap</a>
        <a href="/settings" class="btn">Settings</a>
        <a href="/export?subject={subject_id}" class="btn">Export</a>
    </div>
</div></div>
<div class="container">{body}</div>
<script>
window.APP = {{subject_id: {subject_id}}};
async function markReviewed(topicId) {{
    try {{
        const r = await fetch('/api/review/mark', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{topic_id: topicId}})
        }});
        const data = await r.json();
        if (!data.ok) throw new Error(data.error || 'failed');
        const row = document.querySelector(`.row[data-topic-id="${{topicId}}"]`);
        if (row) row.remove();
    }} catch (e) {{ alert('Could not mark: ' + e.message); }}
}}
async function harvestDrills() {{
    try {{
        const r = await fetch('/api/drill/harvest', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{subject_id: window.APP.subject_id}})
        }});
        const data = await r.json();
        if (!data.ok) throw new Error(data.error || 'failed');
        location.reload();
    }} catch (e) {{ alert('Could not refresh drills: ' + e.message); }}
}}
</script>
__SEARCH_PALETTE__
</body></html>"""
    return page.replace("__SEARCH_PALETTE__", SEARCH_PALETTE_HTML)
