/* Shared helpers: math rendering, icons, charts, color logic.
   Ported from the design prototype's lib.jsx into an ES module.
   KaTeX and Chart.js are loaded from CDN in index.html and used as globals. */
import { useState, useEffect, useLayoutEffect, useRef, useMemo } from "react";

/* ---- Keyboard shortcut labels ----
   The primary command modifier is ⌘ on macOS and Ctrl everywhere else. Detect
   once and expose a combo helper so on-screen hints match the user's keyboard
   (the handlers already accept both metaKey and ctrlKey). */
const _plat = typeof navigator !== "undefined"
  ? ((navigator.userAgentData && navigator.userAgentData.platform) || navigator.platform || navigator.userAgent || "")
  : "";
export const IS_MAC = /Mac|iPhone|iPad|iPod/i.test(_plat);
export const MOD_KEY = IS_MAC ? "⌘" : "Ctrl";
export function modCombo(key) { return IS_MAC ? MOD_KEY + key : MOD_KEY + "+" + key; }

/* ---- KaTeX ---- */
// MathLive emits its own semantic macros for a few symbols (the differential
// operator, Euler's e, the imaginary unit). KaTeX doesn't define them, so it
// would print the command name in red. Map them to plain LaTeX so they render —
// and so the stored answer string the grader sees is standard LaTeX too. A word
// boundary keeps "\differentialD" from also matching "\differentialDoubled" etc.
const MATHLIVE_MACROS = [
  [/\\differentialD\b/g, "d"],
  [/\\exponentialE\b/g, "e"],
  [/\\imaginaryI\b/g, "i"],
  [/\\imaginaryJ\b/g, "j"],
];
export function stripMathliveMacros(s) {
  let v = s || "";
  for (const [re, rep] of MATHLIVE_MACROS) v = v.replace(re, rep);
  return v;
}
// Some providers double-escape LaTeX commands inside JSON, so a parsed lesson can
// carry "\\substack" / "\\frac" (two backslashes) where KaTeX needs one — it then
// reads `\\` as a row break and renders the command name as literal text. Collapse
// an *exactly*-double backslash before a letter back to a single command backslash;
// leave lone `\` and genuine `\\` row breaks (three+ slashes, or `\\` before space/&)
// untouched.
export function normalizeTex(tex) {
  return stripMathliveMacros((tex || "").replace(/(\\+)([a-zA-Z])/g, (m, slashes, ch) =>
    slashes.length === 2 ? "\\" + ch : m));
}
export function texToHtml(tex, display) {
  try {
    return window.katex.renderToString(normalizeTex(tex), { displayMode: !!display, throwOnError: false });
  } catch (e) { return tex; }
}
// Raw latex string -> span
export function Tex({ tex, display }) {
  return <span className={display ? "katex-block" : ""}
    dangerouslySetInnerHTML={{ __html: texToHtml(tex, display) }} />;
}
// Mixed text with inline $...$ and $$...$$ segments
export function MathText({ children }) {
  const text = children || "";
  const parts = useMemo(() => {
    const out = []; let i = 0; const re = /\$\$([^$]+)\$\$|\$([^$]+)\$/g; let m;
    while ((m = re.exec(text)) !== null) {
      if (m.index > i) out.push({ t: "text", v: text.slice(i, m.index) });
      out.push({ t: "tex", v: m[1] || m[2], d: !!m[1] });
      i = m.index + m[0].length;
    }
    if (i < text.length) out.push({ t: "text", v: text.slice(i) });
    return out;
  }, [text]);
  return <>{parts.map((p, k) => p.t === "text"
    ? <span key={k}>{p.v}</span>
    : <span key={k} dangerouslySetInnerHTML={{ __html: texToHtml(p.v, p.d) }} />)}</>;
}

