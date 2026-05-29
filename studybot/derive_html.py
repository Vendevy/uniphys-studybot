"""Derivation Trainer page (/derive).

Single-formula focus: the student is walked through deriving the formula one step
at a time. Expected answers are NEVER sent up-front — each step is checked server-
side via /api/derive/grade-step (SymPy + LLM fallback), and revealed only after an
attempt. A laddered hint (/api/derive/hint) goes nudge → rationale → reveal.
"""

import html as _html

from .search_js import SEARCH_PALETTE_HTML


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def get_derive_html(subject_name: str, subject_id: int, formula_id: int) -> str:
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Derive — UniPhys</title>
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
    font-family:inherit; font-size:13px; font-weight:500; text-decoration:none; cursor:pointer;
    transition:all 0.15s; }}
.btn:hover {{ background:#27272a; color:#e4e4e7; }}
.btn-primary {{ background:#6366f1; color:#fff; border-color:#6366f1; }}
.btn-primary:hover {{ background:#4f46e5; }}
.btn-ghost {{ background:transparent; }}
.btn:disabled {{ opacity:0.45; cursor:not-allowed; }}
.container {{ max-width:880px; margin:0 auto; padding:32px 24px 100px; }}
.goal-card {{ background:rgba(99,102,241,0.06); border:1px solid rgba(99,102,241,0.2);
    border-radius:12px; padding:20px 24px; margin-bottom:24px; }}
.goal-label {{ font-size:11px; text-transform:uppercase; letter-spacing:0.08em; color:#818cf8; margin-bottom:6px; }}
.goal-latex {{ font-size:20px; margin:8px 0; }}
.assumptions {{ font-size:13px; color:#a1a1aa; margin-top:10px; }}
.progress-row {{ display:flex; align-items:center; gap:10px; margin-bottom:20px; font-size:12px; color:#71717a; }}
.progress-bar {{ flex:1; height:6px; background:#18181b; border-radius:3px; overflow:hidden; }}
.progress-fill {{ height:100%; background:#6366f1; width:0%; transition:width 0.3s; }}
.step-card {{ background:rgba(255,255,255,0.02); border:1px solid rgba(255,255,255,0.06);
    border-radius:12px; padding:24px; }}
.step-n {{ font-size:11px; text-transform:uppercase; letter-spacing:0.08em; color:#71717a; margin-bottom:10px; }}
.step-prompt {{ font-size:16px; color:#e4e4e7; margin-bottom:18px; }}
.step-input {{ width:100%; box-sizing:border-box; padding:12px 14px; background:#15181d;
    border:1px solid #3a3f47; border-radius:8px; color:#e6e6e6;
    font-family:ui-monospace,Menlo,monospace; font-size:15px; line-height:1.55;
    min-height:96px; resize:vertical; }}
.step-input:focus {{ outline:none; border-color:#6366f1; }}
.input-hint {{ font-size:11px; color:#52525b; margin-top:6px; }}
.step-actions {{ display:flex; gap:10px; margin-top:16px; flex-wrap:wrap; }}
.hint-box {{ margin-top:14px; padding:12px 14px; background:rgba(234,179,8,0.06);
    border:1px solid rgba(234,179,8,0.2); border-radius:8px; font-size:13px; color:#fde68a; display:none; }}
.verdict {{ margin-top:16px; padding:14px 16px; border-radius:8px; display:none; }}
.verdict.correct {{ background:rgba(34,197,94,0.08); border:1px solid rgba(34,197,94,0.25); }}
.verdict.incorrect {{ background:rgba(239,68,68,0.07); border:1px solid rgba(239,68,68,0.22); }}
.verdict-head {{ font-weight:600; font-size:14px; margin-bottom:8px; }}
.verdict.correct .verdict-head {{ color:#4ade80; }}
.verdict.incorrect .verdict-head {{ color:#f87171; }}
.reveal-step {{ font-size:16px; margin:10px 0; }}
.reveal-rationale {{ font-size:13px; color:#a1a1aa; margin-top:8px; }}
.method-tag {{ font-size:10px; text-transform:uppercase; letter-spacing:0.05em; color:#71717a;
    border:1px solid rgba(255,255,255,0.08); border-radius:4px; padding:2px 6px; margin-left:8px; }}
.summary {{ text-align:center; padding:50px 24px; }}
.summary-score {{ font-size:44px; font-weight:700; color:#a5b4fc; }}
.summary-sub {{ font-size:14px; color:#a1a1aa; margin:10px 0 24px; }}
.summary-actions {{ display:flex; gap:10px; justify-content:center; flex-wrap:wrap; }}
.loading, .errbox {{ text-align:center; padding:60px 24px; color:#71717a; font-size:14px; }}
.errbox {{ color:#f87171; }}
</style>
</head><body>
<div class="header"><div class="header-inner">
    <div class="header-left"><h1>Derivation Trainer</h1><p>{_esc(subject_name)}</p></div>
    <div style="display:flex;gap:8px;">
        <a href="/formulas?subject={subject_id}" class="btn">← Formulas</a>
        <a href="/?subject={subject_id}" class="btn">Dashboard</a>
    </div>
</div></div>
<div class="container">
    <div id="loading" class="loading">Preparing your derivation…</div>
    <div id="error" class="errbox" style="display:none;"></div>
    <div id="trainer" style="display:none;">
        <div class="goal-card">
            <div class="goal-label">Derive this result</div>
            <div class="goal-latex" id="goal-latex"></div>
            <div class="assumptions" id="assumptions"></div>
        </div>
        <div class="progress-row">
            <span id="progress-text">Step 1</span>
            <div class="progress-bar"><div class="progress-fill" id="progress-fill"></div></div>
        </div>
        <div class="step-card">
            <div class="step-n" id="step-n">Step 1</div>
            <div class="step-prompt" id="step-prompt"></div>
            <textarea class="step-input" id="step-input" rows="3" spellcheck="false"
                      placeholder="Enter the next line(s) of working, e.g. v = u + a*t"></textarea>
            <div class="input-hint">Plain math: use <code>*</code> ^ / sqrt() — checked symbolically; prose justifications are graded too. Press <b>Ctrl+Enter</b> to check.</div>
            <div class="hint-box" id="hint-box"></div>
            <div class="verdict" id="verdict">
                <div class="verdict-head" id="verdict-head"></div>
                <div id="verdict-feedback" style="font-size:13px;"></div>
                <div class="reveal-step" id="reveal-step"></div>
                <div class="reveal-rationale" id="reveal-rationale"></div>
            </div>
            <div class="step-actions">
                <button class="btn btn-primary" id="btn-check" onclick="checkStep()">Check step</button>
                <button class="btn btn-ghost" id="btn-hint" onclick="useHint()">💡 Hint</button>
                <button class="btn btn-primary" id="btn-next" onclick="nextStep()" style="display:none;">Next step →</button>
            </div>
        </div>
    </div>
    <div id="summary" class="summary" style="display:none;">
        <div class="summary-score" id="summary-score"></div>
        <div class="summary-sub" id="summary-sub"></div>
        <div class="summary-actions">
            <button class="btn btn-primary" onclick="location.reload()">Practice again</button>
            <a class="btn" href="/formulas?subject={subject_id}">Back to formulas</a>
        </div>
    </div>
</div>
<script>
const FORMULA_ID = {formula_id};
const SUBJECT_ID = {subject_id};
let ST = {{ itemId:null, steps:[], i:0, correct:0, hints:0, hintLevel:0, answered:false }};

function typeset(el) {{
    const run = () => {{ try {{ renderMathInElement(el, {{delimiters:[
        {{left:'$$',right:'$$',display:true}}, {{left:'$',right:'$',display:false}}]}}); }} catch(e){{}} }};
    if (window.__katexReady) run(); else window.__pendingTypeset = () => document.querySelectorAll('body').forEach(()=>run());
}}
function mdLight(s) {{
    if (!s) return '';
    let h = s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
    h = h.replace(/\\*\\*([^*]+)\\*\\*/g,'<strong>$1</strong>').replace(/`([^`]+)`/g,'<code>$1</code>');
    return h.replace(/\\n/g,'<br>');
}}

async function start() {{
    try {{
        const res = await fetch('/api/derive/start?formula=' + FORMULA_ID);
        const data = await res.json();
        if (!data.ok) throw new Error(data.error || 'Failed to load derivation');
        ST.itemId = data.item_id; ST.steps = data.steps;
        document.getElementById('goal-latex').innerHTML = '$$' + data.goal_latex + '$$';
        document.getElementById('assumptions').innerHTML = data.assumptions_md ? ('<strong>Assume:</strong> ' + mdLight(data.assumptions_md)) : '';
        document.getElementById('loading').style.display = 'none';
        document.getElementById('trainer').style.display = 'block';
        typeset(document.getElementById('trainer'));
        renderStep(0);
    }} catch (e) {{
        document.getElementById('loading').style.display = 'none';
        const el = document.getElementById('error'); el.style.display = 'block';
        el.textContent = 'Could not start: ' + e.message;
    }}
}}

function renderStep(i) {{
    ST.i = i; ST.answered = false; ST.hintLevel = 0;
    const total = ST.steps.length;
    document.getElementById('step-n').textContent = 'Step ' + (i+1) + ' of ' + total;
    document.getElementById('progress-text').textContent = 'Step ' + (i+1) + ' / ' + total;
    document.getElementById('progress-fill').style.width = (100*i/total) + '%';
    document.getElementById('step-prompt').innerHTML = mdLight(ST.steps[i].prompt);
    const inp = document.getElementById('step-input'); inp.value = ''; inp.disabled = false; inp.focus();
    document.getElementById('hint-box').style.display = 'none';
    document.getElementById('verdict').style.display = 'none';
    document.getElementById('verdict').className = 'verdict';
    document.getElementById('btn-check').style.display = '';
    document.getElementById('btn-check').disabled = false;
    document.getElementById('btn-hint').disabled = false;
    document.getElementById('btn-next').style.display = 'none';
    typeset(document.getElementById('step-prompt'));
}}

async function checkStep() {{
    if (ST.answered) return;
    const answer = document.getElementById('step-input').value.trim();
    if (!answer) {{ document.getElementById('step-input').focus(); return; }}
    const btn = document.getElementById('btn-check'); btn.disabled = true; btn.textContent = 'Checking…';
    try {{
        const res = await fetch('/api/derive/grade-step', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{item_id: ST.itemId, step_index: ST.i, answer}}),
        }});
        const d = await res.json();
        if (!d.ok) throw new Error(d.error || 'Grade failed');
        ST.answered = true;
        if (d.correct) ST.correct++;
        const v = document.getElementById('verdict');
        v.className = 'verdict ' + (d.correct ? 'correct' : 'incorrect');
        v.style.display = 'block';
        document.getElementById('verdict-head').innerHTML =
            (d.correct ? '✓ Correct' : '✗ Not quite') + '<span class="method-tag">' + (d.method||'') + '</span>';
        document.getElementById('verdict-feedback').textContent = d.feedback || '';
        document.getElementById('reveal-step').innerHTML = 'Expected: $$' + d.expected_latex + '$$';
        document.getElementById('reveal-rationale').innerHTML = d.rationale_md ? mdLight(d.rationale_md) : '';
        document.getElementById('step-input').disabled = true;
        btn.style.display = 'none';
        document.getElementById('btn-hint').disabled = true;
        const nx = document.getElementById('btn-next');
        nx.style.display = ''; nx.textContent = (ST.i >= ST.steps.length-1) ? 'Finish ✓' : 'Next step →';
        typeset(v);
    }} catch (e) {{
        btn.disabled = false; btn.textContent = 'Check step';
        alert('Error: ' + e.message);
    }}
}}

async function useHint() {{
    ST.hintLevel = Math.min(3, ST.hintLevel + 1); ST.hints++;
    try {{
        const res = await fetch('/api/derive/hint', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{item_id: ST.itemId, step_index: ST.i, level: ST.hintLevel}}),
        }});
        const d = await res.json();
        if (!d.ok) return;
        const box = document.getElementById('hint-box');
        box.style.display = 'block';
        box.innerHTML = '<strong>Hint ' + d.level + '/3:</strong> ' + mdLight(d.hint);
        typeset(box);
        if (ST.hintLevel >= 3) document.getElementById('btn-hint').disabled = true;
    }} catch (e) {{}}
}}

function nextStep() {{
    if (ST.i >= ST.steps.length - 1) return finish();
    renderStep(ST.i + 1);
}}

async function finish() {{
    document.getElementById('progress-fill').style.width = '100%';
    try {{
        const res = await fetch('/api/derive/finish', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify({{item_id: ST.itemId, correct: ST.correct, total: ST.steps.length, hints_used: ST.hints}}),
        }});
        const d = await res.json();
        document.getElementById('trainer').style.display = 'none';
        const sm = document.getElementById('summary'); sm.style.display = 'block';
        document.getElementById('summary-score').textContent = ST.correct + ' / ' + ST.steps.length;
        let sub = 'steps correct';
        if (d.ok) sub += ' · SM-2 grade ' + d.sm2_grade + '/5' + (d.next_review ? ' · next review ' + d.next_review : '');
        if (ST.hints) sub += ' · ' + ST.hints + ' hint' + (ST.hints>1?'s':'') + ' used';
        document.getElementById('summary-sub').textContent = sub;
    }} catch (e) {{
        document.getElementById('summary-sub').textContent = 'Recorded locally.';
    }}
}}

document.addEventListener('keydown', (e) => {{
    const t = document.getElementById('trainer');
    if (!t || t.style.display === 'none' || e.key !== 'Enter') return;
    if (!ST.answered) {{
        // Multi-line working: plain Enter inserts a newline; Ctrl/Cmd+Enter checks.
        if (e.ctrlKey || e.metaKey) {{ e.preventDefault(); checkStep(); }}
    }} else {{
        e.preventDefault(); nextStep();  // after grading, Enter advances
    }}
}});
start();
</script>
__SEARCH_PALETTE__
</body></html>"""
    return page.replace("__SEARCH_PALETTE__", SEARCH_PALETTE_HTML)
