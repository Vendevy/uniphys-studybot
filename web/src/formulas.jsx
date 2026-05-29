/* FORMULAS — searchable KaTeX equation library, grouped by module. */
import { useState } from "react";
import { Icon, Tex, useData } from "./lib.jsx";
import { getFormulas } from "./api.js";

export function Formulas({ subjectId, launchPractice, openTopic }) {
  const [q, setQ] = useState("");
  const [mod, setMod] = useState("all");
  const { loading, error, data } = useData(() => getFormulas(subjectId), [subjectId]);

  if (loading) return <div className="page page-enter"><div className="panel" style={{ padding: 24 }}>Loading formulas…</div></div>;
  if (error || !data || !data.ok) return <div className="page page-enter"><div className="panel" style={{ padding: 24, color: "var(--bad)" }}>Couldn’t load formulas{error ? `: ${error}` : ""}.</div></div>;

  const all = data.formulas || [];
  const modules = ["all", ...Array.from(new Set(all.map(f => f.module)))];

  const filtered = all.filter(f => {
    if (mod !== "all" && f.module !== mod) return false;
    if (!q.trim()) return true;
    const hay = (f.name + " " + (f.topic_title || "") + " " + (f.symbols || "") + " " + f.module).toLowerCase();
    return q.toLowerCase().split(/\s+/).every(t => hay.includes(t));
  });

  const groups = {};
  filtered.forEach(f => { (groups[f.module] = groups[f.module] || []).push(f); });

  return (
    <div className="page page-enter">
      <div className="formulas-head">
        <div>
          <h1 className="set-h1 display">Formula sheet</h1>
          <p className="set-desc">Every equation Claude emits during a lesson lands here. Search by name, symbol or topic — then derive it or pressure-test it.</p>
        </div>
        <span className="mono" style={{ color: "var(--ink-3)", fontSize: 12 }}>{filtered.length} / {all.length}</span>
      </div>

      <div className="formula-controls">
        <div className="formula-search">
          <Icon name="search" size={15} style={{ color: "var(--ink-3)" }} />
          <input value={q} onChange={e => setQ(e.target.value)} placeholder="Filter formulas…  e.g. momentum, ω, photon" />
          {q && <button className="fs-clear" onClick={() => setQ("")}>×</button>}
        </div>
        <div className="formula-mods">
          {modules.map(m => (
            <button key={m} className={"fmod" + (mod === m ? " on" : "")} onClick={() => setMod(m)}>{m === "all" ? "All" : m}</button>
          ))}
        </div>
      </div>

      {all.length === 0 && <div className="empty-state mono" style={{ padding: "40px 0", textAlign: "center", color: "var(--ink-3)" }}>No formulas yet — they’re captured automatically as you generate lessons.</div>}
      {all.length > 0 && filtered.length === 0 && <div className="empty-state mono" style={{ padding: "40px 0", textAlign: "center", color: "var(--ink-3)" }}>No formulas match “{q}”.</div>}

      {Object.keys(groups).map(code => (
        <div key={code} style={{ marginBottom: 26 }}>
          <p className="section-label" style={{ marginBottom: 14 }}>{code}</p>
          <div className="formula-grid">
            {groups[code].map(f => (
              <div className="formula-card" key={f.id}>
                <div className="fc-top">
                  <span className="fc-name">{f.name}</span>
                  <span className="badge mode-comp" style={{ opacity: .85 }}>{f.module}</span>
                </div>
                <div className="fc-eq eq-hero"><Tex tex={f.latex} display /></div>
                <button className="fc-topic" onClick={() => openTopic && openTopic(f.topic_id)}>
                  <Icon name="learn" size={12} /> {f.topic_title}
                </button>
                <div className="fc-actions">
                  <button className="eq-mini-btn" onClick={() => launchPractice("derive", f.id)}><Icon name="spark" size={11} style={{ verticalAlign: "-1px" }} /> Derive it</button>
                  <button className="eq-mini-btn" onClick={() => launchPractice("sanity", f.id)}>⚖ Sanity check</button>
                </div>
              </div>
            ))}
          </div>
        </div>
      ))}
    </div>
  );
}
