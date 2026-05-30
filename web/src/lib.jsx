/* Shared helpers: math rendering, icons, charts, color logic.
   Ported from the design prototype's lib.jsx into an ES module.
   KaTeX and Chart.js are loaded from CDN in index.html and used as globals. */
import { useState, useEffect, useLayoutEffect, useRef, useMemo } from "react";

/* ---- KaTeX ---- */
// Some providers double-escape LaTeX commands inside JSON, so a parsed lesson can
// carry "\\substack" / "\\frac" (two backslashes) where KaTeX needs one — it then
// reads `\\` as a row break and renders the command name as literal text. Collapse
// an *exactly*-double backslash before a letter back to a single command backslash;
// leave lone `\` and genuine `\\` row breaks (three+ slashes, or `\\` before space/&)
// untouched.
export function normalizeTex(tex) {
  return (tex || "").replace(/(\\+)([a-zA-Z])/g, (m, slashes, ch) =>
    slashes.length === 2 ? "\\" + ch : m);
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

/* ---- Math input: MathLive visual equation editor ----
   A <math-field> (MathLive, loaded from CDN in index.html). The student types
   naturally — "/" makes a fraction, "sqrt" a root, "^"/"_" powers/subscripts,
   "\name" for Greek/symbols. Enter starts a new line and Tab drops an "&" so the
   = signs line up; the "Aa text" button switches to prose typing. The component
   keeps the same {value, onChange} contract as the old symbol toolbar: `value`
   is the answer string with $…$/$$…$$ delimiters (what the grader + KaTeX preview
   consume), while the field itself holds the raw LaTeX (an aligned block). */
const BS = String.fromCharCode(92);            // a single backslash
const ENV_OPEN = BS + "begin{aligned}";
const ENV_CLOSE = BS + "end{aligned}";

// Raw MathLive LaTeX (an aligned block) -> stored answer string. Each row gets an
// alignment "&" before its first "=" so the = signs line up even without Tab; a
// lone expression stays inline $…$; multi-row becomes a $$\begin{aligned}…$$ block
// (KaTeX renders it). Returns "" when effectively empty.
function rawToStored(raw) {
  let v = (raw || "").trim();
  if (!v) return "";
  v = v.split(BS + "placeholder{}").join("");
  let body = v;
  if (v.indexOf(ENV_OPEN) === 0 && v.endsWith(ENV_CLOSE))
    body = v.slice(ENV_OPEN.length, v.length - ENV_CLOSE.length);
  const rows = body.split(BS + BS).map(s => s.trim()).filter(s => s.length > 0);
  if (rows.length === 0) return "";
  if (rows.length === 1) {
    const r = rows[0].split("&").join("").trim();
    return r ? "$" + r + "$" : "";
  }
  const aligned = rows.map(row => {
    if (row.indexOf("&") >= 0) return row;
    const eq = row.indexOf("=");
    return eq >= 0 ? row.slice(0, eq) + "&" + row.slice(eq) : "&" + row;
  });
  return "$$" + ENV_OPEN + aligned.join(" " + BS + BS + " ") + ENV_CLOSE + "$$";
}

// Stored answer string -> raw LaTeX to load into the field, always wrapped in an
// aligned block so the field stays multiline / alignable.
function storedToRaw(stored) {
  let v = (stored || "").trim();
  if (!v) return ENV_OPEN + ENV_CLOSE;
  if (v.startsWith("$$") && v.endsWith("$$")) v = v.slice(2, -2).trim();
  else if (v.startsWith("$") && v.endsWith("$")) v = v.slice(1, -1).trim();
  return v.indexOf(ENV_OPEN) === 0 ? v : ENV_OPEN + v + ENV_CLOSE;
}

export function MathField({ value, onChange, placeholder, className = "answer-box" }) {
  const ref = useRef(null);
  const emitted = useRef(value || "");      // last value we emitted, to skip echo re-seeds
  const onChangeRef = useRef(onChange);
  const [textMode, setTextMode] = useState(false);

  useEffect(() => { onChangeRef.current = onChange; });

  // one-time wiring once the <math-field> is in the DOM
  useEffect(() => {
    const mf = ref.current;
    if (!mf) return;
    mf.setAttribute("class", "ml-field " + (className || ""));
    if (placeholder) mf.setAttribute("placeholder", placeholder);
    mf.value = storedToRaw(value);
    emitted.current = value || "";

    const onInput = () => {
      const stored = rawToStored(mf.value);
      emitted.current = stored;
      onChangeRef.current(stored);
      setTextMode(mf.mode === "text");
    };
    const onKey = (e) => {
      // Tab drops an alignment "&" column (= signs line up) instead of leaving
      // the field. Shift+Tab keeps the default focus-out as an escape hatch.
      if (e.key === "Tab" && !e.shiftKey && mf.mode !== "text") {
        e.preventDefault(); e.stopPropagation();
        mf.executeCommand(["insert", "&"]);
      }
    };
    const onSel = () => setTextMode(mf.mode === "text");
    mf.addEventListener("input", onInput);
    mf.addEventListener("keydown", onKey, true);
    mf.addEventListener("selection-change", onSel);
    return () => {
      mf.removeEventListener("input", onInput);
      mf.removeEventListener("keydown", onKey, true);
      mf.removeEventListener("selection-change", onSel);
    };
  }, []);

  // external value changes (e.g. reset to "" on next question) re-seed the field
  useEffect(() => {
    const mf = ref.current;
    if (!mf) return;
    if ((value || "") !== (emitted.current || "")) {
      mf.value = storedToRaw(value);
      emitted.current = value || "";
      setTextMode(mf.mode === "text");
    }
  }, [value]);

  const toggleText = () => {
    const mf = ref.current; if (!mf) return;
    const toText = mf.mode !== "text";
    mf.executeCommand(["switchMode", toText ? "text" : "math"]);
    mf.focus();
    setTextMode(toText);
  };
  const toggleKbd = () => {
    const vk = window.mathVirtualKeyboard; if (!vk) return;
    if (vk.visible) vk.hide(); else vk.show();
  };

  return (
    <div className="math-field">
      <div className="math-bar-head">
        <span className="math-bar-hint mono">
          type naturally · <b>Enter</b> new line · <b>Tab</b> line up at = · <b>/</b> fraction · sqrt · ^ power
        </span>
        <button type="button" className="math-dollar" onClick={toggleText}
          title="Switch between math entry and plain-text typing">{textMode ? "Σ math" : "Aa text"}</button>
        <button type="button" className="math-dollar" onClick={toggleKbd}
          title="Show/hide the on-screen math keyboard">⌨ keyboard</button>
      </div>
      <math-field ref={ref}></math-field>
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