/* ---- Markdown subset (bold, bullets, paragraphs) with inline KaTeX ---- */
function MdInline({ text }) {
  const parts = (text || "").split(/\*\*(.+?)\*\*/g); // odd indices are bold
  return <>{parts.map((p, i) => i % 2
    ? <strong key={i}><MathText>{p}</MathText></strong>
    : <MathText key={i}>{p}</MathText>)}</>;
}
export function Markdown({ children }) {
  const text = (children || "").trim();
  if (!text) return null;
  const blocks = text.split(/\n{2,}/).filter(b => b.trim());
  const out = [];
  blocks.forEach((b, i) => {
    const lines = b.split("\n").filter(l => l.trim());
    const isList = lines.length > 0 && lines.every(l => /^\s*[-*]\s+/.test(l));
    if (isList) {
      out.push(<ul key={i} className="md-list">{lines.map((l, k) =>
        <li key={k}><MdInline text={l.replace(/^\s*[-*]\s+/, "")} /></li>)}</ul>);
      return;
    }
    // ATX heading as the block's first line ("### Example 1: …"); render it as a
    // heading and any remaining lines as a paragraph.
    const hd = lines[0].match(/^(#{1,6})\s+(.*)$/);
    if (hd) {
      const Tag = "h" + Math.min(6, hd[1].length + 2);  // # → h3, ## → h4, ### → h5
      out.push(<Tag key={i} className="md-h"><MdInline text={hd[2]} /></Tag>);
      const rest = lines.slice(1);
      if (rest.length) out.push(<p key={i + "p"} className="md-p"><MdInline text={rest.join(" ")} /></p>);
      return;
    }
    out.push(<p key={i} className="md-p"><MdInline text={lines.join(" ")} /></p>);
  });
  return <>{out}</>;
}

/* ---- Math input: a natural rich-text editor with an on-demand math composer ----
   The working area is a contenteditable surface: type prose, press Enter for a
   real new line — it behaves like any other text box. When an equation is needed
   the "Σ math" button opens the MathLive composer (build it visually: "/" makes
   a fraction, "sqrt" a root, "^"/"_" powers/subscripts, "\name" for symbols, Enter
   a new aligned row, Tab an "&" so the = signs line up) and Insert drops the
   *formatted* equation straight into the working at the caret. The stored {value}
   stays plain text with inline $…$/$$…$$ math (what the grader and KaTeX consume);
   the editor just renders those tokens as read-only formatted chips, so the
   {value, onChange} contract is unchanged. */
const BS = String.fromCharCode(92);            // a single backslash
const ENV_OPEN = BS + "begin{aligned}";
const ENV_CLOSE = BS + "end{aligned}";

// Raw MathLive LaTeX -> stored answer string. MathLive may wrap multi-line input
// in an aligned/align environment OR in \displaylines{…}; we unwrap whichever it
// used down to the bare rows (separated by "\\"), then rebuild ONE clean block:
// a lone expression stays inline $…$, multi-row becomes a $$\begin{aligned}…$$
// block with an "&" before each first "=" so the = signs line up (KaTeX renders
// it). Returns "" when effectively empty.
function rawToStored(raw) {
  let v = (raw || "").trim();
  if (!v) return "";
  v = v.split(BS + "placeholder{}").join("");
  v = stripMathliveMacros(v);   // MathLive macros -> plain LaTeX for storage + grading
  // Strip any environment wrappers, then unwrap a \displaylines{…} container.
  let body = v.replace(/\\(?:begin|end)\{(?:aligned|align\*?|gather\*?|split|cases|darray|matrix)\}(?:\{[^}]*\})?/g, "");
  const dl = body.match(/\\displaylines\s*\{([\s\S]*)\}\s*$/);
  if (dl) body = dl[1];
  const rows = body.split(BS + BS).map(s => s.trim()).filter(s => s.length > 0);
  if (rows.length === 0) return "";
  if (rows.length === 1) {
    const r = rows[0].split("&").join("").trim();   // drop alignment marker for inline
    return r ? "$" + r + "$" : "";
  }
  const aligned = rows.map(row => {
    if (row.indexOf("&") >= 0) return row;
    const eq = row.indexOf("=");
    return eq >= 0 ? row.slice(0, eq) + "&" + row.slice(eq) : "&" + row;
  });
  return "$$" + ENV_OPEN + aligned.join(" " + BS + BS + " ") + ENV_CLOSE + "$$";
}

// A read-only, formatted KaTeX "chip" standing in for a $…$ / $$…$$ token.
function mathChip(latex, display) {
  const chip = document.createElement("span");
  chip.className = "mf-chip" + (display ? " block" : "");
  chip.contentEditable = "false";
  chip.dataset.latex = latex;
  if (display) chip.dataset.display = "1";
  chip.innerHTML = texToHtml(latex, display);
  return chip;
}

// contenteditable DOM -> stored string (prose with inline $…$/$$…$$ math).
function serializeEditor(root) {
  let out = "";
  const walk = (nodes) => {
    nodes.forEach((node) => {
      if (node.nodeType === 3) out += node.nodeValue;                      // text
      else if (node.nodeName === "BR") out += "\n";                        // line break
      else if (node.nodeType === 1 && node.classList.contains("mf-chip")) {
        const d = node.dataset.display ? "$$" : "$";
        out += d + (node.dataset.latex || "") + d;
      } else if (node.nodeType === 1) {                                    // stray wrapper
        if (/^(DIV|P)$/.test(node.nodeName) && out && !out.endsWith("\n")) out += "\n";
        walk(Array.from(node.childNodes));
      }
    });
  };
  walk(Array.from(root.childNodes));
  return out;
}

// stored string -> rebuild the editor DOM (text, <br> newlines, formatted chips).
function buildEditor(root, value) {
  root.textContent = "";
  const text = value || "";
  const pushText = (s) => {
    s.split("\n").forEach((ln, k) => {
      if (k) root.appendChild(document.createElement("br"));
      if (ln) root.appendChild(document.createTextNode(ln));
    });
  };
  const re = /\$\$([^$]+)\$\$|\$([^$]+)\$/g;
  let i = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > i) pushText(text.slice(i, m.index));
    root.appendChild(mathChip(m[1] || m[2], !!m[1]));
    i = m.index + m[0].length;
  }
  if (i < text.length) pushText(text.slice(i));
}

