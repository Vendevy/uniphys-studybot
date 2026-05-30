/* ROADMAP / REVIEW — planner, weakest-first module ribbons, weekly plan,
   practice queue + topic recall. Data: /api/roadmap + /api/review. */
import { useState, useMemo } from "react";
import { Icon, masteryVar, useData } from "./lib.jsx";
import { getRoadmap, getReview, reviewMark } from "./api.js";

const HOURS_PER_CREDIT = 10; // UK CATS: 1 credit ≈ 10 notional learning hours.
const TIERS = {
  foundational: { label: "Foundational", cls: "high" },
  core: { label: "Core", cls: "med" },
  later: { label: "Later", cls: "low" },
};
const KIND_LAUNCH = { derivation: "derive", sanity_check: "sanity", misconception: "misconception" };
const KIND_LABEL = { derivation: "derive", sanity_check: "sanity", misconception: "misconcept" };

function dueLabel(iso) {
  if (!iso) return "Due now";
  const d = new Date(iso + "T00:00:00"); const t = new Date(); t.setHours(0, 0, 0, 0);
  const diff = Math.round((d - t) / 864e5);
  if (diff < 0) return "Overdue " + (-diff) + "d";
  if (diff === 0) return "Today";
  if (diff === 1) return "Tomorrow";
  return "in " + diff + "d";
}

