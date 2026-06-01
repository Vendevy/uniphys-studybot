/* COMMAND PALETTE — global ⌘K search across pages + real backend search. */
import { useState, useEffect, useRef } from "react";
import { Icon } from "./lib.jsx";
import { search } from "./api.js";

const PAGES = [
  { label: "Dashboard", tab: "dashboard", kw: "home overview mastery" },
  { label: "Study", tab: "study", kw: "session daily questions practice" },
  { label: "Learn", tab: "learn", kw: "lessons topics" },
  { label: "Formulas", tab: "formulas", kw: "equations sheet" },
  { label: "Notebook", tab: "notebook", kw: "notes consolidation" },
  { label: "Roadmap", tab: "roadmap", kw: "plan review schedule" },
  { label: "Work", tab: "work", kw: "timer pomodoro focus stopwatch study time break tips habits" },
  { label: "Settings", tab: "settings", kw: "config options preferences" },
];
const CAT_ICON = { Pages: "arrow", Topics: "learn", Lessons: "learn", Formulas: "spark", Notes: "book", Questions: "study", PDFs: "book" };

export function CommandPalette({ onClose, go, openTopic, subjectId }) {
  const [q, setQ] = useState("");
  const [active, setActive] = useState(0);
  const [results, setResults] = useState({});
  const inputRef = useRef(null);

  useEffect(() => { if (inputRef.current) inputRef.current.focus(); }, []);

  // backend search (debounced)
  useEffect(() => {
    if (!q.trim()) { setResults({}); return; }
    const t = setTimeout(() => {
      search(q, subjectId).then(r => setResults(r && r.ok ? (r.groups || {}) : {})).catch(() => setResults({}));
    }, 140);
    return () => clearTimeout(t);
  }, [q, subjectId]);

  const goUrl = (url) => {
    try {
      const u = new URL(url, window.location.origin);
      const seg = u.pathname.split("/").filter(Boolean)[0] || "dashboard";
      const topic = u.searchParams.get("topic");
      if (seg === "learn" && topic) openTopic(+topic);
      else go(seg);
    } catch { go("dashboard"); }
    onClose();
  };

  // assemble flat, grouped item list
  const items = [];
  const terms = q.toLowerCase().split(/\s+/).filter(Boolean);
  const pageMatches = PAGES.filter(p => !terms.length || terms.every(t => (p.label + " " + p.kw).toLowerCase().includes(t)));
  pageMatches.forEach(p => items.push({ cat: "Pages", label: p.label, sub: "Go to " + p.label, run: () => { go(p.tab); onClose(); } }));
  const GROUP_TITLES = [["topics", "Topics"], ["lessons", "Lessons"], ["formulas", "Formulas"], ["notes", "Notes"], ["questions", "Questions"], ["pdfs", "PDFs"]];
  GROUP_TITLES.forEach(([key, title]) => {
    (results[key] || []).forEach(it => items.push({ cat: title, label: it.title, sub: it.snippet || "", run: () => goUrl(it.url) }));
  });

  useEffect(() => { setActive(0); }, [q, results]);
  useEffect(() => {
    const h = (e) => {
      if (e.key === "Escape") onClose();
      else if (e.key === "ArrowDown") { e.preventDefault(); setActive(a => Math.min(items.length - 1, a + 1)); }
      else if (e.key === "ArrowUp") { e.preventDefault(); setActive(a => Math.max(0, a - 1)); }
      else if (e.key === "Enter") { e.preventDefault(); const it = items[active]; if (it) it.run(); }
    };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [items, active]);

  const order = [];
  items.forEach(it => { if (!order.includes(it.cat)) order.push(it.cat); });
  let flat = -1;

  return (
    <div className="palette-scrim" onClick={onClose}>
      <div className="palette" onClick={e => e.stopPropagation()}>
        <div className="palette-input">
          <Icon name="search" size={17} style={{ color: "var(--ink-3)" }} />
          <input ref={inputRef} value={q} onChange={e => setQ(e.target.value)} placeholder="Search topics, formulas, notes, pages…" />
          <span className="kbd">esc</span>
        </div>
        <div className="palette-results">
          {items.length === 0 && <div className="palette-empty mono">{q.trim() ? `No matches for “${q}”.` : "Type to search."}</div>}
          {order.map(cat => (
            <div className="palette-group" key={cat}>
              <div className="palette-cat mono">{cat}</div>
              {items.filter(it => it.cat === cat).map(it => {
                flat++; const idx = flat;
                return (
                  <button key={idx} className={"palette-item" + (idx === active ? " active" : "")}
                    onMouseEnter={() => setActive(idx)} onClick={() => it.run()}>
                    <span className="pi-icon"><Icon name={CAT_ICON[cat] || "arrow"} size={15} /></span>
                    <span className="pi-text">
                      <span className="pi-label">{it.label}</span>
                      {it.sub && <span className="pi-sub">{it.sub}</span>}
                    </span>
                    <Icon name="arrow" size={13} style={{ color: "var(--ink-4)", flexShrink: 0 }} />
                  </button>
                );
              })}
            </div>
          ))}
        </div>
        <div className="palette-foot mono">
          <span><span className="kbd">↑↓</span> navigate</span>
          <span><span className="kbd">↵</span> open</span>
          <span><span className="kbd">esc</span> close</span>
        </div>
      </div>
    </div>
  );
}