export function MathField({ value, onChange, placeholder, className = "answer-box" }) {
  const edRef = useRef(null);
  const mfRef = useRef(null);
  const savedRange = useRef(null);                 // caret in the editor, for inserts
  const lastEmitted = useRef(value || "");
  const didInit = useRef(false);
  const [composing, setComposing] = useState(false);
  const [empty, setEmpty] = useState(!(value || "").trim());

  // Serialize the editor and push the value up. Skip the round-trip rebuild by
  // recording what we emitted so the reseed effect leaves the caret alone.
  const emit = () => {
    const root = edRef.current; if (!root) return;
    const v = serializeEditor(root);
    lastEmitted.current = v;
    setEmpty(!v.trim());
    onChange(v);
  };

  // Build on mount, then reseed only when the value changes from the outside
  // (e.g. the next question resets it to "") — never from our own edits, so the
  // caret survives typing.
  useLayoutEffect(() => {
    const root = edRef.current; if (!root) return;
    if (didInit.current && (value || "") === (lastEmitted.current || "")) return;
    buildEditor(root, value);
    lastEmitted.current = value || "";
    setEmpty(!(value || "").trim());
    didInit.current = true;
  }, [value]);

  const saveRange = () => {
    const sel = window.getSelection();
    if (sel && sel.rangeCount && edRef.current && edRef.current.contains(sel.anchorNode))
      savedRange.current = sel.getRangeAt(0).cloneRange();
  };

  const onKeyDown = (e) => {
    if (e.key === "Enter" && !e.metaKey && !e.ctrlKey) {
      // A real newline, like any text box. (⌘/Ctrl+↵ bubbles up to submit.)
      e.preventDefault();
      document.execCommand("insertLineBreak");
      emit();
    }
  };

  const openComposer = () => { saveRange(); setComposing(true); };

  // Drop the composed equation into the working as a formatted chip at the caret.
  const insertMath = () => {
    const mf = mfRef.current;
    const snippet = mf ? rawToStored(mf.value) : "";
    setComposing(false);
    const root = edRef.current;
    if (!snippet || !root) return;
    const display = snippet.startsWith("$$");
    const latex = display ? snippet.slice(2, -2) : snippet.slice(1, -1);
    const chip = mathChip(latex, display);
    const space = document.createTextNode(" ");
    root.focus();
    const sel = window.getSelection();
    let range = savedRange.current;
    if (!range || !root.contains(range.startContainer)) {
      range = document.createRange();
      range.selectNodeContents(root);
      range.collapse(false);
    }
    range.deleteContents();
    range.insertNode(chip);
    chip.parentNode.insertBefore(space, chip.nextSibling);
    const after = document.createRange();
    after.setStartAfter(space); after.collapse(true);
    sel.removeAllRanges(); sel.addRange(after);
    savedRange.current = after.cloneRange();
    emit();
  };

  const toggleKbd = () => {
    const vk = window.mathVirtualKeyboard; if (!vk) return;
    if (vk.visible) vk.hide(); else vk.show();
  };

  // Configure the composer's <math-field> each time it opens. Start blank and let
  // MathLive handle plain Enter natively (it makes a new line) — rawToStored
  // normalizes whatever container it uses into a clean aligned block. We only
  // intercept ⌘↵ (drop the equation in) and Tab (an "&" so the = signs line up).
  useEffect(() => {
    if (!composing) return;
    const mf = mfRef.current; if (!mf) return;
    mf.setAttribute("class", "ml-field");
    mf.value = "";
    mf.focus();
    const onKey = (e) => {
      if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
        e.preventDefault(); e.stopPropagation(); insertMath();
      } else if (e.key === "Tab" && !e.shiftKey && mf.mode !== "text") {
        e.preventDefault(); e.stopPropagation(); mf.executeCommand(["insert", "&"]);
      }
    };
    mf.addEventListener("keydown", onKey, true);
    return () => mf.removeEventListener("keydown", onKey, true);
  }, [composing]);

  return (
    <div className="math-field">
      <div className="math-bar-head">
        <span className="math-bar-hint mono">
          Write naturally · <b>Enter</b> for a new line · drop in a formatted equation with the <b>Σ</b> button
        </span>
        <button type="button" className={"math-dollar" + (composing ? " on" : "")}
          onClick={composing ? () => setComposing(false) : openComposer}
          title="Compose a formatted equation and drop it into your working">Σ math</button>
      </div>

      <div ref={edRef} className={"mf-rich " + (className || "")} contentEditable
        suppressContentEditableWarning role="textbox" aria-multiline="true"
        data-placeholder={placeholder || ""} data-empty={empty ? "1" : ""}
        onInput={emit} onKeyDown={onKeyDown}
        onKeyUp={saveRange} onMouseUp={saveRange} onBlur={saveRange} />

      {composing && (
        <div className="mf-composer">
          <div className="mf-composer-bar">
            <span className="math-bar-hint mono">
              <b>Enter</b> new row · <b>Tab</b> lines up at = · <b>/</b> fraction · sqrt · ^ power · <b>{modCombo("↵")}</b> drops it in
            </span>
            <button type="button" className="math-dollar" onClick={toggleKbd}
              title="Show/hide the on-screen math keyboard">⌨ keyboard</button>
          </div>
          <math-field ref={mfRef}></math-field>
          <div className="mf-composer-actions">
            <button type="button" className="btn btn-primary btn-sm" onClick={insertMath}>
              Insert equation <span className="kbd" style={{ borderColor: "var(--accent-ink)", color: "var(--accent-ink)", opacity: .8 }}>{modCombo("↵")}</span>
            </button>
            <button type="button" className="btn btn-sm" onClick={() => setComposing(false)}>Cancel</button>
          </div>
        </div>
      )}
    </div>
  );
}

