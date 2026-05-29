/* Shared helpers: math rendering, icons, charts, color logic.
   Ported from the design prototype's lib.jsx into an ES module.
   KaTeX and Chart.js are loaded from CDN in index.html and used as globals. */
import { useState, useEffect, useLayoutEffect, useRef, useMemo } from "react";

/* ---- KaTeX ---- */
export function texToHtml(tex, display) {
  try {
    return window.katex.renderToString(tex, { displayMode: !!display, throwOnError: false });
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
  return <>{blocks.map((b, i) => {
    const lines = b.split("\n").filter(l => l.trim());
    const isList = lines.length > 0 && lines.every(l => /^\s*[-*]\s+/.test(l));
    if (isList) {
      return <ul key={i} className="md-list">{lines.map((l, k) =>
        <li key={k}><MdInline text={l.replace(/^\s*[-*]\s+/, "")} /></li>)}</ul>;
    }
    return <p key={i} className="md-p"><MdInline text={b.replace(/\n/g, " ")} /></p>;
  })}</>;
}

/* ---- Math input: textarea + symbol toolbar + live $…$ preview ----
   Click a symbol to insert its LaTeX at the cursor (selection is wrapped if you
   had text selected). When the cursor isn't already inside a $…$ region the
   snippet is auto-wrapped in $…$, so beginners don't have to know the syntax.
   The "‸" character in a template marks where the cursor lands afterwards. */
const MATH_GROUPS = [
  { name: "Calculus", tools: [
    { lab: "∫",    tex: "\\int ‸",           title: "integral" },
    { lab: "∫ᵇₐ",  tex: "\\int_{‸}^{} ",     title: "definite integral  \\int_a^b" },
    { lab: "∮",    tex: "\\oint ‸",          title: "contour integral" },
    { lab: "∬",    tex: "\\iint ‸",          title: "double integral" },
    { lab: "∂",    tex: "\\partial ‸",       title: "partial derivative" },
    { lab: "∇",    tex: "\\nabla ‸",         title: "nabla / del operator" },
    { lab: "d/dx", tex: "\\frac{d}{d‸}",     title: "derivative" },
    { lab: "∑",    tex: "\\sum_{‸}^{} ",     title: "summation" },
    { lab: "∏",    tex: "\\prod_{‸}^{} ",    title: "product" },
    { lab: "lim",  tex: "\\lim_{‸ \\to 0} ", title: "limit" },
  ] },
  { name: "Structure", tools: [
    { lab: "x⁄y",  tex: "\\frac{‸}{}",        title: "fraction" },
    { lab: "√",    tex: "\\sqrt{‸}",          title: "square root" },
    { lab: "ⁿ√",   tex: "\\sqrt[‸]{}",        title: "nth root" },
    { lab: "xⁿ",   tex: "^{‸}",               title: "superscript / power" },
    { lab: "xₙ",   tex: "_{‸}",               title: "subscript" },
    { lab: "()",   tex: "\\left( ‸ \\right)", title: "auto-sized brackets" },
    { lab: "v⃗",   tex: "\\vec{‸}",           title: "vector" },
    { lab: "x̂",    tex: "\\hat{‸}",           title: "unit vector / hat" },
    { lab: "ẋ",    tex: "\\dot{‸}",           title: "time derivative (dot)" },
  ] },
  { name: "Greek", tools: [
    { lab: "α", tex: "\\alpha " }, { lab: "β", tex: "\\beta " }, { lab: "γ", tex: "\\gamma " },
    { lab: "δ", tex: "\\delta " }, { lab: "ε", tex: "\\epsilon " }, { lab: "θ", tex: "\\theta " },
    { lab: "λ", tex: "\\lambda " }, { lab: "μ", tex: "\\mu " }, { lab: "ν", tex: "\\nu " },
    { lab: "π", tex: "\\pi " }, { lab: "ρ", tex: "\\rho " }, { lab: "σ", tex: "\\sigma " },
    { lab: "τ", tex: "\\tau " }, { lab: "φ", tex: "\\phi " }, { lab: "ψ", tex: "\\psi " },
    { lab: "ω", tex: "\\omega " }, { lab: "Δ", tex: "\\Delta " }, { lab: "Ω", tex: "\\Omega " },
    { lab: "Φ", tex: "\\Phi " }, { lab: "Σ", tex: "\\Sigma " },
  ] },
  { name: "Operators", tools: [
    { lab: "·", tex: "\\cdot " }, { lab: "×", tex: "\\times " }, { lab: "±", tex: "\\pm " },
    { lab: "≈", tex: "\\approx " }, { lab: "≠", tex: "\\neq " }, { lab: "≤", tex: "\\leq " },
    { lab: "≥", tex: "\\geq " }, { lab: "→", tex: "\\to " }, { lab: "∞", tex: "\\infty " },
    { lab: "∝", tex: "\\propto " }, { lab: "°", tex: "^{\\circ} " },
  ] },
];

export function MathField({ value, onChange, placeholder, className = "answer-box" }) {
  const taRef = useRef(null);
  const caret = useRef(null); // pending cursor position to restore after a render
  const [showTools, setShowTools] = useState(true);

  // restore cursor + focus after an insert updates the controlled value
  useLayoutEffect(() => {
    if (caret.current != null && taRef.current) {
      taRef.current.focus();
      taRef.current.setSelectionRange(caret.current, caret.current);
      caret.current = null;
    }
  });

  const selection = () => {
    const ta = taRef.current;
    if (ta && document.activeElement === ta) return [ta.selectionStart, ta.selectionEnd];
    return [value.length, value.length]; // not focused → append at end
  };

  const insert = (template) => {
    const [start, end] = selection();
    const before = value.slice(0, start), sel = value.slice(start, end), after = value.slice(end);
    const inMath = (before.match(/\$/g) || []).length % 2 === 1;

    let body = template, markerAt = body.indexOf("‸");
    if (markerAt >= 0) body = body.slice(0, markerAt) + sel + body.slice(markerAt + 1);
    else { markerAt = body.length; body += sel; }
    let caretInBody = markerAt + sel.length;

    if (!inMath) { body = "$" + body + "$"; caretInBody += 1; } // auto-enter math mode
    caret.current = start + caretInBody;
    onChange(before + body + after);
  };

  const wrapDollars = () => {
    const [start, end] = selection();
    const before = value.slice(0, start), sel = value.slice(start, end), after = value.slice(end);
    caret.current = start + 1 + sel.length;
    onChange(before + "$" + sel + "$" + after);
  };

  return (
    <div className="math-field">
      <div className="math-bar-head">
        <button type="button" className="math-toggle" onClick={() => setShowTools(s => !s)}>
          {showTools ? "▾" : "▸"} Symbols
        </button>
        <button type="button" className="math-dollar" onClick={wrapDollars}
          title="Wrap the selected text in $…$ so it renders as math">$…$</button>
        <span className="math-bar-hint mono">click a symbol — the LaTeX is inserted and wrapped in $…$ for you</span>
      </div>
      {showTools && (
        <div className="math-toolbar">
          {MATH_GROUPS.map((grp, gi) => (
            <div className="math-group" key={gi}>
              {grp.tools.map((t, ti) => (
                <button type="button" key={ti} className="math-tool" title={t.title || t.tex.trim()}
                  onClick={() => insert(t.tex)}>{t.lab}</button>
              ))}
            </div>
          ))}
        </div>
      )}
      <textarea ref={taRef} className={className} value={value} placeholder={placeholder}
        onChange={e => onChange(e.target.value)} />
      {value.includes("$") && (
        <div className="math-preview">
          <span className="math-preview-label mono">preview</span>
          <div className="math-preview-body"><MathText>{value}</MathText></div>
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
