"""Shared command-palette search (Ctrl+K).

Inject `SEARCH_PALETTE_HTML` somewhere in every page template (just before
`</body>` is fine) — it carries its own CSS and JS and binds Ctrl+K globally.

The palette queries `/api/search?subject=N&q=...` and groups results by kind.
"""

SEARCH_PALETTE_HTML = """
<style>
.cmdk-backdrop {
    position:fixed; inset:0; background:rgba(0,0,0,0.6);
    display:none; align-items:flex-start; justify-content:center;
    z-index:2000; padding-top:80px;
    backdrop-filter:blur(2px);
}
.cmdk-backdrop.open { display:flex; }
.cmdk-panel {
    width:min(640px, 92vw); max-height:70vh;
    background:#0a0a0a; border:1px solid rgba(255,255,255,0.1);
    border-radius:10px; overflow:hidden;
    display:flex; flex-direction:column;
    box-shadow:0 24px 80px rgba(0,0,0,0.5);
}
.cmdk-input-wrap { padding:12px 16px; border-bottom:1px solid rgba(255,255,255,0.06); }
.cmdk-input {
    width:100%; background:transparent; border:none; outline:none;
    color:#e4e4e7; font-family:inherit; font-size:15px;
}
.cmdk-input::placeholder { color:#52525b; }
.cmdk-results { overflow-y:auto; padding:6px 0; }
.cmdk-group-title {
    font-size:10px; font-weight:600; text-transform:uppercase;
    letter-spacing:0.08em; color:#52525b;
    padding:8px 16px 4px;
}
.cmdk-row {
    display:flex; justify-content:space-between; gap:12px;
    padding:8px 16px; cursor:pointer;
    color:#d4d4d8; font-size:13px; text-decoration:none;
}
.cmdk-row .cmdk-snippet {
    color:#71717a; font-size:12px;
    overflow:hidden; text-overflow:ellipsis; white-space:nowrap;
    max-width:60%;
}
.cmdk-row:hover, .cmdk-row.active { background:rgba(99,102,241,0.12); color:#fff; }
.cmdk-empty { padding:24px 16px; color:#52525b; font-size:13px; text-align:center; }
.cmdk-footer {
    padding:8px 16px; border-top:1px solid rgba(255,255,255,0.06);
    font-size:11px; color:#52525b;
    display:flex; gap:14px;
}
.cmdk-kbd {
    background:#27272a; padding:1px 6px; border-radius:3px;
    font-family:'JetBrains Mono', monospace; font-size:10px;
}
</style>
<div class="cmdk-backdrop" id="cmdk-backdrop" onclick="if(event.target===this)closeCmdk()">
    <div class="cmdk-panel">
        <div class="cmdk-input-wrap">
            <input type="text" class="cmdk-input" id="cmdk-input"
                placeholder="Search topics, questions, notes, formulas, PDFs…"
                oninput="onCmdkInput(this.value)"
                onkeydown="onCmdkKey(event)">
        </div>
        <div class="cmdk-results" id="cmdk-results">
            <div class="cmdk-empty">Type to search.</div>
        </div>
        <div class="cmdk-footer">
            <span><span class="cmdk-kbd">↑↓</span> navigate</span>
            <span><span class="cmdk-kbd">↵</span> open</span>
            <span><span class="cmdk-kbd">Esc</span> close</span>
        </div>
    </div>
</div>
<script>
(function() {
    const SUBJECT_ID = (window.APP && window.APP.subject_id) || (function(){
        const m = location.search.match(/subject=(\\d+)/);
        return m ? Number(m[1]) : null;
    })();
    let cmdkDebounce = null;
    let cmdkResults = [];
    let cmdkActiveIdx = 0;

    function open() {
        document.getElementById('cmdk-backdrop').classList.add('open');
        const inp = document.getElementById('cmdk-input');
        inp.value = '';
        document.getElementById('cmdk-results').innerHTML = '<div class="cmdk-empty">Type to search.</div>';
        cmdkResults = [];
        cmdkActiveIdx = 0;
        setTimeout(() => inp.focus(), 30);
    }
    function close() {
        document.getElementById('cmdk-backdrop').classList.remove('open');
    }

    window.closeCmdk = close;

    document.addEventListener('keydown', (e) => {
        const meta = e.ctrlKey || e.metaKey;
        if (meta && e.key.toLowerCase() === 'k') {
            e.preventDefault();
            const bd = document.getElementById('cmdk-backdrop');
            if (bd.classList.contains('open')) close(); else open();
        } else if (e.key === 'Escape') {
            const bd = document.getElementById('cmdk-backdrop');
            if (bd && bd.classList.contains('open')) close();
        }
    });

    window.onCmdkInput = function(q) {
        if (cmdkDebounce) clearTimeout(cmdkDebounce);
        const trimmed = (q || '').trim();
        if (!trimmed) {
            document.getElementById('cmdk-results').innerHTML = '<div class="cmdk-empty">Type to search.</div>';
            cmdkResults = [];
            return;
        }
        cmdkDebounce = setTimeout(async () => {
            try {
                const url = `/api/search?q=${encodeURIComponent(trimmed)}` + (SUBJECT_ID ? `&subject=${SUBJECT_ID}` : '');
                const r = await fetch(url);
                const data = await r.json();
                if (!data.ok) throw new Error(data.error || 'search failed');
                renderResults(data.groups || {});
            } catch (e) {
                document.getElementById('cmdk-results').innerHTML =
                    '<div class="cmdk-empty">Search error: ' + e.message + '</div>';
            }
        }, 140);
    };

    function renderResults(groups) {
        const order = ['topics', 'lessons', 'formulas', 'notes', 'questions', 'pdfs'];
        const labels = {topics:'Topics', lessons:'Lessons', formulas:'Formulas',
            notes:'Notes', questions:'Questions', pdfs:'PDFs'};
        const container = document.getElementById('cmdk-results');
        cmdkResults = [];
        let html = '';
        for (const key of order) {
            const items = groups[key] || [];
            if (!items.length) continue;
            html += `<div class="cmdk-group-title">${labels[key]}</div>`;
            for (const it of items) {
                const idx = cmdkResults.length;
                cmdkResults.push(it);
                const snip = it.snippet ? `<span class="cmdk-snippet">${esc(it.snippet)}</span>` : '';
                html += `<a class="cmdk-row${idx===0?' active':''}" data-idx="${idx}"
                    href="${esc(it.url)}" onmouseover="cmdkSetActive(${idx})">
                    <span>${esc(it.title)}</span>${snip}</a>`;
            }
        }
        if (!html) html = '<div class="cmdk-empty">No matches.</div>';
        container.innerHTML = html;
        cmdkActiveIdx = 0;
    }

    function esc(s) {
        return String(s == null ? '' : s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
    }

    window.cmdkSetActive = function(idx) {
        cmdkActiveIdx = idx;
        document.querySelectorAll('.cmdk-row').forEach(el => {
            el.classList.toggle('active', Number(el.dataset.idx) === idx);
        });
    };

    window.onCmdkKey = function(e) {
        if (e.key === 'ArrowDown') {
            e.preventDefault();
            if (cmdkResults.length) window.cmdkSetActive((cmdkActiveIdx + 1) % cmdkResults.length);
        } else if (e.key === 'ArrowUp') {
            e.preventDefault();
            if (cmdkResults.length) window.cmdkSetActive((cmdkActiveIdx - 1 + cmdkResults.length) % cmdkResults.length);
        } else if (e.key === 'Enter') {
            e.preventDefault();
            if (cmdkResults[cmdkActiveIdx]) location.href = cmdkResults[cmdkActiveIdx].url;
        }
    };
})();
</script>
"""
