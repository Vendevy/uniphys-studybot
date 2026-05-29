"""Study roadmap — module ribbons, recommended next session, upcoming SRS reviews."""

import html as _html

from .search_js import SEARCH_PALETTE_HTML


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def get_roadmap_html(
    subject_name: str,
    subject_id: int,
    subjects: list,
    modules: list,          # [{name, mastered, in_progress, not_started, total, mastery_pct}]
    weakest: list,          # [{topic_id, title, mastery_pct, module}]
    review_groups: dict,    # {"overdue": [...], "today": [...], "this_week": [...]}
    practice_counts: dict | None = None,  # {"derivation": {total, due}, ...}
) -> str:
    subject_options = "".join(
        f'<option value="{s["id"]}"{" selected" if s["id"] == subject_id else ""}>{_esc(s["name"])}</option>'
        for s in subjects
    )

    def ribbon(mod):
        total = max(mod["total"], 1)
        m_pct = mod["mastered"] / total * 100
        ip_pct = mod["in_progress"] / total * 100
        ns_pct = mod["not_started"] / total * 100
        avg_pct = mod.get("mastery_pct", 0)
        return f"""
            <div class="ribbon">
                <div class="ribbon-head">
                    <span class="ribbon-name">{_esc(mod['name'])}</span>
                    <span class="ribbon-pct">{avg_pct:.0f}%</span>
                </div>
                <div class="ribbon-bar">
                    <div class="bar-mastered" style="width:{m_pct:.1f}%"></div>
                    <div class="bar-progress" style="width:{ip_pct:.1f}%"></div>
                    <div class="bar-not" style="width:{ns_pct:.1f}%"></div>
                </div>
                <div class="ribbon-meta">
                    <span><strong>{mod['mastered']}</strong> mastered</span>
                    <span><strong>{mod['in_progress']}</strong> in progress</span>
                    <span><strong>{mod['not_started']}</strong> not started</span>
                </div>
            </div>
        """

    ribbons_html = "".join(ribbon(m) for m in modules) if modules else '<p class="empty">No modules yet.</p>'

    def weak_row(t):
        return f"""
            <a class="weak-row" href="/learn?subject={subject_id}&topic={t['topic_id']}">
                <span class="weak-title">{_esc(t['title'])}</span>
                <span class="weak-module">{_esc(t['module'])}</span>
                <span class="weak-pct">{t['mastery_pct']:.0f}%</span>
            </a>
        """
    weakest_html = "".join(weak_row(t) for t in weakest) if weakest else '<p class="empty-sm">Everything is in good shape.</p>'

    def review_section(label, items):
        if not items:
            return f'<div class="review-bucket"><h4>{_esc(label)}</h4><p class="empty-sm">None.</p></div>'
        rows = "".join(
            f'<a class="review-row" href="/learn?subject={subject_id}&topic={t["topic_id"]}">'
            f'<span>{_esc(t["title"])}</span>'
            f'<span class="review-due">{_esc(t.get("next_review", "") or "")}</span>'
            f'</a>'
            for t in items
        )
        return f'<div class="review-bucket"><h4>{_esc(label)} <span class="count">{len(items)}</span></h4>{rows}</div>'

    reviews_html = (
        review_section("Overdue", review_groups.get("overdue", []))
        + review_section("Due today", review_groups.get("today", []))
        + review_section("This week", review_groups.get("this_week", []))
    )

    pc = practice_counts or {}
    _PC_LABEL = {"derivation": "Derivations", "misconception": "Misconceptions", "sanity_check": "Sanity checks"}
    if any(pc.get(k, {}).get("total") for k in _PC_LABEL):
        pc_rows = "".join(
            f'<a class="review-row" href="/review?subject={subject_id}">'
            f'<span>{_esc(_PC_LABEL[k])}</span>'
            f'<span class="review-due">{pc.get(k, {}).get("due", 0)} due / {pc.get(k, {}).get("total", 0)}</span></a>'
            for k in _PC_LABEL if pc.get(k, {}).get("total")
        )
        practice_html = f'<div class="review-bucket"><h4>Active practice</h4>{pc_rows}</div>'
    else:
        practice_html = ('<div class="review-bucket"><h4>Active practice</h4>'
                         f'<p class="empty-sm">Generate derivations &amp; drills from <a href="/formulas?subject={subject_id}" style="color:#a5b4fc">Formulas</a>.</p></div>')

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Roadmap — UniPhys</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:'Inter',-apple-system,sans-serif; background:#0a0a0a; color:#e4e4e7;
    min-height:100vh; line-height:1.55; -webkit-font-smoothing:antialiased; }}
.header {{ position:sticky; top:0; z-index:50;
    background:rgba(10,10,10,0.9); backdrop-filter:blur(12px);
    border-bottom:1px solid rgba(255,255,255,0.06); }}
