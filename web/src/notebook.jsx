/* NOTEBOOK — consolidation notes grouped by topic (server-grouped). */
import { MathText, Markdown, useData } from "./lib.jsx";
import { getNotebook } from "./api.js";

export function Notebook({ subjectId }) {
  const { loading, error, data } = useData(() => getNotebook(subjectId), [subjectId]);

  if (loading) return <div className="page page-enter"><div className="panel" style={{ padding: 24 }}>Loading notes…</div></div>;
  if (error || !data || !data.ok) return <div className="page page-enter"><div className="panel" style={{ padding: 24, color: "var(--bad)" }}>Couldn’t load notebook{error ? `: ${error}` : ""}.</div></div>;

  const groups = data.groups || [];
  const total = groups.reduce((s, g) => s + g.notes.length, 0);

  return (
    <div className="page page-enter">
      <div className="formulas-head">
        <div>
          <h1 className="set-h1 display">Notebook</h1>
          <p className="set-desc">Every consolidation note you’ve written, grouped by topic. These are the things you told yourself after getting something wrong — your personal errata.</p>
        </div>
        <span className="mono" style={{ color: "var(--ink-3)", fontSize: 12 }}>{total} notes</span>
      </div>

      {total === 0 && (
        <div className="panel" style={{ padding: 28, color: "var(--ink-3)" }}>
          No notes yet. After a study session, the consolidation notes you write in “Review &amp; consolidate” land here.
        </div>
      )}

      <div className="nb-wrap">
        {groups.map((g, i) => (
          <div className="nb-group" key={i}>
            <div className="nb-group-head">
              <span className="nb-topic">{g.title}</span>
              <span className="nb-module mono">{g.code}</span>
              <span className="nb-count mono">{g.notes.length}</span>
            </div>
            {g.notes.map((n, j) => {
              const ratio = n.total ? (n.marks || 0) / n.total : 0;
              const c = !n.total ? "var(--ink-3)" : ratio >= 0.8 ? "var(--good)" : ratio >= 0.5 ? "var(--warn)" : "var(--bad)";
              return (
                <div className="nb-note" key={j}>
                  <div className="nb-note-meta">
                    {n.total != null && <span className="nb-marks mono" style={{ color: c }}>{n.marks}/{n.total}</span>}
                    {n.source && <span className="nb-src mono">{n.source}</span>}
                    <span className="nb-date mono">{n.date}</span>
                  </div>
                  {n.question && (
                    <details className="nb-q">
                      <summary>Question</summary>
                      <div className="nb-q-body"><MathText>{n.question}</MathText></div>
                    </details>
                  )}
                  {n.misconceptions && n.misconceptions.length > 0 && (
                    <details className="nb-q">
                      <summary>Common misconceptions</summary>
                      <div className="nb-q-body"><ul className="md-list">{n.misconceptions.map((m, k) => <li key={k}><MathText>{m}</MathText></li>)}</ul></div>
                    </details>
                  )}
                  <div className="nb-note-body"><Markdown>{n.body}</Markdown></div>
                </div>
              );
            })}
          </div>
        ))}
      </div>
    </div>
  );
}
