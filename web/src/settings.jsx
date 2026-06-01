/* SETTINGS — study defaults, generation, API keys, export.
   Persists to the real `settings` table via /api/settings. */
import { useState, useEffect } from "react";
import { Icon, useData } from "./lib.jsx";
import { getSettings, saveSettings, getModelOptions } from "./api.js";

const DEFAULTS = {
  daily_new: "7", daily_recall: "3", default_difficulty: "3", default_mode: "daily",
  gen_provider: "anthropic", gen_model: "claude-sonnet-4-6",
  past_paper_anchor: "1", calculus_rule: "0",
  anthropic_key: "", gemini_key: "", deepseek_key: "",
};
const DIFFS = [{ n: 3, t: "Standard" }, { n: 4, t: "Hard" }, { n: 5, t: "Very hard" }];

function Switch({ on, onChange }) {
  return <button className={"switch" + (on ? " on" : "")} onClick={() => onChange(!on)} role="switch" aria-checked={on}><span className="switch-knob" /></button>;
}
function Row({ label, help, children }) {
  return (
    <div className="set-row">
      <div className="set-row-info"><div className="set-label">{label}</div>{help && <div className="set-help">{help}</div>}</div>
      <div className="set-control">{children}</div>
    </div>
  );
}

export function Settings({ subjectId }) {
  const { data, loading } = useData(() => getSettings(), []);
  const { data: modelOpts } = useData(() => getModelOptions(), []);
  const [s, setS] = useState(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => {
    if (data && data.ok) setS({ ...DEFAULTS, ...(data.values || {}) });
    else if (data && !data.ok) setS({ ...DEFAULTS });
  }, [data]);

  const flash = () => { setSaved(true); clearTimeout(window.__saveT); window.__saveT = setTimeout(() => setSaved(false), 1600); };
  const set = (patch) => {
    setS(prev => ({ ...prev, ...patch }));
    saveSettings(patch).then(flash).catch(() => {});
  };
  const reset = () => { setS({ ...DEFAULTS }); saveSettings(DEFAULTS).then(flash).catch(() => {}); };

  if (loading || !s) return <div className="page page-enter"><div className="panel" style={{ padding: 24 }}>Loading settings…</div></div>;

  const num = (k, d) => parseInt(s[k] ?? d, 10) || 0;
  const on = (k) => s[k] === "1" || s[k] === "true";
  const providers = (modelOpts && modelOpts.ok ? modelOpts.providers : []) || [];
  const keyStatus = (v) => v && v.length > 4;

  return (
    <div className="page page-enter">
      <div className="set-wrap">
        <div className="set-top">
          <div>
            <h1 className="set-h1 display">Settings</h1>
            <p className="set-desc">Tune study defaults and generation. Values persist to the <span className="mono">settings</span> table.</p>
          </div>
          <span className={"save-pill" + (saved ? " show" : "")}><Icon name="check" size={13} /> Saved</span>
        </div>

        <div className="panel signature set-section">
          <p className="section-label bare">Study defaults</p>
          <Row label="New questions per session" help="DAILY_NEW · generated on your weakest topics">
            <div className="stepper">
              <button onClick={() => set({ daily_new: String(Math.max(1, num("daily_new", 7) - 1)) })}>−</button>
              <span className="val tnum">{num("daily_new", 7)}</span>
              <button onClick={() => set({ daily_new: String(Math.min(15, num("daily_new", 7) + 1)) })}>+</button>
            </div>
          </Row>
          <Row label="Recall questions per session" help="DAILY_RECALL · spaced-review questions">
            <div className="stepper">
              <button onClick={() => set({ daily_recall: String(Math.max(0, num("daily_recall", 3) - 1)) })}>−</button>
              <span className="val tnum">{num("daily_recall", 3)}</span>
              <button onClick={() => set({ daily_recall: String(Math.min(10, num("daily_recall", 3) + 1)) })}>+</button>
            </div>
          </Row>
          <Row label="Default difficulty" help="Starting level when you open a new session">
            <div className="seg">{DIFFS.map(d => <button key={d.n} className={num("default_difficulty", 3) === d.n ? "on" : ""} onClick={() => set({ default_difficulty: String(d.n) })}>{d.n}</button>)}</div>
          </Row>
          <Row label="Default mode">
            <div className="seg">
              <button className={s.default_mode === "daily" ? "on" : ""} onClick={() => set({ default_mode: "daily" })}>Daily</button>
              <button className={s.default_mode === "mock" ? "on" : ""} onClick={() => set({ default_mode: "mock" })}>Mock paper</button>
            </div>
          </Row>
        </div>

        <div className="panel signature set-section">
          <p className="section-label bare">Generation</p>
          <Row label="Model" help="Where question/lesson generation is routed">
            <select className="set-select" value={s.gen_provider + "|" + s.gen_model}
              onChange={e => { const [p, m] = e.target.value.split("|"); set({ gen_provider: p, gen_model: m }); }}>
              {providers.map((p, i) => <option key={i} value={p.id + "|" + p.model}>{p.label}</option>)}
              {!providers.some(p => p.id + "|" + p.model === s.gen_provider + "|" + s.gen_model) &&
                <option value={s.gen_provider + "|" + s.gen_model}>{s.gen_provider} · {s.gen_model}</option>}
            </select>
          </Row>
          <Row label="Past-paper style anchor" help="Inject one past-paper question as a style reference">
            <Switch on={on("past_paper_anchor")} onChange={v => set({ past_paper_anchor: v ? "1" : "0" })} />
          </Row>
          <Row label="Calculus rule" help="Forbid dx/dt, integrals & ODEs in generated questions">
            <Switch on={on("calculus_rule")} onChange={v => set({ calculus_rule: v ? "1" : "0" })} />
          </Row>
        </div>

        <div className="panel signature set-section">
          <p className="section-label bare">API keys</p>
          {[["anthropic_key", "Anthropic", "Question generation & grading"], ["gemini_key", "Gemini", "Cheap PDF extraction"], ["deepseek_key", "DeepSeek", "Alternative generation provider"]].map(([k, label, help]) => (
            <Row key={k} label={label} help={help}>
              <div className="key-field">
                <span className={"key-dot" + (keyStatus(s[k]) ? " ok" : "")} />
                <input className="set-input mono" type="password" value={s[k] || ""} placeholder="not set"
                  onChange={e => setS(prev => ({ ...prev, [k]: e.target.value }))}
                  onBlur={e => set({ [k]: e.target.value })} />
              </div>
            </Row>
          ))}
        </div>

        <div className="panel signature set-section">
          <p className="section-label bare">Data &amp; export</p>
          <Row label="Export your data" help="SQLite DB, notes, or full progress JSON">
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
              <a className="btn" href="/export/db"><Icon name="arrow" size={13} /> .db</a>
              <a className="btn" href={"/export/notes?subject=" + (subjectId || "")}><Icon name="arrow" size={13} /> notes.md</a>
              <a className="btn" href={"/export/progress?subject=" + (subjectId || "")}><Icon name="arrow" size={13} /> progress.json</a>
            </div>
          </Row>
          <Row label="Reset settings" help="Restore every value on this page to its default">
            <button className="btn" onClick={reset} style={{ color: "var(--bad)", borderColor: "color-mix(in srgb, var(--bad) 40%, transparent)" }}>
              <Icon name="refresh" size={13} /> Reset to defaults
            </button>
          </Row>
        </div>
      </div>
    </div>
  );
}
