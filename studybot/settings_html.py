"""Settings tab — single form backed by the `settings` k/v table."""

import html as _html
from .search_js import SEARCH_PALETTE_HTML


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


SETTING_FIELDS = [
    ("daily_new", "Daily NEW questions", "Number of brand-new questions per daily session.", "7", "int"),
    ("daily_recall", "Daily RECALL questions", "Spaced-repetition recall questions per session.", "3", "int"),
    ("default_difficulty", "Default difficulty (3-6)", "Hardness level for generated questions.", "5", "int"),
    ("default_mode", "Default mode", "computational | conceptual | code", "computational", "text"),
    ("gen_model", "Generation model", "Examples: claude-sonnet-4-6, claude-haiku-4-5-20251001, deepseek-chat, deepseek-reasoner", "claude-sonnet-4-6", "text"),
    ("gen_provider", "Generation provider", "One of: claude_cli (subscription, no API key), anthropic (Anthropic API), deepseek (uses DEEPSEEK_API_KEY)", "claude_cli", "text"),
]


def get_settings_html(values: dict) -> str:
    rows = ""
    for key, label, hint, default, type_ in SETTING_FIELDS:
        val = values.get(key, default)
        rows += f"""
            <div class="field">
                <label for="f-{key}">{_esc(label)}</label>
                <p class="hint">{_esc(hint)}</p>
                <input id="f-{key}" name="{key}" type="text" value="{_esc(val)}" autocomplete="off">
            </div>
        """

    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Settings — UniPhys</title>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700&display=swap" rel="stylesheet">
<style>
*, *::before, *::after {{ margin:0; padding:0; box-sizing:border-box; }}
body {{ font-family:'Inter',sans-serif; background:#0a0a0a; color:#e4e4e7; min-height:100vh; line-height:1.55; }}
.header {{ position:sticky; top:0; z-index:50; background:rgba(10,10,10,0.9); backdrop-filter:blur(12px);
    border-bottom:1px solid rgba(255,255,255,0.06); }}
.header-inner {{ max-width:760px; margin:0 auto; padding:14px 24px;
    display:flex; align-items:center; justify-content:space-between; gap:12px; flex-wrap:wrap; }}
.header-left h1 {{ font-size:15px; font-weight:600; }}
.header-left p {{ font-size:12px; color:#71717a; margin-top:2px; }}
.header-actions {{ display:flex; gap:8px; align-items:center; flex-wrap:wrap; }}
.btn {{ display:inline-flex; align-items:center; padding:7px 14px; border-radius:6px;
    border:1px solid rgba(255,255,255,0.06); background:#18181b; color:#a1a1aa;
    font-family:inherit; font-size:12px; font-weight:500; text-decoration:none; cursor:pointer; transition:all 0.15s; }}
.btn:hover {{ background:#27272a; color:#e4e4e7; }}
.btn-primary {{ background:#6366f1; color:#fff; border-color:#6366f1; }}
.btn-primary:hover {{ background:#4f46e5; }}
.container {{ max-width:760px; margin:0 auto; padding:32px 24px 80px; }}
.field {{ margin-bottom:24px; }}
.field label {{ display:block; font-size:13px; font-weight:600; color:#e4e4e7; margin-bottom:4px; }}
.field .hint {{ font-size:12px; color:#71717a; margin-bottom:8px; }}
.field input {{ width:100%; background:#18181b; border:1px solid rgba(255,255,255,0.08);
    color:#e4e4e7; padding:9px 12px; border-radius:6px; font-family:inherit; font-size:13px; outline:none; }}
.field input:focus {{ border-color:#6366f1; }}
.actions {{ display:flex; gap:8px; margin-top:24px; align-items:center; }}
.status {{ font-size:12px; color:#71717a; }}
.status.ok {{ color:#22c55e; }}
.status.err {{ color:#ef4444; }}
.note {{ background:rgba(99,102,241,0.06); border:1px solid rgba(99,102,241,0.18);
    border-radius:6px; padding:12px 14px; font-size:12px; color:#a5b4fc; margin-bottom:24px; }}
</style></head><body>
<div class="header"><div class="header-inner">
    <div class="header-left"><h1>Settings</h1><p>Stored in the local DB; overrides .env where applicable.</p></div>
    <div class="header-actions">
        <a href="/" class="btn">Dashboard</a>
        <a href="/learn" class="btn">Learn</a>
        <a href="/study" class="btn">Study</a>
        <a href="/review" class="btn">Review</a>
        <a href="/export" class="btn">Export</a>
    </div>
</div></div>
<div class="container">
    <div class="note">Changes apply to new sessions only. Values stored as plain strings under the <code>settings</code> table.</div>
    <form id="settings-form" onsubmit="return saveSettings(event)">
        {rows}
        <div class="actions">
            <button type="submit" class="btn btn-primary">Save settings</button>
            <span class="status" id="status"></span>
        </div>
    </form>
</div>
<script>
async function saveSettings(ev) {{
    ev.preventDefault();
    const form = document.getElementById('settings-form');
    const data = {{}};
    for (const inp of form.querySelectorAll('input')) data[inp.name] = inp.value;
    const status = document.getElementById('status');
    status.textContent = 'Saving…'; status.className = 'status';
    try {{
        const r = await fetch('/api/settings', {{
            method:'POST', headers:{{'Content-Type':'application/json'}},
            body: JSON.stringify(data),
        }});
        const j = await r.json();
        if (!j.ok) throw new Error(j.error || 'failed');
        status.textContent = 'Saved.'; status.className = 'status ok';
    }} catch (e) {{
        status.textContent = 'Save failed: ' + e.message; status.className = 'status err';
    }}
    return false;
}}
</script>
__SEARCH_PALETTE__
</body></html>"""
    return page.replace("__SEARCH_PALETTE__", SEARCH_PALETTE_HTML)