/* ---- Data-fetch hook: {loading, error, data} ---- */
export function useData(fetcher, deps = []) {
  const [state, setState] = useState({ loading: true, error: null, data: null });
  useEffect(() => {
    let alive = true;
    setState((s) => ({ ...s, loading: true, error: null }));
    Promise.resolve().then(fetcher).then(
      (d) => { if (alive) setState({ loading: false, error: null, data: d }); },
      (e) => { if (alive) setState({ loading: false, error: e.message || String(e), data: null }); },
    );
    return () => { alive = false; };
  }, deps);
  return state;
}

/* ---- Mastery color (theme-independent via CSS vars) ---- */
export function masteryVar(score) {
  if (score >= 0.7) return "var(--good)";
  if (score >= 0.3) return "var(--warn)";
  if (score > 0) return "var(--bad)";
  return "var(--idle)";
}
export function cssVar(name) {
  return getComputedStyle(document.querySelector(".app-root") || document.body)
    .getPropertyValue(name).trim();
}

/* ---- Icons (inline stroke SVG) ---- */
export const ICONS = {
  dashboard: "M3 3h7v9H3zM14 3h7v5h-7zM14 12h7v9h-7zM3 16h7v5H3z",
  study: "M2 3h6a4 4 0 0 1 4 4v14a3 3 0 0 0-3-3H2zM22 3h-6a4 4 0 0 0-4 4v14a3 3 0 0 1 3-3h7z",
  learn: "M22 10v6M2 10l10-5 10 5-10 5z M6 12v5c3 3 9 3 12 0v-5",
  roadmap: "M9 20l-5.5 2V6L9 4m0 16l6-2m-6 2V4m6 14l5.5 2V4l-5.5 2m0 12V6m0 0L9 4",
  timer: "M12 6v6l4 2 M12 2a10 10 0 1 0 0 20 10 10 0 0 0 0-20z",
  flag: "M4 15s1-1 4-1 5 2 8 2 4-1 4-1V3s-1 1-4 1-5-2-8-2-4 1-4 1z M4 22v-7",
  skip: "M5 4l10 8-10 8zM19 5v14",
  check: "M20 6L9 17l-5-5",
  spark: "M13 2L3 14h9l-1 8 10-12h-9z",
  search: "M21 21l-4.3-4.3 M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16z",
  arrow: "M5 12h14M12 5l7 7-7 7",
  refresh: "M23 4v6h-6 M1 20v-6h6 M3.5 9a9 9 0 0 1 14.8-3.4L23 10 M1 14l4.7 4.4A9 9 0 0 0 20.5 15",
  book: "M4 19.5A2.5 2.5 0 0 1 6.5 17H20 M6.5 2H20v20H6.5A2.5 2.5 0 0 1 4 19.5v-15A2.5 2.5 0 0 1 6.5 2z",
};
export function Icon({ name, size = 16, sw = 1.8, style, className }) {
  const d = ICONS[name] || "";
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none"
      stroke="currentColor" strokeWidth={sw} strokeLinecap="round" strokeLinejoin="round"
      style={style} className={className} aria-hidden="true">
      {d.split(" M").map((seg, i) => <path key={i} d={(i ? "M" : "") + seg} />)}
    </svg>
  );
}