.header-inner {{ max-width:1100px; margin:0 auto; padding:14px 24px;
    display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
.header-left h1 {{ font-size:15px; font-weight:600; }}
.header-left p {{ font-size:12px; color:#71717a; margin-top:2px; }}
.subject-select {{ background:#18181b; border:1px solid rgba(255,255,255,0.06);
    color:#e4e4e7; padding:7px 12px; border-radius:6px; font-family:inherit; font-size:13px; outline:none; }}
.header-actions {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; }}
.btn {{ display:inline-flex; align-items:center; padding:7px 14px; border-radius:6px;
    border:1px solid rgba(255,255,255,0.06); background:#18181b; color:#a1a1aa;
    font-family:inherit; font-size:12px; font-weight:500; text-decoration:none; cursor:pointer;
    transition:all 0.15s; }}
.btn:hover {{ background:#27272a; color:#e4e4e7; }}
.container {{ max-width:1100px; margin:0 auto; padding:32px 24px 80px; display:grid;
    grid-template-columns:1fr 320px; gap:32px; }}
@media (max-width:880px) {{ .container {{ grid-template-columns:1fr; }} }}
section h2 {{ font-size:11px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.08em; color:#71717a; margin-bottom:14px; }}
.ribbon {{ background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.06);
    border-radius:10px; padding:16px 18px; margin-bottom:12px; }}
.ribbon-head {{ display:flex; justify-content:space-between; align-items:baseline;
    margin-bottom:10px; }}
.ribbon-name {{ font-size:14px; font-weight:600; color:#e4e4e7; }}
.ribbon-pct {{ font-size:13px; font-weight:600; color:#a5b4fc; font-variant-numeric:tabular-nums; }}
.ribbon-bar {{ height:8px; border-radius:4px; overflow:hidden; display:flex; background:#18181b; }}
.bar-mastered {{ background:#22c55e; }}
.bar-progress {{ background:#eab308; }}
.bar-not {{ background:#27272a; }}
.ribbon-meta {{ display:flex; gap:18px; margin-top:10px; font-size:11px; color:#71717a; }}
.ribbon-meta strong {{ color:#e4e4e7; font-weight:600; font-variant-numeric:tabular-nums; }}
.weak-section, .review-section {{ background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.06);
    border-radius:10px; padding:16px 18px; }}
.weak-row {{ display:grid; grid-template-columns:1fr auto auto; gap:12px;
    padding:10px 12px; border-radius:6px; text-decoration:none; color:#d4d4d8;
    align-items:center; transition:background 0.1s; }}
.weak-row:hover {{ background:rgba(99,102,241,0.1); }}
.weak-title {{ font-size:13px; }}
.weak-module {{ font-size:11px; color:#71717a; }}
.weak-pct {{ font-size:12px; font-weight:600; color:#ef4444; font-variant-numeric:tabular-nums; }}
.review-bucket {{ margin-bottom:18px; }}
.review-bucket:last-child {{ margin-bottom:0; }}
.review-bucket h4 {{ font-size:11px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.06em; color:#a1a1aa; margin-bottom:8px;
    display:flex; align-items:center; gap:8px; }}
.review-bucket .count {{ background:#27272a; padding:1px 6px; border-radius:10px;
    font-size:10px; color:#a1a1aa; font-weight:500; }}
.review-row {{ display:flex; justify-content:space-between; gap:8px;
    padding:6px 10px; border-radius:4px; text-decoration:none;
    color:#d4d4d8; font-size:12px; transition:background 0.1s; }}
.review-row:hover {{ background:rgba(99,102,241,0.1); }}
.review-due {{ color:#71717a; font-size:11px; }}
.empty, .empty-sm {{ color:#52525b; font-size:12px; text-align:center; padding:16px 8px; }}
.empty-sm {{ padding:6px; }}
</style>
</head><body>
<div class="header"><div class="header-inner">
    <div class="header-left"><h1>Roadmap</h1><p>{_esc(subject_name)}</p></div>
    <div class="header-actions">
        <select class="subject-select" onchange="location.href='/roadmap?subject='+this.value">{subject_options}</select>
        <a href="/?subject={subject_id}" class="btn">Dashboard</a>
        <a href="/learn?subject={subject_id}" class="btn">Learn</a>
        <a href="/study?subject={subject_id}" class="btn">Study</a>
        <a href="/notebook?subject={subject_id}" class="btn">Notebook</a>
        <a href="/formulas?subject={subject_id}" class="btn">Formulas</a>
        <a href="/review?subject={subject_id}" class="btn">Review</a>
    </div>
</div></div>
<div class="container">
    <div class="col-main">
        <section>
            <h2>Modules — weakest first</h2>
            {ribbons_html}
        </section>
        <section style="margin-top:32px;">
            <h2>Weakest topics</h2>
            <div class="weak-section">{weakest_html}</div>
        </section>
    </div>
    <div class="col-side">
        <section>
            <h2>Upcoming reviews</h2>
            <div class="review-section">{reviews_html}</div>
        </section>
        <section style="margin-top:32px;">
            <h2>Active practice</h2>
            <div class="review-section">{practice_html}</div>
        </section>
    </div>
</div>
<script>window.APP = {{subject_id: {subject_id}}};</script>
__SEARCH_PALETTE__
</body></html>"""
    return page.replace("__SEARCH_PALETTE__", SEARCH_PALETTE_HTML)
