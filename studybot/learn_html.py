"""Learn tab — 3-pane lesson layout.

- Left rail: collapsible topic tree (module → group → leaf) with mastery dots
  and a "lesson generated" indicator.
- Center pane: rich lesson view fetched from /api/learn/lesson/{id}, with
  KaTeX-rendered equations + worked examples + pitfalls + intuition. Has
  Generate / Re-generate buttons for on-demand creation via Claude CLI.
- Right rail: references panel (Feynman/HRK/...), prerequisites (parent +
  siblings), recent attempts, consolidation notes, compact PDF list.

PDF viewer modal carries the page-persistence work from task 3.
"""

import html as _html
import json as _json

from .search_js import SEARCH_PALETTE_HTML


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def _mastery_color(score: float) -> str:
    pct = score * 100 if score <= 1.0 else score
    if pct >= 70:
        return "#22c55e"
    if pct >= 30:
        return "#eab308"
    if pct > 0:
        return "#ef4444"
    return "#3f3f46"


def _render_tree(roots: list, selected_id: int | None) -> str:
    """Render the collapsible topic tree (depth 0/1/2)."""
    if not roots:
        return '<p class="empty-state">No topics loaded.</p>'

    def render_leaf(leaf: dict) -> str:
        sel = " selected" if selected_id == leaf["id"] else ""
        color = _mastery_color(leaf["mastery"])
        learned_cls = " learned" if leaf["learned"] else ""
        gen_marker = '<span class="lesson-marker" title="Lesson generated">•</span>' if leaf["has_lesson"] else ""
        return (
            f'<a class="tree-leaf{sel}{learned_cls}" '
            f'data-topic-id="{leaf["id"]}" '
            f'onclick="selectTopic({leaf["id"]}); return false;" '
            f'href="#topic-{leaf["id"]}">'
            f'<span class="mastery-dot" style="background:{color}"></span>'
            f'<span class="tree-leaf-title">{_esc(leaf["title"])}</span>'
            f'{gen_marker}'
            f'</a>'
        )

    def render_group(group: dict) -> str:
        if not group.get("children"):
            return ""
        leaves_html = "".join(render_leaf(l) for l in group["children"])
        return (
            f'<div class="tree-group" data-group-id="{group["id"]}">'
            f'<div class="tree-group-title">{_esc(group["title"])}</div>'
            f'<div class="tree-group-children">{leaves_html}</div>'
            f'</div>'
        )

    def render_module(module: dict) -> str:
        groups_html = "".join(render_group(g) for g in module.get("children", []))
        return (
            f'<details class="tree-module" data-module-id="{module["id"]}" open>'
            f'<summary class="tree-module-summary">'
            f'<span class="tree-module-code">{_esc(module["code"])}</span>'
            f'<span class="tree-module-title">{_esc(module["title"].split(" — ")[-1] if " — " in module["title"] else module["title"])}</span>'
            f'</summary>'
            f'<div class="tree-module-children">{groups_html}</div>'
            f'</details>'
        )

    return "".join(render_module(m) for m in roots)


def get_learn_html(
    subject_name: str,
    subject_id: int,
    subjects: list,
    roots: list,
    pdfs: list,
    *,
    initial_topic_id: int | None = None,
) -> str:
    """Render the Learn tab page."""

    # Auto-pick a sensible default selection if none specified: first leaf with no lesson yet
    if initial_topic_id is None:
        for m in roots:
            for g in m.get("children", []):
                for l in g.get("children", []):
                    initial_topic_id = l["id"]
                    break
                if initial_topic_id:
                    break
            if initial_topic_id:
                break

    tree_html = _render_tree(roots, initial_topic_id)

    pdf_list_html = ""
    for pdf in pdfs:
        pdf_list_html += (
            f'<div class="pdf-row" data-pdf-id="{pdf["id"]}">'
            f'<span class="pdf-name" title="{_esc(pdf["filename"])}">{_esc(pdf["filename"])}</span>'
            f'<div class="pdf-actions">'
            f'<button class="btn btn-xs" onclick="viewPDF({pdf["id"]})">View</button>'
            f'<button class="btn btn-xs btn-danger" onclick="deletePDF({pdf["id"]})">×</button>'
            f'</div>'
            f'</div>'
        )
    if not pdf_list_html:
        pdf_list_html = '<p class="empty-state-sm">No PDFs uploaded.</p>'

    subject_options = "".join(
        f'<option value="{s["id"]}"{" selected" if s["id"] == subject_id else ""}>{_esc(s["name"])}</option>'
        for s in subjects
    )

    # Counts for the header progress strip
    all_leaves = []
    for m in roots:
        for g in m.get("children", []):
            all_leaves.extend(g.get("children", []))
    total_leaves = len(all_leaves)
    learned_count = sum(1 for l in all_leaves if l["learned"])
    lessons_count = sum(1 for l in all_leaves if l["has_lesson"])

    init_payload = _json.dumps({
        "subject_id": subject_id,
        "initial_topic_id": initial_topic_id,
    })

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Learn — UniPhys</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.css">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/contrib/auto-render.min.js"
        onload="renderMathInElement(document.body, {{delimiters: [
          {{left: '$$', right: '$$', display: true}},
          {{left: '$', right: '$', display: false}},
          {{left: '\\\\(', right: '\\\\)', display: false}},
          {{left: '\\\\[', right: '\\\\]', display: true}}
        ]}})"></script>