/* ---- Chart.js line chart that re-themes on direction change ---- */
export function LineChart({ labels, datasets, dir, height = 170, yMax, area = true, showLegend = false }) {
  const ref = useRef(null);
  const chartRef = useRef(null);
  useEffect(() => {
    if (!ref.current || !window.Chart) return;
    const ink3 = cssVar("--ink-3") || "#888";
    const grid = cssVar("--border") || "rgba(255,255,255,.08)";
    const ctx = ref.current.getContext("2d");
    if (chartRef.current) chartRef.current.destroy();
    chartRef.current = new window.Chart(ctx, {
      type: "line",
      data: {
        labels,
        datasets: datasets.map(d => {
          const col = d.color.startsWith("--") ? cssVar(d.color) : d.color;
          return {
            label: d.label, data: d.data, borderColor: col,
            backgroundColor: area ? col + "22" : "transparent",
            borderWidth: 2, pointRadius: 0, tension: .35, fill: area,
          };
        }),
      },
      options: {
        responsive: true, maintainAspectRatio: false, animation: false,
        plugins: { legend: showLegend ? { labels: { color: ink3, font: { size: 10, family: "monospace" }, boxWidth: 10, boxHeight: 2 } } : { display: false } },
        scales: {
          x: { grid: { color: grid, drawTicks: false }, ticks: { color: ink3, font: { size: 9, family: "monospace" }, maxTicksLimit: 6 } },
          y: { grid: { color: grid, drawTicks: false }, ticks: { color: ink3, font: { size: 9, family: "monospace" }, maxTicksLimit: 5 }, beginAtZero: true, max: yMax },
        },
      },
    });
    return () => { if (chartRef.current) { chartRef.current.destroy(); chartRef.current = null; } };
  }, [dir, labels, datasets, yMax, area, showLegend]);
  return <div style={{ position: "relative", height }}><canvas ref={ref}></canvas></div>;
}