export function Roadmap({ subjectId, navigate, openTopic, launchPractice }) {
  const { loading, error, data } = useData(
    () => Promise.all([getRoadmap(subjectId), getReview(subjectId)]), [subjectId]);

  const [hours, setHours] = useState(12);
  const [intensity, setIntensity] = useState(1); // ×10h/credit. 1.0 = full notional (from scratch).
  const today = useMemo(() => new Date(), []);
  const [target, setTarget] = useState(""); // empty = no target set yet (don't judge pace)
  const [expanded, setExpanded] = useState(() => new Set());
  const [marked, setMarked] = useState(() => new Set());

  const roadmap = data && data[0];
  const review = data && data[1];
  const modules = (roadmap && roadmap.ok ? roadmap.modules : []) || [];

  // Hours derive from module credits (credits × 10 × intensity), split evenly across
  // leaves and scaled by how far each is from the 0.7 mastery threshold. Mastered → 0.
  const perLeaf = (m) => ((m.credits || 15) * HOURS_PER_CREDIT * intensity) / Math.max(1, (m.leaves || []).length);
  const leafHours = (l, m) => l.score >= 0.7 ? 0 : +(perLeaf(m) * (1 - l.score / 0.7)).toFixed(1);
  const moduleHours = (m) => (m.leaves || []).reduce((s, l) => s + leafHours(l, m), 0);
  const totalHours = Math.round(modules.reduce((s, m) => s + moduleHours(m), 0));

  // Pace is only judged once a target date is set. Until then we just project
  // how long the outstanding work takes at the current pace — no scolding.
  const tgt = target ? new Date(target + "T00:00:00") : null;
  const weeksLeft = tgt ? Math.max(1, Math.round((tgt - today) / (7 * 864e5))) : null;
  const capacity = tgt ? weeksLeft * hours : null;
  const weeksToFinish = Math.max(1, Math.ceil(totalHours / Math.max(1, hours)));
  const coverage = tgt ? (totalHours ? Math.min(100, Math.round(capacity / totalHours * 100)) : 100) : null;
  const status = !tgt ? "none"
    : capacity >= totalHours * 1.05 ? "on"
    : capacity >= totalHours * 0.8 ? "behind" : "critical";
  const statusText = {
    none: `No target date set — at ${hours}h/week your ~${totalHours}h of outstanding work is about ${weeksToFinish} weeks. Set a date to track pace.`,
    on: `On track — your ~${totalHours}h of outstanding work fits comfortably in the ${Math.round(capacity)}h you have before then.`,
    behind: `Cutting it fine — ${Math.round(capacity)}h budgeted vs ~${totalHours}h needed. A couple more hours a week buys you headroom.`,
    critical: `Behind pace — at ${hours}h/week you'll cover about ${coverage}% of what's left. Add hours or push the date back.`,
  }[status];
  const statusCls = { none: "status-none", on: "status-on", behind: "status-behind", critical: "status-critical" }[status];

  // One module per week (deep focus): fill `hours`/week until a module is done,
  // then start the next module in a fresh week. No interleaving, no slivers.
  const plan = useMemo(() => {
    const weeks = [];
    for (const m of modules) {
      let rem = moduleHours(m);
      if (rem <= 0.2) continue;
      let guard = 0;
      while (rem > 0.2 && guard++ < 60) {
        const h = Math.min(hours, rem);
        weeks.push([{ code: m.code, title: m.name, h }]);
        rem -= h;
      }
    }
    return weeks;
  }, [hours, intensity, modules]);

  if (loading) return <div className="page page-enter"><div className="panel" style={{ padding: 24 }}>Loading roadmap…</div></div>;
  if (error || !roadmap || !roadmap.ok) return <div className="page page-enter"><div className="panel" style={{ padding: 24, color: "var(--bad)" }}>Couldn’t load roadmap{error ? `: ${error}` : ""}.</div></div>;

  const fmtDate = (d) => d.toLocaleDateString("en-GB", { day: "numeric", month: "short" });
  const weekDate = (w) => { const d = new Date(today); d.setDate(d.getDate() + w * 7); return fmtDate(d); };
  const finishDate = (() => { const d = new Date(today); d.setDate(d.getDate() + weeksToFinish * 7); return fmtDate(d); })();
  const showWeeks = plan.slice(0, 8);
  const toggle = (code) => setExpanded(s => { const n = new Set(s); n.has(code) ? n.delete(code) : n.add(code); return n; });

  const practiceQueue = (review && review.ok ? review.practice_due : []) || [];
  const recall = (review && review.ok ? review.due : { overdue: [], today: [], this_week: [] });
  const recallGroups = [["Overdue", recall.overdue, "var(--bad)"], ["Today", recall.today, "var(--warn)"], ["This week", recall.this_week, "var(--ink-3)"]];

  const doMark = (topicId) => { reviewMark({ topic_id: topicId }).then(() => setMarked(s => new Set([...s, topicId]))).catch(() => {}); };

  return (
    <div className="page page-enter">
      <div className="road-grid">
        {/* LEFT — study order */}
        <div>
          <p className="section-label" style={{ marginBottom: 14 }}>Recommended study order</p>

          <div className="panel signature planner">
            <div className="planner-controls">
              <div className="field">
                <span className="field-label">Target exam date</span>
                <input type="date" className="set-input planner-date" value={target} onChange={e => setTarget(e.target.value)} />
              </div>
              <div className="field">
                <span className="field-label">Hours / week</span>
                <div className="stepper">
                  <button onClick={() => setHours(h => Math.max(2, h - 1))}>−</button>
                  <span className="val tnum">{hours}</span>
                  <button onClick={() => setHours(h => Math.min(40, h + 1))}>+</button>
                </div>
              </div>
              <div className="field">
                <span className="field-label" title="× 10h per credit. 1.0× = learning from scratch; lower if you're revising taught material.">Study intensity</span>
                <div className="stepper">
                  <button onClick={() => setIntensity(v => Math.max(0.3, Math.round((v - 0.1) * 10) / 10))}>−</button>
                  <span className="val tnum">{intensity.toFixed(1)}×</span>
                  <button onClick={() => setIntensity(v => Math.min(1.5, Math.round((v + 0.1) * 10) / 10))}>+</button>
                </div>
              </div>
              <div className="planner-stats">
                <div className="pstat"><span className="pstat-v">{tgt ? weeksLeft : "~" + weeksToFinish}</span><span className="pstat-k">{tgt ? "weeks left" : "weeks of work"}</span></div>
                <div className="pstat"><span className="pstat-v">~{totalHours}h</span><span className="pstat-k">to mastery</span></div>
                {tgt
                  ? <div className="pstat"><span className="pstat-v" style={{ color: coverage >= 100 ? "var(--good)" : "var(--warn)" }}>{coverage}%</span><span className="pstat-k">coverage</span></div>
                  : <div className="pstat"><span className="pstat-v">{finishDate}</span><span className="pstat-k">done by</span></div>}
              </div>
            </div>
            <div className={"planner-status " + statusCls}>{statusText}</div>
          </div>

          <div style={{ marginTop: 16 }}>
            {modules.map((m, i) => {
              const pct = Math.round(m.mastery_pct);
              const tier = TIERS[m.tier] || TIERS.core;
              const pri = tier.cls, priLabel = tier.label;
              const left = (m.leaves || []).filter(l => l.score < 0.7);
              const mastered = (m.leaves || []).filter(l => l.score >= 0.7).length;
              const mh = Math.round(moduleHours(m));
              const open = expanded.has(m.code);
              return (
                <div className={"module-ribbon-wrap" + (open ? " open" : "")} key={i}>
                  <div className="module-ribbon" onClick={() => toggle(m.code)}>
                    <span className="mr-rank">{i + 1}</span>
                    <span className={"mr-caret" + (open ? " open" : "")}><Icon name="arrow" size={13} /></span>
                    <div className="mr-info">
                      <div className="mr-title"><span className="mr-code">{m.code}</span> {m.name.replace(m.code, "").replace(/^[\s—-]+/, "")}</div>
                      <div className="mr-meta">
                        <span className={"priority " + pri}>{priLabel}</span>
                        &nbsp;&nbsp;{mastered} mastered · {left.length} to go · ~{mh}h
                      </div>
                    </div>
                    <div className="mr-prog">
                      <div className="mr-pct" style={{ color: masteryVar(pct / 100) }}>{pct}%</div>
                      <div className="bar" style={{ marginTop: 5 }}><div className="bar-fill" style={{ width: pct + "%", background: masteryVar(pct / 100) }} /></div>
                    </div>
                  </div>
                  {open && (
                    <div className="ribbon-detail">
                      {left.length === 0 && <div className="rd-empty mono">All topics in this module are mastered. 🎉</div>}
                      {left.map((l, k) => (
                        <div className="rd-leaf" key={k}>
                          <span className="rd-dot" style={{ background: masteryVar(l.score) }} />
                          <span className="rd-name">{l.title}</span>
                          <span className="rd-h mono">~{leafHours(l, m)}h</span>
                          <div className="rd-bar"><div style={{ height: "100%", width: (l.score * 100) + "%", background: masteryVar(l.score) }} /></div>
                          <button className="mini-btn go" onClick={() => openTopic(l.topic_id)}>Learn</button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          <p className="section-label" style={{ margin: "30px 0 14px" }}>Your {showWeeks.length}-week plan</p>
          <div className="plan-timeline">
            {showWeeks.map((wk, i) => (
              <div className="plan-week" key={i}>
                <div className="pw-rail"><span className="pw-node" /><span className="pw-line" /></div>
                <div className="pw-body">
                  <div className="pw-head"><span className="pw-label">Week {i + 1}</span><span className="pw-date mono">from {weekDate(i)}</span></div>
                  <div className="pw-items">
                    {wk.map((it, k) => (
                      <span className="pw-chip" key={k}><span className="pw-chip-code">{it.code}</span> {it.title.replace(it.code, "").replace(/^[\s—-]+/, "")} <span className="pw-chip-h">{Math.round(it.h)}h</span></span>
                    ))}
                  </div>
                </div>
              </div>
            ))}
            {plan.length > 8 && <div className="plan-more mono">+ {plan.length - 8} more weeks to full coverage</div>}
          </div>

          <p className="section-label" style={{ margin: "30px 0 14px" }}>Weakest topics</p>
          <div className="queue-card">
            {(roadmap.weakest || []).length === 0 && <div className="rd-empty mono">Nothing attempted yet.</div>}
            {(roadmap.weakest || []).map((l, i) => (
              <div className="pq-item" key={i}>
                <span className="ldot" style={{ width: 7, height: 7, borderRadius: "50%", background: masteryVar(l.mastery_pct / 100), flexShrink: 0 }} />
                <div className="pq-info">
                  <div className="pq-title" style={{ fontFamily: "var(--font-ui)" }}>{l.title}</div>
                  <div className="pq-topic">{l.module}</div>
                </div>
                <span className="pq-due" style={{ color: masteryVar(l.mastery_pct / 100) }}>{Math.round(l.mastery_pct)}%</span>
                <button className="mini-btn go" onClick={() => openTopic(l.topic_id)}>Learn</button>
              </div>
            ))}
          </div>
        </div>

        {/* RIGHT — review queues */}
        <div>
          <p className="section-label" style={{ marginBottom: 14 }}>Practice queue</p>
          <div className="queue-card">
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
              <span className="mono" style={{ fontSize: 11, color: "var(--ink-3)" }}>{practiceQueue.length} due · derivations · drills · sanity checks</span>
            </div>
            {practiceQueue.length === 0 && <div className="rd-empty mono">Nothing due. Generate practice from Formulas.</div>}
            {practiceQueue.map((p, i) => (
              <div className="pq-item clickable" key={i} onClick={() => launchPractice(KIND_LAUNCH[p.kind] || p.kind, p)}>
                <span className={"pq-kind " + (KIND_LAUNCH[p.kind] || p.kind)}>{KIND_LABEL[p.kind] || p.kind}</span>
                <div className="pq-info">
                  <div className="pq-title">{p.topic_title}</div>
                  <div className="pq-topic">{(p.prompt_md || "").slice(0, 60)}</div>
                </div>
                <span className="pq-due">{dueLabel(p.next_review)}</span>
                <Icon name="arrow" size={14} style={{ color: "var(--ink-3)", flexShrink: 0 }} />
              </div>
            ))}
          </div>

          <p className="section-label" style={{ margin: "30px 0 14px" }}>Topic recall</p>
          {recallGroups.every(([, items]) => !items.length) && <div className="queue-card"><div className="rd-empty mono">No topics scheduled for recall yet.</div></div>}
          {recallGroups.map(([gname, items, color]) => {
            if (!items.length) return null;
            return (
              <div className="recall-group" key={gname}>
                <div className="recall-group-head">
                  <span className="recall-group-dot" style={{ background: color }} />
                  <span className="recall-group-title">{gname}</span>
                  <span className="recall-group-n">{items.length}</span>
                </div>
                {items.map((t, i) => (
                  <div className="recall-item" key={i} style={{ opacity: marked.has(t.topic_id) ? 0.45 : 1 }}>
                    <span className="recall-name">{t.title}</span>
                    <span className="mono" style={{ fontSize: 10.5, color }}>{dueLabel(t.next_review)}</span>
                    <div className="recall-actions">
                      <button className="mini-btn go" onClick={() => openTopic(t.topic_id)}>Quick review</button>
                      <button className="mini-btn" onClick={() => doMark(t.topic_id)} disabled={marked.has(t.topic_id)}>{marked.has(t.topic_id) ? "Marked" : "Mark"}</button>
                    </div>
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}
