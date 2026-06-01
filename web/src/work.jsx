/* WORK — the study-session hub. A global focus timer (Pomodoro or stopwatch) with
   inactivity check-ins, simple stats + a 14-day focus graph, and a horizontal strip
   of study tips along the bottom. The timer itself lives in timer.jsx so its state
   is shared with the rest of the app (mini-widget, tab title). */
import { useState, useEffect, useMemo } from "react";
import { Icon, LineChart } from "./lib.jsx";
import { useTimer, fmtClock, fmtMins } from "./timer.jsx";

// [title, body] — bodies use [Label](tab) tokens that become inline tab-jump links.
const TIPS = [
  ["Read your own sources first",
    "Read your uploaded textbook and notes in [Learn](learn) before any AI summary — the lesson is a second pass, not the source."],
  ["Struggle before you reach for help",
    "Give a hard problem a real attempt before a hint or the AI. Being stuck is exactly where the learning happens."],
  ["Aim at your weakest topics",
    "Don't re-drill what's comfortable. The [Dashboard](dashboard) shows your weak spots and [Study](study) targets them."],
  ["Recall, don't re-read",
    "Close the book and rebuild it from a blank page. The [Study](study) questions are built for retrieval, not re-reading."],
  ["Little and often beats cramming",
    "Short daily sprints beat rare marathons. Let the [Roadmap](roadmap) pace you and trust the recall queue."],
  ["Understand where a formula comes from",
    "A formula you can re-derive you can't misapply. Use [Formulas](formulas) as a map, not a crutch."],
  ["Turn every mistake into a note",
    "Right after an error, write the fix as a [Notebook](notebook) note — that errata is where it cements."],
  ["Treat the AI as a fallible tutor",
    "It can be confidently wrong. Use it to get unstuck, then check it against your PDFs and the units."],
  ["Explain it simply",
    "If you can't teach it in plain words, you don't understand it yet — the stumbles show you the gaps."],
];

function TipBody({ text, navigate }) {
  const out = [];
  const re = /\[([^\]]+)\]\(([a-z]+)\)/g;
  let i = 0, m, k = 0;
  while ((m = re.exec(text)) !== null) {
    if (m.index > i) out.push(text.slice(i, m.index));
    const tab = m[2], label = m[1];
    out.push(<button type="button" key={k++} className="work-tablink" onClick={() => navigate(tab)}>{label}</button>);
    i = m.index + m[0].length;
  }
  if (i < text.length) out.push(text.slice(i));
  return <>{out}</>;
}

function Stepper({ value, set, min, max, step = 1, suffix }) {
  return (
    <div className="work-step">
      <button type="button" onClick={() => set(Math.max(min, value - step))} aria-label="decrease">−</button>
      <span className="work-step-val mono">{value} {suffix}</span>
      <button type="button" onClick={() => set(Math.min(max, value + step))} aria-label="increase">+</button>
    </div>
  );
}
function Toggle({ on, set }) {
  return <button type="button" className={"switch" + (on ? " on" : "")} onClick={() => set(!on)} role="switch" aria-checked={on}><span className="switch-knob" /></button>;
}

function Options({ t }) {
  const p = t.prefs, up = t.updatePrefs;
  const Row = ({ label, children }) => (
    <div className="work-opt"><span className="work-opt-label">{label}</span>{children}</div>
  );
  return (
    <div className="work-opts">
      {p.mode === "pomodoro" && (
        <>
          <Row label="Focus"><Stepper value={p.workMin} set={(v) => up({ workMin: v })} min={5} max={90} step={5} suffix="min" /></Row>
          <Row label="Short break"><Stepper value={p.shortMin} set={(v) => up({ shortMin: v })} min={1} max={30} suffix="min" /></Row>
          <Row label="Long break"><Stepper value={p.longMin} set={(v) => up({ longMin: v })} min={5} max={45} step={5} suffix="min" /></Row>
          <Row label="Long break every"><Stepper value={p.longEvery} set={(v) => up({ longEvery: v })} min={2} max={8} suffix="cycles" /></Row>
          <Row label="Auto-start next phase"><Toggle on={p.autoAdvance} set={(v) => up({ autoAdvance: v })} /></Row>
        </>
      )}
      <Row label="Inactivity check-in"><Toggle on={p.checkIn} set={(v) => up({ checkIn: v })} /></Row>
      {p.checkIn && (
        <>
          <Row label="Check in every"><Stepper value={p.checkInEveryMin} set={(v) => up({ checkInEveryMin: v })} min={2} max={60} suffix="min" /></Row>
          <Row label="Auto-pause after"><Stepper value={p.checkInGraceSec} set={(v) => up({ checkInGraceSec: v })} min={10} max={120} step={5} suffix="sec" /></Row>
        </>
      )}
    </div>
  );
}

const RING_R = 96, RING_C = 2 * Math.PI * RING_R;

const GearIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z" />
  </svg>
);

