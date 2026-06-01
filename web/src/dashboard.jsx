/* DASHBOARD — mastery hero, accuracy trend, coverage tree, recent attempts. */
import { Icon, LineChart, MathText, masteryVar, useData, modCombo } from "./lib.jsx";
import { getDashboard } from "./api.js";

export function Dashboard({ dir, subjectId, navigate, openTopic, openPalette }) {
  const { loading, error, data } = useData(() => getDashboard(subjectId), [subjectId]);

  if (loading) return <div className="page page-enter"><div className="panel" style={{ padding: 24 }}>Loading dashboard…</div></div>;
  if (error || !data || !data.ok) return <div className="page page-enter"><div className="panel" style={{ padding: 24, color: "var(--bad)" }}>Couldn’t load dashboard{error ? `: ${error}` : ""}.</div></div>;

  const overall = data.overall_pct;
  const masteryNumColor = overall >= 70 ? "var(--good)" : overall >= 40 ? "var(--warn)" : "var(--ink)";
  const trend = data.trend && data.trend.length ? data.trend : [overall];
  const trendLabels = trend.map((_, i) => "#" + (i + 1));
  const trendMax = Math.max(70, ...trend);
  const gained = trend.length > 1 ? Math.round(trend[trend.length - 1] - trend[0]) : 0;

  return (
    <div className="page page-enter">
      <div className="dash-hero">
        <div className="panel signature hero-mastery">
          <div className="label-row">
            <span className="section-label bare">Overall Mastery</span>
            <span className="badge">{data.spec_points} spec points</span>
          </div>
          <div className="mastery-readout">
            <span className="big-number accent-glow" style={{ fontSize: 78, color: masteryNumColor }}>{overall}</span>
            <span className="pct">%</span>
          </div>
          <div className="hero-sub">{data.attempted} of {data.spec_points} topics attempted · {data.questions_answered} questions logged</div>
          <div className="hero-bar-wrap">
            <div className="bar tall"><div className="bar-fill" style={{ width: overall + "%", background: masteryNumColor }} /></div>
          </div>
        </div>
        <div className="panel signature hero-viz">
          <div className="label-row" style={{ display: "flex", justifyContent: "space-between", marginBottom: 14 }}>
            <span className="section-label bare">Accuracy trend</span>
            <span className="badge mono">{gained >= 0 ? "+" : ""}{gained} / {trend.length} pts</span>
          </div>
          <LineChart dir={dir} labels={trendLabels} height={172}
            datasets={[{ label: "accuracy", color: "--accent", data: trend }]}
            yMax={trendMax} area={true} />
        </div>
      </div>

      <div className="stat-strip">
        {[
          { v: data.spec_points, k: "Spec points" },
          { v: data.questions_answered, k: "Questions answered" },
          { v: data.accuracy + "%", k: "Accuracy" },
          { v: data.past_papers, k: "Past papers" },
        ].map((s, i) => (
          <div className="stat-cell" key={i}>
            <div className="v">{s.v}</div>
            <div className="k">{s.k}</div>
          </div>
        ))}
      </div>

      <div style={{ display: "flex", gap: 10, marginBottom: 34 }}>
        <button className="btn btn-primary btn-lg" onClick={() => navigate("study")}>
          <Icon name="spark" size={16} /> Start daily session
        </button>
        <button className="btn btn-lg" onClick={() => navigate("learn")}>
          <Icon name="learn" size={16} /> Open Learn
        </button>
        <button className="btn btn-lg btn-ghost" style={{ marginLeft: "auto" }} onClick={() => openPalette && openPalette()}>
          <Icon name="search" size={15} /> Search <span className="kbd">{modCombo("K")}</span>
        </button>
      </div>

      <p className="section-label" style={{ marginBottom: 14 }}>Recent attempts</p>
      <div style={{ marginBottom: 38 }}>
        {data.recent.length === 0 && <div className="panel" style={{ padding: 18, color: "var(--ink-3)" }}>No attempts yet — start a daily session.</div>}
        {data.recent.map((a, i) => {
          const col = a.result === "CORRECT" ? "var(--good)" : a.result === "PARTIAL" ? "var(--warn)" : "var(--bad)";
          return (
            <details className="attempt" key={i} style={{ borderColor: "color-mix(in srgb," + col + " 22%, var(--border))" }}>
              <summary>
                <span className="res" style={{ color: col }}>{a.result}</span>
                <span className="score" style={{ color: col }}>{a.marks}/{a.total}</span>
                <span className="atopic">{a.topic}</span>
                <span className="ameta">
                  <span>{a.source}</span>
                  <span>{a.time}</span>
                  <span style={{ color: "var(--ink-4)" }}>{a.date}</span>
                </span>
              </summary>
              <div className="detail">
                <div>
                  <div className="dsec-label">Question</div>
                  <div className="dsec-body"><MathText>{a.question}</MathText></div>
                </div>
                <div>
                  <div className="dsec-label">Your answer</div>
                  <div className="dsec-body">{a.answer}</div>
                </div>
                <div>
                  <div className="dsec-label">Feedback</div>
                  <div className="dsec-body"><MathText>{a.feedback}</MathText></div>
                </div>
                {a.tags && a.tags.length > 0 && (
                  <div className="dtags">
                    {a.tags.map((t, k) => <span className="tag" key={k} style={{ color: "var(--bad)" }}>{t}</span>)}
                  </div>
                )}
              </div>
            </details>
          );
        })}
      </div>

      <p className="section-label" style={{ marginBottom: 14 }}>Spec coverage</p>
      {data.modules.map((m, i) => {
        const avg = Math.round((m.avg || 0) * 100);
        return (
          <div className="cov-module" key={i}>
            <div className="cov-mod-head">
              <span className="cov-mod-code">{m.code}</span>
              <span className="cov-mod-title">{m.title}</span>
              <span className="cov-mod-avg" style={{ color: masteryVar(avg / 100) }}>{avg}%</span>
            </div>
            <div className="bar"><div className="bar-fill" style={{ width: avg + "%", background: masteryVar(avg / 100) }} /></div>
            <div className="cov-groups">
              {m.groups.map((g, j) => (
                <div key={j}>
                  <div className="cov-group-title">{g.title}</div>
                  <div className="cov-leaves">
                    {g.leaves.map((l, k) => (
                      <div className="leaf" key={k} style={{ borderLeftColor: masteryVar(l.score) }}
                        onClick={() => openTopic && openTopic(l.id)} title="Open in Learn">
                        <span className="ldot" style={{ background: masteryVar(l.score) }} />
                        <span className="lname">{l.title}</span>
                        <span className="lpct">{Math.round(l.score * 100)}%</span>
                      </div>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        );
      })}
    </div>
  );
}
