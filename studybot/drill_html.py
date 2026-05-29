"""Unified drill page (/drill) for misconception + sanity-check drills.

Launched either with ?item=<id> (e.g. from Review) or ?kind=sanity_check&formula=<id>
(e.g. the "Sanity check" button on a formula). Each part is a free-text answer graded
by a short LLM reasoning call; the reference answer is revealed only after submitting.
"""

import html as _html

from .search_js import SEARCH_PALETTE_HTML


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def get_drill_html(subject_name: str, subject_id: int) -> str:
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Drill — UniPhys</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.css">
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/katex.min.js"></script>
<script defer src="https://cdn.jsdelivr.net/npm/katex@0.16.9/dist/contrib/auto-render.min.js"
        onload="window.__katexReady=true; if(window.__pendingTypeset) window.__pendingTypeset();"></script>
<style>
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:'Inter',-apple-system,BlinkMacSystemFont,sans-serif;
    background:#0a0a0a; color:#e4e4e7; min-height:100vh; line-height:1.6; -webkit-font-smoothing:antialiased; }}
.header {{ position:sticky; top:0; z-index:50; background:rgba(10,10,10,0.9);
    backdrop-filter:blur(12px); border-bottom:1px solid rgba(255,255,255,0.06); }}
.header-inner {{ max-width:880px; margin:0 auto; padding:14px 24px; display:flex;
    align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
.header-left h1 {{ font-size:15px; font-weight:600; }}
.header-left p {{ font-size:12px; color:#71717a; margin-top:2px; }}
.btn {{ display:inline-flex; align-items:center; gap:6px; padding:8px 16px; border-radius:7px;
    border:1px solid rgba(255,255,255,0.06); background:#18181b; color:#a1a1aa;
    font-family:inherit; font-size:13px; font-weight:500; text-decoration:none; cursor:pointer; transition:all 0.15s; }}
.btn:hover {{ background:#27272a; color:#e4e4e7; }}
.btn-primary {{ background:#6366f1; color:#fff; border-color:#6366f1; }}
.btn-primary:hover {{ background:#4f46e5; }}
.btn:disabled {{ opacity:0.45; cursor:not-allowed; }}
.container {{ max-width:880px; margin:0 auto; padding:32px 24px 100px; }}
.kind-tag {{ display:inline-block; font-size:10px; text-transform:uppercase; letter-spacing:0.06em;
    padding:3px 8px; border-radius:5px; margin-bottom:12px; }}
.kind-misconception {{ background:rgba(239,68,68,0.1); color:#fca5a5; border:1px solid rgba(239,68,68,0.25); }}
.kind-sanity_check {{ background:rgba(16,185,129,0.1); color:#6ee7b7; border:1px solid rgba(16,185,129,0.25); }}
.intro {{ font-size:14px; color:#a1a1aa; margin-bottom:20px; }}
.progress-row {{ display:flex; align-items:center; gap:10px; margin-bottom:20px; font-size:12px; color:#71717a; }}
.progress-bar {{ flex:1; height:6px; background:#18181b; border-radius:3px; overflow:hidden; }}
.progress-fill {{ height:100%; background:#6366f1; width:0%; transition:width 0.3s; }}
.part-card {{ background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.06); border-radius:12px; padding:24px; }}
.part-n {{ font-size:11px; text-transform:uppercase; letter-spacing:0.08em; color:#71717a; margin-bottom:10px; }}
.part-prompt {{ font-size:16px; color:#e4e4e7; margin-bottom:18px; }}
.part-input {{ width:100%; box-sizing:border-box; min-height:120px; padding:12px 14px; background:#15181d;
    border:1px solid #3a3f47; border-radius:8px; color:#e6e6e6; font-family:inherit; font-size:15px; resize:vertical; }}
.part-input:focus {{ outline:none; border-color:#6366f1; }}
.part-actions {{ display:flex; gap:10px; margin-top:16px; }}
.verdict {{ margin-top:16px; padding:14px 16px; border-radius:8px; display:none;
    background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.08); }}
.verdict-head {{ font-weight:600; font-size:14px; margin-bottom:8px; }}
.grade-pill {{ font-size:12px; padding:2px 8px; border-radius:10px; background:#27272a; margin-left:8px; }}
.reference {{ font-size:13px; color:#a1a1aa; margin-top:10px; padding-top:10px; border-top:1px solid rgba(255,255,255,0.06); }}
.reference strong {{ color:#e4e4e7; }}
.summary {{ text-align:center; padding:50px 24px; }}
.summary-score {{ font-size:44px; font-weight:700; color:#a5b4fc; }}
.summary-sub {{ font-size:14px; color:#a1a1aa; margin:10px 0 24px; }}
.summary-actions {{ display:flex; gap:10px; justify-content:center; flex-wrap:wrap; }}
.loading, .errbox {{ text-align:center; padding:60px 24px; color:#71717a; font-size:14px; }}
.errbox {{ color:#f87171; }}
</style>
</head><body>
<div class="header"><div class="header-inner">
    <div class="header-left"><h1>Drill</h1><p>{_esc(subject_name)}</p></div>
    <div style="display:flex;gap:8px;">
        <a href="/review?subject={subject_id}" class="btn">← Review</a>
        <a href="/?subject={subject_id}" class="btn">Dashboard</a>
    </div>
</div></div>
<div class="container">
    <div id="loading" class="loading">Loading drill…</div>
    <div id="error" class="errbox" style="display:none;"></div>
    <div id="drill" style="display:none;">
        <div id="kind-tag" class="kind-tag"></div>
        <div class="intro" id="intro"></div>
        <div class="progress-row">
            <span id="progress-text"></span>
            <div class="progress-bar"><div class="progress-fill" id="progress-fill"></div></div>
        </div>
        <div class="part-card">
            <div class="part-n" id="part-n"></div>
            <div class="part-prompt" id="part-prompt"></div>
            <textarea class="part-input" id="part-input" placeholder="Explain your reasoning…"></textarea>
            <div class="verdict" id="verdict">
                <div class="verdict-head" id="verdict-head"></div>
                <div id="verdict-feedback" style="font-size:13px;"></div>
                <div class="reference" id="reference"></div>
            </div>
            <div class="part-actions">
                <button class="btn btn-primary" id="btn-submit" onclick="submitPart()">Submit answer</button>
                <button class="btn btn-primary" id="btn-next" onclick="nextPart()" style="display:none;">Next →</button>
            </div>
        </div>
    </div>
    <div id="summary" class="summary" style="display:none;">
        <div class="summary-score" id="summary-score"></div>
        <div class="summary-sub" id="summary-sub"></div>
        <div class="summary-actions">
            <a class="btn btn-primary" href="/review?subject={subject_id}">Back to Review</a>
            <a class="btn" href="/?subject={subject_id}">Dashboard</a>
        </div>
    </div>
</div>
<script>
const SUBJECT_ID = {subject_id};
const params = new URLSearchParams(location.search);
let ST = {{ itemId:null, kind:'', parts:[], i:0, grades:[], answered:false }};

function typeset(el) {{
    const run = () => {{ try {{ renderMathInElement(el, {{delimiters:[
        {{left:'$$',right:'$$',display:true}}, {{left:'$',right:'$',display:false}}]}}); }} catch(e){{}} }};
    if (window.__katexReady) run(); else window.__pendingTypeset = run;
}}
function mdLight(s) {{
    if (!s) return '';
    let h = String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    h = h.replace(/\\*\\*([^*]+)\\*\\*/g,'<strong>$1</strong>').replace(/`([^`]+)`/g,'<code>$1</code>');
    return h.replace(/\\n/g,'<br>');
}}

function startUrl() {{
    if (params.get('item')) return '/api/drill/start?item=' + encodeURIComponent(params.get('item'));
    const kind = params.get('kind'), formula = params.get('formula');
    if (kind && formula) return '/api/drill/start?kind=' + encodeURIComponent(kind) + '&formula=' + encodeURIComponent(formula);
    return null;
}}

async function start() {{
    const url = startUrl();
    if (!url) {{ showError('Nothing to drill (missing item/formula).'); return; }}
    try {{
        const res = await fetch(url);
        const d = await res.json();
        if (!d.ok) throw new Error(d.error || 'Failed to load drill');
        ST.itemId = d.item_id; ST.kind = d.kind; ST.parts = d.parts; ST.grades = [];
        document.getElementById('kind-tag').textContent = d.kind === 'misconception' ? 'Misconception drill' : 'Sanity check';
        document.getElementById('kind-tag').className = 'kind-tag kind-' + d.kind;
        document.getElementById('intro').innerHTML = d.intro_md ? mdLight(d.intro_md) : '';
        document.getElementById('loading').style.display = 'none';
        document.getElementById('drill').style.display = 'block';
        typeset(document.getElementById('drill'));
        renderPart(0);
    }} catch (e) {{ showError(e.message); }}
}}

function showError(msg) {{
    document.getElementById('loading').style.display = 'none';
    const el = document.getElementById('error'); el.style.display = 'block';
    el.textContent = 'Could not load: ' + msg;
}}

function renderPart(i) {{
    ST.i = i; ST.answered = false;
    const total = ST.parts.length;
    document.getElementById('part-n').textContent = (ST.parts[i].type ? ST.parts[i].type.toUpperCase() + ' · ' : '') + 'Part ' + (i+1) + ' of ' + total;
    document.getElementById('progress-text').textContent = 'Part ' + (i+1) + ' / ' + total;
    document.getElementById('progress-fill').style.width = (100*i/total) + '%';
    document.getElementById('part-prompt').innerHTML = mdLight(ST.parts[i].prompt);
    const inp = document.getElementById('part-input'); inp.value = ''; inp.disabled = false; inp.focus();
    document.getElementById('verdict').style.display = 'none';
    document.getElementById('btn-submit').style.display = ''; document.getElementById('btn-submit').disabled = false;
    document.getElementById('btn-next').style.display = 'none';
    typeset(document.getElementById('part-prompt'));
}}

async function submitPart() {{
    if (ST.answered) return;
    const answer = document.getElementById('part-input').value.trim();
    if (!answer) {{ document.getElementById('part-input').focus(); return; }}
    const btn = document.getElementById('btn-submit'); btn.disabled = true; btn.textContent = 'Grading…';
    try {{
        const res = await fetch('/api/drill/grade', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{item_id: ST.itemId, part_index: ST.i, answer}}),
        }});
        const d = await res.json();
        if (!d.ok) throw new Error(d.error || 'Grade failed');
        ST.answered = true; ST.grades.push(d.grade);
        const v = document.getElementById('verdict'); v.style.display = 'block';
        document.getElementById('verdict-head').innerHTML = 'Graded <span class="grade-pill">' + d.grade + ' / 5</span>';
        document.getElementById('verdict-feedback').textContent = d.feedback || '';
        document.getElementById('reference').innerHTML = '<strong>Reference:</strong> ' + mdLight(d.reference);
        document.getElementById('part-input').disabled = true;
        btn.style.display = 'none';
        const nx = document.getElementById('btn-next');
        nx.style.display = ''; nx.textContent = (ST.i >= ST.parts.length-1) ? 'Finish ✓' : 'Next →';
        typeset(v);
    }} catch (e) {{ btn.disabled = false; btn.textContent = 'Submit answer'; alert('Error: ' + e.message); }}
}}

function nextPart() {{
    if (ST.i >= ST.parts.length - 1) return finish();
    renderPart(ST.i + 1);
}}

async function finish() {{
    document.getElementById('progress-fill').style.width = '100%';
    try {{
        const res = await fetch('/api/drill/finish', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{item_id: ST.itemId, grades: ST.grades}}),
        }});
        const d = await res.json();
        document.getElementById('drill').style.display = 'none';
        const sm = document.getElementById('summary'); sm.style.display = 'block';
        const avg = ST.grades.length ? (ST.grades.reduce((a,b)=>a+b,0)/ST.grades.length) : 0;
        document.getElementById('summary-score').textContent = avg.toFixed(1) + ' / 5';
        let sub = 'average across ' + ST.grades.length + ' part(s)';
        if (d.ok && d.next_review) sub += ' · next review ' + d.next_review;
        document.getElementById('summary-sub').textContent = sub;
    }} catch (e) {{ document.getElementById('summary-sub').textContent = 'Recorded.'; }}
}}
start();
</script>
__SEARCH_PALETTE__
</body></html>"""
    return page.replace("__SEARCH_PALETTE__", SEARCH_PALETTE_HTML)