export function Work({ dir, navigate }) {
  const t = useTimer();
  const [showOpts, setShowOpts] = useState(false);
  const [tipIdx, setTipIdx] = useState(0);
  // Tips advance one at a time; a manual pick resets the dwell timer.
  useEffect(() => {
    const id = setInterval(() => setTipIdx((i) => (i + 1) % TIPS.length), 8000);
    return () => clearInterval(id);
  }, [tipIdx]);
  if (!t) return null;
  const { run, prefs, remaining, elapsed, progress, phaseLabel, stats } = t;
  const display = run.mode === "pomodoro" ? remaining : elapsed;
  const startLabel = run.running ? "Pause" : elapsed > 0 ? "Resume" : "Start";

  // Memoise chart inputs on the per-minute data, so the live 1-second ticks don't
  // rebuild the chart every second — only when a whole minute of focus accrues.
  const minsSig = stats.days.map((d) => d.min).join(",");
  const chartLabels = useMemo(() => stats.days.map((d) => d.label), [minsSig]);
  const chartData = useMemo(() => [{ label: "min", color: "--accent", data: stats.days.map((d) => d.min) }], [minsSig]);

  return (
    <div className="page page-enter">
      <div className="formulas-head">
        <div>
          <h1 className="set-h1 display">Work</h1>
          <p className="set-desc">Start a focus timer, keep yourself honest, and watch the hours add up. Pick Pomodoro for structured sprints or a plain stopwatch for open-ended study — it keeps running wherever you go in the app.</p>
        </div>
      </div>

      <div className="work-grid">
        <div className="panel signature work-timer">
          <div className="work-timer-top">
            <div className="seg work-mode">
              <button className={run.mode === "pomodoro" ? "on" : ""} onClick={() => t.setMode("pomodoro")}>Pomodoro</button>
              <button className={run.mode === "stopwatch" ? "on" : ""} onClick={() => t.setMode("stopwatch")}>Stopwatch</button>
            </div>
            <button className={"work-gear" + (showOpts ? " on" : "")} onClick={() => setShowOpts((s) => !s)} title="Timer options" aria-label="Timer options"><GearIcon /></button>
          </div>

          <div className="tmr-ring-wrap">
            <svg viewBox="0 0 220 220" className="tmr-ring" aria-hidden="true">
              <circle className="tmr-ring-bg" cx="110" cy="110" r={RING_R} />
              <circle className="tmr-ring-fg" cx="110" cy="110" r={RING_R} transform="rotate(-90 110 110)"
                style={{ strokeDasharray: RING_C, strokeDashoffset: run.mode === "pomodoro" ? RING_C * (1 - progress) : RING_C }} />
            </svg>
            <div className="tmr-center">
              <span className={"tmr-badge" + (run.phase === "work" ? " focus" : "") + (run.running ? " run" : "")}>
                <span className="tmr-dot" />{phaseLabel}
              </span>
              <div className="tmr-time display">{fmtClock(display)}</div>
            </div>
          </div>

          {run.mode === "pomodoro" && (
            <div className="tmr-meta mono">{run.cycle} completed · long break every {prefs.longEvery}</div>
          )}

          <div className="work-controls">
            <button className="btn btn-sm" onClick={t.reset}>Reset</button>
            <button className="btn btn-primary work-go" onClick={t.toggle}>{startLabel}</button>
            {run.mode === "pomodoro" && <button className="btn btn-sm" onClick={t.skip}>Skip</button>}
          </div>

          {showOpts && <Options t={t} />}
        </div>

        <div className="panel signature work-stats">
          <div className="label-row"><span className="section-label bare">Focus time</span></div>
          <div className="stat-strip work-statcells">
            <div className="stat-cell"><div className="v">{fmtMins(stats.todayMs)}</div><div className="k">Today</div></div>
            <div className="stat-cell"><div className="v">{fmtMins(stats.weekMs)}</div><div className="k">This week</div></div>
            <div className="stat-cell"><div className="v">{stats.streak}</div><div className="k">Day streak</div></div>
          </div>
          <LineChart dir={dir} height={150} labels={chartLabels} datasets={chartData} area />
          <div className="work-graph-cap mono">minutes focused · last 14 days</div>
        </div>
      </div>

      <div className="work-tips">
        <div className="work-tips-head">
          <span className="section-label bare">Study tips</span>
          <span className="work-tips-count mono">{tipIdx + 1} / {TIPS.length}</span>
        </div>
        <div className="work-tip" key={tipIdx}>
          <span className="work-tip-num mono">{String(tipIdx + 1).padStart(2, "0")}</span>
          <div className="work-tip-title">{TIPS[tipIdx][0]}</div>
          <p className="work-tip-body"><TipBody text={TIPS[tipIdx][1]} navigate={navigate} /></p>
        </div>
        <div className="work-tips-dots">
          {TIPS.map((_, i) => (
            <button key={i} className={"work-dot" + (i === tipIdx ? " on" : "")} onClick={() => setTipIdx(i)} aria-label={"Tip " + (i + 1)} />
          ))}
        </div>
      </div>
    </div>
  );
}