<style>
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
body {{
    font-family:'Inter',-apple-system,BlinkMacSystemFont,'Segoe UI',system-ui,sans-serif;
    background:#0a0a0a; color:#e4e4e7; line-height:1.55;
    -webkit-font-smoothing:antialiased;
    height:100vh; overflow:hidden;
    display:flex; flex-direction:column;
}}
.header {{
    flex-shrink:0;
    background:rgba(10,10,10,0.95); backdrop-filter:blur(12px);
    border-bottom:1px solid rgba(255,255,255,0.06);
    z-index:50;
}}
.header-inner {{
    padding:12px 20px;
    display:flex; align-items:center; justify-content:space-between; gap:12px;
}}
.header-left h1 {{ font-size:15px; font-weight:600; letter-spacing:-0.01em; }}
.header-left p {{ font-size:12px; color:#71717a; margin-top:2px; }}
.header-actions {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; }}
.header-stats {{ display:flex; gap:16px; padding:0 8px; font-size:12px; color:#71717a; }}
.header-stats strong {{ color:#e4e4e7; font-weight:600; font-variant-numeric:tabular-nums; }}
.subject-select {{
    background:#18181b; border:1px solid rgba(255,255,255,0.06);
    color:#a1a1aa; padding:6px 10px; border-radius:6px;
    font-family:inherit; font-size:12px; cursor:pointer; outline:none;
}}
.btn {{
    display:inline-flex; align-items:center; gap:6px;
    padding:7px 14px; border-radius:6px;
    border:1px solid rgba(255,255,255,0.06);
    font-family:inherit; font-size:12px; font-weight:500; cursor:pointer;
    background:#18181b; color:#a1a1aa; text-decoration:none;
    transition:background 0.15s, border-color 0.15s, color 0.15s;
}}
.btn:hover {{ background:#27272a; border-color:rgba(255,255,255,0.12); color:#e4e4e7; }}
.btn-sm {{ padding:5px 10px; font-size:11px; }}
.btn-xs {{ padding:3px 8px; font-size:11px; }}
.btn-primary {{ background:#6366f1; color:#fff; border-color:#6366f1; }}
.btn-primary:hover {{ background:#4f46e5; border-color:#4f46e5; color:#fff; }}
.btn-danger {{ background:rgba(239,68,68,0.12); color:#ef4444; border-color:rgba(239,68,68,0.2); }}
.btn-danger:hover {{ background:rgba(239,68,68,0.2); color:#f87171; }}

.layout {{
    flex:1;
    display:grid;
    grid-template-columns:280px 1fr 320px;
    min-height:0;
    overflow:hidden;
}}

/* Left rail — tree */
.rail-left {{
    border-right:1px solid rgba(255,255,255,0.06);
    overflow-y:auto;
    padding:16px 8px;
    background:rgba(255,255,255,0.01);
}}
.tree-module {{ margin-bottom:8px; }}
.tree-module-summary {{
    list-style:none; cursor:pointer;
    padding:8px 10px; border-radius:6px;
    display:flex; align-items:center; gap:8px;
    font-size:12px; color:#a1a1aa;
}}
.tree-module-summary::-webkit-details-marker {{ display:none; }}
.tree-module-summary::before {{ content:"▸"; font-size:9px; color:#52525b; transition:transform 0.15s; }}
.tree-module[open] > .tree-module-summary::before {{ transform:rotate(90deg); }}
.tree-module-summary:hover {{ background:rgba(255,255,255,0.03); color:#e4e4e7; }}
.tree-module-code {{ font-weight:600; color:#e4e4e7; }}
.tree-module-title {{ font-weight:400; }}
.tree-module-children {{ padding:4px 0 8px 18px; }}
.tree-group-title {{
    font-size:10px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.05em; color:#52525b;
    padding:8px 10px 4px;
}}
.tree-group-children {{ display:flex; flex-direction:column; gap:1px; }}
.tree-leaf {{
    display:flex; align-items:center; gap:8px;
    padding:6px 10px; border-radius:4px;
    font-size:12px; color:#d4d4d8; cursor:pointer;
    text-decoration:none;
    transition:background 0.1s;
}}
.tree-leaf:hover {{ background:rgba(255,255,255,0.04); color:#fff; }}
.tree-leaf.selected {{ background:rgba(99,102,241,0.15); color:#a5b4fc; }}
.tree-leaf.learned .tree-leaf-title {{ color:#71717a; text-decoration:line-through; }}
.mastery-dot {{
    width:6px; height:6px; border-radius:50%; flex-shrink:0;
}}
.tree-leaf-title {{ flex:1; line-height:1.4; }}
.lesson-marker {{ color:#6366f1; font-size:14px; line-height:1; }}

/* Center pane — lesson */
.pane-center {{
    overflow-y:auto;
    padding:32px 40px 80px;
}}
.lesson-header {{
    display:flex; justify-content:space-between; align-items:flex-start;
    gap:16px; margin-bottom:24px;
    padding-bottom:16px; border-bottom:1px solid rgba(255,255,255,0.06);
}}
.lesson-title h2 {{ font-size:24px; font-weight:600; letter-spacing:-0.02em; margin-bottom:4px; }}
.lesson-title .lesson-meta {{ font-size:12px; color:#71717a; }}
.lesson-actions {{ display:flex; gap:8px; align-items:center; }}
.learned-toggle {{
    display:flex; align-items:center; gap:6px;
    font-size:12px; color:#a1a1aa; cursor:pointer; user-select:none;
}}
.learned-toggle input {{ width:14px; height:14px; accent-color:#6366f1; cursor:pointer; }}

.empty-lesson {{
    text-align:center; padding:64px 24px;
    color:#71717a;
}}
.empty-lesson h3 {{ font-size:16px; font-weight:500; color:#a1a1aa; margin-bottom:8px; }}
.empty-lesson p {{ font-size:13px; margin-bottom:20px; max-width:400px; margin-left:auto; margin-right:auto; }}

.section {{
    margin-bottom:32px;
}}
.section-title {{
    font-size:11px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.08em; color:#71717a;
    margin-bottom:12px;
}}
.section-body {{
    font-size:14px; color:#d4d4d8; line-height:1.7;
}}
.section-body p {{ margin-bottom:12px; }}
.section-body ul, .section-body ol {{ padding-left:24px; margin-bottom:12px; }}
.section-body li {{ margin-bottom:6px; }}
.section-body strong {{ color:#fff; font-weight:600; }}
.section-body code {{
    background:rgba(255,255,255,0.06); padding:1px 6px; border-radius:4px;
    font-family:'JetBrains Mono',monospace; font-size:12px;
}}
.spoiler-section {{
    margin-bottom:32px;
}}
.spoiler-section summary {{
    list-style:none; cursor:pointer; user-select:none;
    font-size:11px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.08em; color:#71717a;
    margin-bottom:0; display:flex; align-items:center; gap:6px;
}}
.spoiler-section summary::-webkit-details-marker {{ display:none; }}
.spoiler-section summary::before {{
    content:"▸"; font-size:9px; color:#52525b; transition:transform 0.15s; flex-shrink:0;
}}
.spoiler-section[open] > summary::before {{ transform:rotate(90deg); }}
.spoiler-section summary:hover {{ color:#a1a1aa; }}
.spoiler-section .section-body {{ margin-top:12px; }}

.equations {{ display:flex; flex-direction:column; gap:12px; }}
.eq-card {{
    background:rgba(255,255,255,0.02);
    border:1px solid rgba(255,255,255,0.06);
    border-radius:8px;
    padding:14px 16px;
}}
.eq-name {{ font-size:12px; font-weight:600; color:#a5b4fc; margin-bottom:8px; }}
.eq-latex {{ font-size:15px; margin:8px 0; }}
.eq-vars {{
    display:flex; flex-wrap:wrap; gap:8px 16px;
    margin-top:10px; padding-top:10px;
    border-top:1px solid rgba(255,255,255,0.04);
    font-size:12px; color:#a1a1aa;
}}
.eq-var-sym {{ color:#e4e4e7; font-weight:500; }}

.spinner {{
    display:inline-block; width:14px; height:14px;
    border:2px solid rgba(255,255,255,0.1); border-top-color:#6366f1;
    border-radius:50%; animation:spin 0.7s linear infinite;
}}
@keyframes spin {{ to {{ transform:rotate(360deg); }} }}

/* Right rail */
.rail-right {{
    border-left:1px solid rgba(255,255,255,0.06);
    overflow-y:auto;
    padding:20px 16px;
    background:rgba(255,255,255,0.01);
    display:flex; flex-direction:column; gap:18px;
}}
.rail-card {{
    background:rgba(255,255,255,0.02);
    border:1px solid rgba(255,255,255,0.06);
    border-radius:8px;
    padding:12px 14px;
}}
.rail-card h4 {{
    font-size:10px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.08em; color:#71717a;
    margin-bottom:10px;
}}
.ref-list {{ display:flex; flex-direction:column; gap:6px; font-size:12px; }}
.ref-list a, .ref-list span {{ color:#a5b4fc; text-decoration:none; }}
.ref-list a:hover {{ text-decoration:underline; }}
.ref-list .ref-empty {{ color:#52525b; font-style:italic; }}
.prereq-list {{ display:flex; flex-wrap:wrap; gap:6px; }}
.prereq-chip {{
    font-size:11px; padding:3px 8px; border-radius:4px;
    background:rgba(99,102,241,0.1); color:#a5b4fc;
    cursor:pointer; border:none;
    font-family:inherit;
}}
.prereq-chip:hover {{ background:rgba(99,102,241,0.2); color:#fff; }}
.attempts-list, .notes-list {{ display:flex; flex-direction:column; gap:8px; font-size:12px; }}
.attempt-row {{
    display:flex; justify-content:space-between; gap:8px;
    color:#a1a1aa; line-height:1.4;
}}
.attempt-score {{ font-weight:600; font-variant-numeric:tabular-nums; }}
.note-row {{
    color:#d4d4d8; line-height:1.5;
    border-left:2px solid rgba(99,102,241,0.4); padding-left:8px;
}}
.empty-state, .empty-state-sm {{
    color:#52525b; font-size:12px; text-align:center; padding:16px 8px;
}}
.empty-state-sm {{ padding:6px; font-size:11px; }}
.pdf-row {{
    display:flex; justify-content:space-between; align-items:center; gap:8px;
    padding:6px 8px; border-radius:4px;
    transition:background 0.1s;
}}
.pdf-row:hover {{ background:rgba(255,255,255,0.03); }}
.pdf-name {{
    flex:1; font-size:12px; color:#d4d4d8;
    overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
}}
.pdf-actions {{ display:flex; gap:4px; flex-shrink:0; }}
.pdf-upload-wrap {{ margin-top:8px; }}
.pdf-upload-wrap input[type="file"] {{ display:none; }}

/* PDF modal */
.pdf-viewer-modal {{
    position:fixed; inset:0;
    background:rgba(0,0,0,0.85); display:flex;
    align-items:center; justify-content:center; z-index:1000;
}}
.modal-content {{
    background:#0a0a0a; border:1px solid rgba(255,255,255,0.06);
    border-radius:12px; width:92%; height:92%;
    display:flex; flex-direction:column; overflow:hidden;
}}
.modal-header {{
    display:flex; justify-content:space-between; align-items:center;
    padding:12px 18px;
    border-bottom:1px solid rgba(255,255,255,0.06);
}}
.modal-header h3 {{ font-size:14px; font-weight:600; flex:1; min-width:0;
    overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
.modal-close {{
    background:none; border:none; font-size:24px;
    color:#71717a; cursor:pointer; padding:0;
    width:32px; height:32px;
    display:flex; align-items:center; justify-content:center;
}}
.modal-close:hover {{ color:#e4e4e7; }}
.modal-body {{ flex:1; overflow:hidden; }}
.modal-body iframe {{ width:100%; height:100%; border:none; }}

@media (max-width:1100px) {{
    .layout {{ grid-template-columns:240px 1fr; }}
    .rail-right {{ display:none; }}
}}
@media (max-width:760px) {{
    .layout {{ grid-template-columns:1fr; }}
    .rail-left {{ display:none; }}
}}
</style>
</head><body>
<div class="header">
    <div class="header-inner">
        <div class="header-left">
            <h1>Learn</h1>
            <p>{_esc(subject_name)}</p>
        </div>
        <div class="header-stats">
            <span><strong id="stat-learned">{learned_count}</strong> / {total_leaves} learned</span>
            <span><strong id="stat-lessons">{lessons_count}</strong> / {total_leaves} lessons</span>
        </div>
        <div class="header-actions">
            <select class="subject-select" onchange="location.href='/learn?subject='+this.value">{subject_options}</select>
            <a href="/?subject={subject_id}" class="btn">Dashboard</a>
            <a href="/study?subject={subject_id}" class="btn">Study</a>
            <a href="/notebook?subject={subject_id}" class="btn">Notebook</a>
            <a href="/formulas?subject={subject_id}" class="btn">Formulas</a>
            <a href="/roadmap?subject={subject_id}" class="btn">Roadmap</a>
            <a href="/review?subject={subject_id}" class="btn">Review</a>
        </div>
    </div>
</div>

<div class="layout">
    <aside class="rail-left">
        {tree_html}
    </aside>

    <main class="pane-center" id="pane-center">
        <div class="empty-lesson">
            <h3>Pick a topic to start</h3>
            <p>Select any topic from the left rail to view its lesson.</p>
        </div>
    </main>

    <aside class="rail-right" id="rail-right">
        <div class="rail-card">
            <h4>Select a topic</h4>
            <p class="empty-state-sm">Topic details appear here.</p>
        </div>
    </aside>
</div>

<div class="pdf-viewer-modal" id="pdf-viewer-modal" style="display:none;">
    <div class="modal-content">
        <div class="modal-header">
            <h3 id="pdf-viewer-title">PDF Viewer</h3>
            <div style="display:flex;align-items:center;gap:8px;">
                <span id="pdf-saved-page" style="font-size:12px;color:#71717a;"></span>
                <button class="btn btn-sm" onclick="savePDFPosition()" title="Remember current page (prompts you)">Save position</button>
                <button class="modal-close" onclick="closePDFViewer()" title="Close (uses last saved position next time)">&times;</button>
            </div>
        </div>
        <div class="modal-body">
            <iframe id="pdf-viewer-frame" src="" frameborder="0"></iframe>
        </div>
    </div>
</div>

<script>
const APP = {init_payload};
const SUBJECT_ID = APP.subject_id;
let currentTopicId = APP.initial_topic_id;

function renderMath(el) {{
    if (window.renderMathInElement) {{
        try {{
            window.renderMathInElement(el, {{
                delimiters: [
                    {{left: '$$', right: '$$', display: true}},
                    {{left: '$', right: '$', display: false}},
                    {{left: '\\\\(', right: '\\\\)', display: false}},
                    {{left: '\\\\[', right: '\\\\]', display: true}}
                ]
            }});
        }} catch (e) {{ console.warn('katex failed', e); }}
    }}
}}

function esc(s) {{
    return String(s == null ? '' : s)
        .replace(/&/g, '&amp;').replace(/</g, '&lt;')
        .replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}}

function mdToHtml(md) {{
    // Very light markdown: paragraphs, bullets, bold, inline code. KaTeX handles math.
    if (!md) return '';
    const lines = md.split('\\n');
    let html = '';
    let inList = false;
    let para = [];
    function flushPara() {{
        if (para.length) {{
            html += '<p>' + para.join(' ') + '</p>';
            para = [];
        }}
    }}
    for (let raw of lines) {{
        const line = raw.replace(/\\*\\*([^*]+)\\*\\*/g, '<strong>$1</strong>')
                        .replace(/`([^`]+)`/g, '<code>$1</code>');
        if (/^\\s*[-*]\\s+/.test(line)) {{
            flushPara();
            if (!inList) {{ html += '<ul>'; inList = true; }}
            html += '<li>' + line.replace(/^\\s*[-*]\\s+/, '') + '</li>';
        }} else if (/^\\s*\\d+\\.\\s+/.test(line)) {{
            flushPara();
            if (!inList) {{ html += '<ol>'; inList = true; }}
            html += '<li>' + line.replace(/^\\s*\\d+\\.\\s+/, '') + '</li>';
        }} else if (line.trim() === '') {{
            if (inList) {{ html += '</ul>'; inList = false; }}
            flushPara();
        }} else {{
            if (inList) {{ html += '</ul>'; inList = false; }}
            para.push(line);
        }}
    }}
    flushPara();
    if (inList) html += '</ul>';
    return html;
}}

async function selectTopic(topicId) {{
    currentTopicId = topicId;
    document.querySelectorAll('.tree-leaf').forEach(el => {{
        el.classList.toggle('selected', Number(el.dataset.topicId) === topicId);
    }});
    history.replaceState(null, '', `/learn?subject=${{SUBJECT_ID}}&topic=${{topicId}}`);
    // Fire both in parallel; render as each resolves.
    loadLesson(topicId);
    loadTopicDetail(topicId);
}}

async function loadLesson(topicId) {{
    const pane = document.getElementById('pane-center');
    pane.innerHTML = '<div class="empty-lesson"><div class="spinner"></div></div>';
    try {{
        const r = await fetch(`/api/learn/lesson/${{topicId}}`);
        const data = await r.json();
        if (!data.ok) throw new Error(data.error || 'lesson fetch failed');
        if (currentTopicId !== topicId) return;
        renderLesson(topicId, data.lesson);
    }} catch (e) {{
        pane.innerHTML = '<div class="empty-lesson"><h3>Failed to load lesson</h3><p>' + esc(e.message) + '</p></div>';
    }}
}}

async function loadTopicDetail(topicId) {{
    const rail = document.getElementById('rail-right');
    rail.innerHTML = '<div class="rail-card"><div class="spinner"></div></div>';
    try {{
        const r = await fetch(`/api/learn/topic-detail/${{topicId}}`);
        const data = await r.json();
        if (!data.ok) throw new Error(data.error || 'detail fetch failed');
        if (currentTopicId !== topicId) return;
        renderRightRail(data);
    }} catch (e) {{
        rail.innerHTML = '<div class="rail-card"><h4>Error</h4><p class="empty-state-sm">' + esc(e.message) + '</p></div>';
    }}
}}

function renderLesson(topicId, lesson) {{
    const pane = document.getElementById('pane-center');
    const leafEl = document.querySelector(`.tree-leaf[data-topic-id="${{topicId}}"]`);
    const topicTitle = leafEl ? leafEl.querySelector('.tree-leaf-title').textContent : 'Topic';
    const isLearned = leafEl ? leafEl.classList.contains('learned') : false;

    if (!lesson) {{
        pane.innerHTML = `
            <div class="lesson-header">
                <div class="lesson-title">
                    <h2>${{esc(topicTitle)}}</h2>
                    <div class="lesson-meta">No lesson generated yet</div>
                </div>
                <div class="lesson-actions">
                    <label class="learned-toggle">
                        <input type="checkbox" ${{isLearned ? 'checked' : ''}} onchange="toggleLearned(${{topicId}}, this.checked)">
                        Mark as learned
                    </label>
                </div>
            </div>
            <div class="empty-lesson">
                <h3>Generate a lesson</h3>
                <p>Claude will write a concept overview, key equations, worked examples, common pitfalls, and a short intuition section for this topic. Cached after first run.</p>
                <button class="btn btn-primary" onclick="generateLesson(${{topicId}}, false)">Generate lesson</button>
            </div>`;
        return;
    }}

    const eqHtml = (lesson.equations || []).map(eq => {{
        const vars = eq.vars && Object.keys(eq.vars).length
            ? '<div class="eq-vars">' + Object.entries(eq.vars).map(([k, v]) =>
                `<span><span class="eq-var-sym">$${{esc(k)}}$</span> = ${{esc(v)}}</span>`).join('') + '</div>'
            : '';
        return `<div class="eq-card">
            <div class="eq-name">${{esc(eq.name)}}</div>
            <div class="eq-latex">$$${{eq.latex}}$$</div>
            ${{vars}}
        </div>`;
    }}).join('');

    pane.innerHTML = `
        <div class="lesson-header">
            <div class="lesson-title">
                <h2>${{esc(topicTitle)}}</h2>
                <div class="lesson-meta">Lesson generated ${{esc(lesson.generated_at || '')}} · ${{esc(lesson.model || '')}}</div>
            </div>
            <div class="lesson-actions">
                <label class="learned-toggle">
                    <input type="checkbox" ${{isLearned ? 'checked' : ''}} onchange="toggleLearned(${{topicId}}, this.checked)">
                    Learned
                </label>
                <button class="btn btn-sm" onclick="generateLesson(${{topicId}}, true)">Re-generate</button>
            </div>
        </div>
        ${{lesson.concept_md ? `<section class="section">
            <h3 class="section-title">Concept</h3>
            <div class="section-body">${{mdToHtml(lesson.concept_md)}}</div>
        </section>` : ''}}
        ${{eqHtml ? `<section class="section">
            <h3 class="section-title">Key equations</h3>
            <div class="equations">${{eqHtml}}</div>
        </section>` : ''}}
        ${{lesson.worked_examples_md ? `<details class="spoiler-section">
            <summary>Worked examples</summary>
            <div class="section-body">${{mdToHtml(lesson.worked_examples_md)}}</div>
        </details>` : ''}}
        ${{lesson.pitfalls_md ? `<section class="section">
            <h3 class="section-title">Common pitfalls</h3>
            <div class="section-body">${{mdToHtml(lesson.pitfalls_md)}}</div>
        </section>` : ''}}
        ${{lesson.intuition_md ? `<section class="section">
            <h3 class="section-title">Intuition</h3>
            <div class="section-body">${{mdToHtml(lesson.intuition_md)}}</div>
        </section>` : ''}}
    `;
    renderMath(pane);
}}

async function generateLesson(topicId, force) {{
    const pane = document.getElementById('pane-center');
    const btn = pane.querySelector('button');
    if (btn) {{ btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> Generating…'; }}
    const url = `/api/learn/lesson/${{topicId}}/${{force ? 'regenerate' : 'generate'}}`;
    try {{
        const r = await fetch(url, {{method: 'POST', headers: {{'Content-Type':'application/json'}}, body:'{{}}'}});
        const data = await r.json();
        if (!data.ok) throw new Error(data.error || 'generation failed');
        if (currentTopicId !== topicId) return;
        renderLesson(topicId, data.lesson);
        // Mark in the tree as having a lesson
        const leafEl = document.querySelector(`.tree-leaf[data-topic-id="${{topicId}}"]`);
        if (leafEl && !leafEl.querySelector('.lesson-marker')) {{
            const marker = document.createElement('span');
            marker.className = 'lesson-marker';
            marker.title = 'Lesson generated';
            marker.textContent = '•';
            leafEl.appendChild(marker);
            const el = document.getElementById('stat-lessons');
            if (el) el.textContent = String(Number(el.textContent) + 1);
        }}
    }} catch (e) {{
        alert('Generation failed: ' + e.message);
        if (btn) {{ btn.disabled = false; btn.textContent = force ? 'Re-generate' : 'Generate lesson'; }}
    }}
}}

function renderRightRail(d) {{
    const rail = document.getElementById('rail-right');
    const refs = d.references || {{}};
    const refList = [];
    if (refs.feynman) {{
        if (refs.feynman_url) refList.push(`<a href="${{esc(refs.feynman_url)}}" target="_blank">Feynman ${{esc(refs.feynman)}}</a>`);
        else refList.push(`<span>Feynman ${{esc(refs.feynman)}}</span>`);
    }}
    if (refs.hrk) refList.push(`<span>HRK ch. ${{esc(refs.hrk)}}</span>`);
    if (refs.riley) refList.push(`<span>Riley ${{esc(refs.riley)}}</span>`);
    if (refs.sadri) refList.push(`<span>Sadri ${{esc(refs.sadri)}}</span>`);
    if (refs.boas) refList.push(`<span>Boas ${{esc(refs.boas)}}</span>`);
    if (refs.other) refList.push(`<span>${{esc(refs.other)}}</span>`);
    const refsHtml = refList.length ? refList.join('') : '<span class="ref-empty">No references in spec.</span>';

    const prereqHtml = d.parent ? `<button class="prereq-chip" onclick="selectTopic(${{d.parent.id}})">↑ ${{esc(d.parent.title)}}</button>` : '';
    const sibsHtml = (d.siblings || []).slice(0, 8).map(s =>
        `<button class="prereq-chip" onclick="selectTopic(${{s.id}})">${{esc(s.title)}}</button>`).join('');

    const masteryHtml = d.mastery
        ? `<div style="font-size:12px;color:#a1a1aa;">Score: <strong style="color:#e4e4e7">${{(d.mastery.score * 100).toFixed(0)}}%</strong>
           · ease ${{Number(d.mastery.ease).toFixed(2)}} · interval ${{d.mastery.interval_days}}d
           ${{d.mastery.next_review ? ' · next ' + esc(d.mastery.next_review.split('T')[0]) : ''}}</div>`
        : '<p class="empty-state-sm">No attempts yet.</p>';

    const attemptsHtml = (d.attempts || []).length
        ? d.attempts.map(a => `<div class="attempt-row">
            <span>${{esc((a.answered_at || '').split('T')[0])}}</span>
            <span class="attempt-score">${{a.marks_awarded}}/${{a.total_marks}}</span>
        </div>`).join('')
        : '<p class="empty-state-sm">No recent attempts.</p>';

    const notesHtml = (d.notes || []).length
        ? d.notes.slice(0, 5).map(n => `<div class="note-row">${{esc(n.note)}}</div>`).join('')
        : '<p class="empty-state-sm">No notes saved yet.</p>';

    const pdfsHtml = (d.pdfs || []).length
        ? d.pdfs.map(p => `<div class="pdf-row" data-pdf-id="${{p.id}}">
            <span class="pdf-name" title="${{esc(p.filename)}}">${{esc(p.filename)}}</span>
            <div class="pdf-actions">
                <button class="btn btn-xs" onclick="viewPDF(${{p.id}})">View</button>
                <button class="btn btn-xs btn-danger" onclick="deletePDF(${{p.id}})">×</button>
            </div>
        </div>`).join('')
        : '<p class="empty-state-sm">No PDFs uploaded.</p>';

    rail.innerHTML = `
        <div class="rail-card">
            <h4>References</h4>
            <div class="ref-list">${{refsHtml}}</div>
        </div>
        <div class="rail-card">
            <h4>Prerequisites &amp; siblings</h4>
            <div class="prereq-list">${{prereqHtml}}${{sibsHtml || (prereqHtml ? '' : '<span class="ref-empty">Top-level topic.</span>')}}</div>
        </div>
        <div class="rail-card">
            <h4>Mastery</h4>
            ${{masteryHtml}}
        </div>
        <div class="rail-card">
            <h4>Recent attempts</h4>
            <div class="attempts-list">${{attemptsHtml}}</div>
        </div>
        <div class="rail-card">
            <h4>Your notes</h4>
            <div class="notes-list">${{notesHtml}}</div>
        </div>
        <div class="rail-card">
            <h4>Study materials</h4>
            <div>${{pdfsHtml}}</div>
            <div class="pdf-upload-wrap">
                <input type="file" id="pdf-upload" accept=".pdf" multiple onchange="uploadPDFs(this.files)">
                <label for="pdf-upload" class="btn btn-sm btn-primary" style="width:100%;justify-content:center;">Upload PDF</label>
            </div>
        </div>
    `;
}}

async function toggleLearned(topicId, learned) {{
    try {{
        const r = await fetch('/api/learn/toggle', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{subject_id: SUBJECT_ID, topic_id: topicId, learned}})
        }});
        if (!r.ok) throw new Error('toggle failed');
        const leaf = document.querySelector(`.tree-leaf[data-topic-id="${{topicId}}"]`);
        if (leaf) leaf.classList.toggle('learned', !!learned);
        const stat = document.getElementById('stat-learned');
        if (stat) stat.textContent = String(document.querySelectorAll('.tree-leaf.learned').length);
    }} catch (e) {{
        console.error(e);
    }}
}}

async function uploadPDFs(files) {{
    const formData = new FormData();
    formData.append('subject_id', SUBJECT_ID);
    for (let file of files) formData.append('pdfs', file);
    try {{
        const r = await fetch('/api/learn/upload-pdf', {{method:'POST', body:formData}});
        if (!r.ok) throw new Error('upload failed');
        if (currentTopicId) loadTopicDetail(currentTopicId);
    }} catch (e) {{ console.error(e); }}
}}

let currentPdfId = null;
let currentPdfSavedPage = 1;

async function viewPDF(pdfId) {{
    const modal = document.getElementById('pdf-viewer-modal');
    const frame = document.getElementById('pdf-viewer-frame');
    const titleEl = document.getElementById('pdf-viewer-title');
    const savedEl = document.getElementById('pdf-saved-page');
    currentPdfId = pdfId;
    currentPdfSavedPage = 1;
    let meta = null;
    try {{
        const r = await fetch(`/api/learn/pdf/${{pdfId}}/meta`);
        if (r.ok) meta = await r.json();
    }} catch (e) {{ console.warn('pdf meta failed', e); }}
    const page = meta && meta.ok && meta.last_page ? meta.last_page : 1;
    currentPdfSavedPage = page;
    if (titleEl && meta && meta.filename) titleEl.textContent = meta.filename;
    if (savedEl) savedEl.textContent = `last saved page: ${{page}}`;
    frame.src = `/api/learn/pdf/${{pdfId}}#page=${{page}}`;
    modal.style.display = 'flex';
}}

async function savePDFPosition() {{
    if (!currentPdfId) return;
    const frame = document.getElementById('pdf-viewer-frame');
    let detected = null;
    try {{
        const app = frame.contentWindow && frame.contentWindow.PDFViewerApplication;
        if (app && app.page) detected = app.page;
    }} catch (e) {{}}
    const initial = detected || currentPdfSavedPage || 1;
    const input = prompt('Save current page number:', String(initial));
    if (input === null) return;
    const page = parseInt(input, 10);
    if (!Number.isFinite(page) || page < 1) return;
    try {{
        const r = await fetch(`/api/learn/pdf/${{currentPdfId}}/page`, {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{page}}),
        }});
        if (!r.ok) throw new Error('save failed');
        currentPdfSavedPage = page;
        const savedEl = document.getElementById('pdf-saved-page');
        if (savedEl) savedEl.textContent = `last saved page: ${{page}}`;
    }} catch (e) {{ alert('Could not save page: ' + e.message); }}
}}

function closePDFViewer() {{
    const modal = document.getElementById('pdf-viewer-modal');
    const frame = document.getElementById('pdf-viewer-frame');
    try {{
        const app = frame.contentWindow && frame.contentWindow.PDFViewerApplication;
        if (currentPdfId && app && app.page && app.page !== currentPdfSavedPage) {{
            navigator.sendBeacon(
                `/api/learn/pdf/${{currentPdfId}}/page`,
                new Blob([JSON.stringify({{page: app.page}})], {{type:'application/json'}})
            );
        }}
    }} catch (e) {{}}
    frame.src = '';
    modal.style.display = 'none';
    currentPdfId = null;
}}

async function deletePDF(pdfId) {{
    if (!confirm('Delete this PDF?')) return;
    try {{
        const r = await fetch(`/api/learn/pdf/${{pdfId}}`, {{
            method:'DELETE', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{subject_id: SUBJECT_ID}})
        }});
        if (!r.ok) throw new Error('delete failed');
        if (currentTopicId) loadTopicDetail(currentTopicId);
    }} catch (e) {{ console.error(e); }}
}}

// Bootstrap
if (currentTopicId) {{
    selectTopic(currentTopicId);
}}
</script>
__SEARCH_PALETTE__
</body></html>"""
    return page.replace("__SEARCH_PALETTE__", SEARCH_PALETTE_HTML)
