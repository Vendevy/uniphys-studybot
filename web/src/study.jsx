/* STUDY — daily session flow wired to the real backend:
   start → poll build-status → question → submit-stream (SSE grading) → graded → next.
   Mock paper lives in studyflows.jsx (MockPaper). */
import { useState, useEffect, useRef } from "react";
import { Icon, MathText, Markdown, MathField, LineChart, useData } from "./lib.jsx";
import { studyStart, buildStatusURL, getJSON, postSSE, studySkip, studyFlag, studyComplete, studyDiscard, getModelOptions, getPapers } from "./api.js";
import { MockPaper } from "./studyflows.jsx";

const DIFFS = [{ n: 3, t: "Standard" }, { n: 4, t: "Hard" }, { n: 5, t: "Very hard" }];

function QuestionFigure({ figure, dir }) {
  if (!figure) return null;
  const svg = typeof figure === "string" ? figure : (figure.svg || figure.html);
  if (svg && typeof svg === "string") {
    return <div className="q-figure" dangerouslySetInnerHTML={{ __html: svg }} />;
  }
  return null;
}

export function Study({ dir, subjectId, onConsolidate }) {
  const [stage, setStage] = useState("start"); // start|building|question|grading|graded|mock
  const [mode, setMode] = useState("daily");
  const [count, setCount] = useState(7);
  const [diff, setDiff] = useState(5);
  const [modelIdx, setModelIdx] = useState(0);
  const [anchor, setAnchor] = useState(true);

  const [buildId, setBuildId] = useState(null);
  const [buildEvent, setBuildEvent] = useState({ done: 0, total: 0, labels: [] });
  const [sessionId, setSessionId] = useState(null);
  const [questions, setQuestions] = useState([]);
  const [pos, setPos] = useState(0);

  const [answer, setAnswer] = useState("");
  const [finalAns, setFinalAns] = useState("");
  const [seconds, setSeconds] = useState(0);
  const [streamText, setStreamText] = useState("");
  const [grade, setGrade] = useState(null);
  const [err, setErr] = useState(null);

  const { data: modelOpts } = useData(() => getModelOptions(), []);
  const providers = (modelOpts && modelOpts.ok ? modelOpts.providers : []) || [];

  // count-up timer while answering
  useEffect(() => {
    if (stage !== "question") return;
    const t = setInterval(() => setSeconds(s => s + 1), 1000);
    return () => clearInterval(t);
  }, [stage]);

  // poll build status
  useEffect(() => {
    if (stage !== "building" || !buildId) return;
    let alive = true;
    const poll = () => {
      getJSON(buildStatusURL(buildId)).then(st => {
        if (!alive) return;
        if (!st.ok) { setErr(st.error || "Build failed"); setStage("start"); return; }
        const last = st.events && st.events.length ? st.events[st.events.length - 1] : null;
        setBuildEvent({
          done: last ? last.done : 0,
          total: last ? last.total : count,
          labels: (st.events || []).map(e => e.label).filter(Boolean),
        });
        if (st.error) { setErr(st.error); setStage("start"); return; }
        if (st.done) {
          setSessionId(st.session_id);
          setQuestions(st.questions || []);
          setPos(0); setSeconds(0);
          setStage(st.questions && st.questions.length ? "question" : "start");
          if (!st.questions || !st.questions.length) setErr("No questions were generated.");
          return;
        }
        timer = setTimeout(poll, 700);
      }).catch(e => { if (alive) { setErr(String(e)); setStage("start"); } });
    };
    let timer = setTimeout(poll, 500);
    return () => { alive = false; clearTimeout(timer); };
  }, [stage, buildId]);

  const q = questions[pos];

  const startDaily = () => {
    setErr(null);
    const prov = providers[modelIdx];
    studyStart({
      subject_id: subjectId, n_new: count, difficulty: diff,
      use_past_paper_style: anchor,
      provider: prov ? prov.id : undefined, model: prov ? prov.model : undefined,
    }).then(r => {
      if (r.ok) { setBuildId(r.build_id); setBuildEvent({ done: 0, total: count, labels: [] }); setStage("building"); }
      else setErr(r.error || "Could not start session");
    }).catch(e => setErr(String(e)));
  };

  const submit = () => {
    if (!answer.trim() || !q) return;
    setStage("grading"); setStreamText(""); setGrade(null);
    postSSE("/api/study/submit-stream", {
      session_id: sessionId, position: q.position, answer,
      final_answer: finalAns || null, time_spent_seconds: seconds,
    }, (ev) => {
      if (ev.type === "delta") setStreamText(t => t + ev.text);
      else if (ev.type === "final") { setGrade(ev); setStage("graded"); }
      else if (ev.type === "error") { setErr(ev.message || "Grading failed"); setStage("question"); }
    }).catch(e => { setErr(String(e)); setStage("question"); });
  };

  // ctrl+enter submit
  useEffect(() => {
    const h = (e) => { if (stage === "question" && (e.metaKey || e.ctrlKey) && e.key === "Enter") submit(); };
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  }, [stage, answer, finalAns, seconds, q]);

  const nextQuestion = () => {
    setAnswer(""); setFinalAns(""); setGrade(null); setStreamText(""); setSeconds(0);
    if (pos + 1 >= questions.length) { studyComplete(sessionId).catch(() => {}); setStage("start"); setMode("daily"); }
    else { setPos(p => p + 1); setStage("question"); }
  };
  const endSession = () => { if (sessionId) studyDiscard({ session_id: sessionId }).catch(() => {}); setStage("start"); setAnswer(""); setGrade(null); setStreamText(""); };
  const skip = () => { if (q) studySkip({ session_id: sessionId, position: q.position }).catch(() => {}); nextQuestion(); };
  const flag = () => { if (q) studyFlag({ question_id: q.question_id }).catch(() => {}); };

  const fmt = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

  /* ---------- START ---------- */
  if (stage === "start") return (
    <div className="page page-enter"><div className="study-wrap study-start">
      <div>
        <p className="section-label" style={{ marginBottom: 14 }}>New session</p>
        {err && <div className="panel" style={{ padding: 14, marginBottom: 14, color: "var(--bad)" }}>{err}</div>}
        <div className="start-modes">
          <div className={"mode-card" + (mode === "daily" ? " sel" : "")} onClick={() => setMode("daily")}>
            <div className="mc-top"><h3 className="display">Daily session</h3><Icon name="spark" size={18} style={{ color: mode === "daily" ? "var(--accent)" : "var(--ink-3)" }} /></div>
            <p>{count} freshly generated questions on your weakest topics, graded with feedback and SM-2 scheduling.</p>
          </div>
          <div className={"mode-card" + (mode === "mock" ? " sel" : "")} onClick={() => setMode("mock")}>
            <div className="mc-top"><h3 className="display">Mock paper</h3><Icon name="book" size={18} style={{ color: mode === "mock" ? "var(--accent)" : "var(--ink-3)" }} /></div>
            <p>Sit a full past paper end-to-end with a count-up timer. No mid-session feedback — batch graded at the end.</p>
          </div>
        </div>
      </div>

      <div className="panel signature" style={{ display: "grid", gap: 22 }}>
        {mode === "mock" && <MockSummary subjectId={subjectId} />}
        {mode === "daily" && (<>
          <div className="control-row" style={{ justifyContent: "space-between" }}>
            <div className="field">
              <span className="field-label">Questions</span>
              <div className="stepper">
                <button onClick={() => setCount(c => Math.max(1, c - 1))}>−</button>
                <span className="val tnum">{count}</span>
                <button onClick={() => setCount(c => Math.min(15, c + 1))}>+</button>
              </div>
            </div>
            <div className="field" style={{ flex: 1 }}>
              <span className="field-label">Difficulty</span>
              <div className="seg">
                {DIFFS.map(d => <button key={d.n} className={diff === d.n ? "on" : ""} onClick={() => setDiff(d.n)}>{d.n} · {d.t}</button>)}
              </div>
            </div>
          </div>
          <div className="control-row" style={{ justifyContent: "space-between" }}>
            <div className="field" style={{ flex: 1 }}>
              <span className="field-label">Model</span>
              <select className="set-select" value={modelIdx} onChange={e => setModelIdx(+e.target.value)}>
                {providers.map((p, i) => <option key={i} value={i}>{p.label}</option>)}
              </select>
            </div>
            <div className="field">
              <span className="field-label">Past-paper style anchor</span>
              <button className="seg" onClick={() => setAnchor(a => !a)} style={{ cursor: "pointer" }}>
                <span className={anchor ? "on" : ""} style={{ padding: "9px 14px", fontSize: 12.5, fontFamily: "var(--font-ui)" }}>{anchor ? "On" : "Off"}</span>
              </button>
            </div>
          </div>
        </>)}
        <div style={{ display: "flex", alignItems: "center", gap: 12, marginTop: 4 }}>
          {mode === "daily"
            ? <button className="btn btn-primary btn-lg" onClick={startDaily}><Icon name="arrow" size={16} /> Build session</button>
            : <button className="btn btn-primary btn-lg" onClick={() => setStage("mock")}><Icon name="arrow" size={16} /> Start paper</button>}
          <span className="mono" style={{ fontSize: 11.5, color: "var(--ink-3)" }}>
            {mode === "daily" ? `${count} generated on weakest topics` : "Full past paper · count-up timer"}
          </span>
        </div>
      </div>
    </div></div>
  );

  /* ---------- MOCK ---------- */
  if (stage === "mock") return <MockPaper dir={dir} subjectId={subjectId} onClose={() => setStage("start")} onConsolidate={onConsolidate} />;

  /* ---------- BUILDING ---------- */
  if (stage === "building") {
    const done = buildEvent.done, total = buildEvent.total || count;
    return (
      <div className="page page-enter"><div className="study-wrap" style={{ paddingTop: 60, textAlign: "center" }}>
        <div className="big-number accent-glow" style={{ fontSize: 40, color: "var(--accent)" }}>{done}/{total}</div>
        <p className="mono" style={{ color: "var(--ink-3)", margin: "14px 0 26px", fontSize: 13 }}>
          Generating on your weakest topics{done < total ? "…" : " — validating…"}
        </p>
        <div className="build-dots" style={{ justifyContent: "center" }}>
          {Array.from({ length: total }).map((_, i) => (
            <span key={i} className={"build-dot" + (i < done ? " done" : i === done ? " active" : "")} />
          ))}
        </div>
        <div style={{ maxWidth: 440, margin: "30px auto 0", textAlign: "left" }}>
          {buildEvent.labels.map((t, i) => (
            <div key={i} className="mono" style={{ fontSize: 12, color: "var(--ink-2)", padding: "5px 0", display: "flex", gap: 10 }}>
              <span style={{ color: "var(--good)" }}><Icon name="check" size={13} /></span> {t}
            </div>
          ))}
        </div>
      </div></div>
    );
  }

  /* ---------- QUESTION ---------- */
  if (stage === "question" && q) return (
    <div className="page page-enter"><div className="study-wrap">
      <div className="q-head">
        <span className="q-progress mono">Question {pos + 1} / {questions.length}</span>
        <span className="q-marks-pill">{q.marks} marks</span>
        {q.kind === "recall" ? <span className="badge mode-conc">recall</span> : <span className="badge mode-conc">L{diff}</span>}
        <span className="q-timer"><Icon name="timer" size={14} />{fmt(seconds)}</span>
      </div>
      <div className="panel signature q-card">
        {q.qnum && <div className="q-topic">{q.paper_label} {q.qnum}</div>}
        <div className="q-part"><span className="pt"><MathText>{q.text}</MathText></span></div>
        <QuestionFigure figure={q.figure} dir={dir} />
      </div>

      <div className="answer-area">
        <MathField value={answer} onChange={setAnswer}
          placeholder="Type your working here. LaTeX in $…$ renders live. Show every step — partial credit is awarded per marking point." />
        <div className="final-answer">
          <label>Final answer (SymPy check)</label>
          <input value={finalAns} onChange={e => setFinalAns(e.target.value)} placeholder="e.g.  sqrt(w0^2 - 2*beta^2)" />
        </div>
        <div className="answer-actions">
          <button className="btn btn-primary" onClick={submit} disabled={!answer.trim()} style={{ opacity: answer.trim() ? 1 : .5 }}>
            <Icon name="check" size={15} /> Submit <span className="kbd" style={{ borderColor: "var(--accent-ink)", color: "var(--accent-ink)", opacity: .8 }}>⌘↵</span>
          </button>
          <button className="btn" onClick={skip}><Icon name="skip" size={14} /> Skip</button>
          <button className="btn btn-ghost" onClick={flag}><Icon name="flag" size={14} /> Flag</button>
        </div>
      </div>
    </div></div>
  );

  /* ---------- GRADING / GRADED ---------- */
  const total = grade ? grade.total_marks : (q ? q.marks : 1);
  const marks = grade ? grade.marks_awarded : 0;
  const ratio = total ? marks / total : 0;
  const ratioColor = ratio >= 0.8 ? "var(--good)" : ratio >= 0.5 ? "var(--warn)" : "var(--bad)";
  const SM2 = { 5: "Perfect", 4: "Easy", 3: "Correct", 2: "Hard", 1: "Forgot", 0: "Blackout" };
  return (
    <div className="page page-enter"><div className="study-wrap">
      <div className="grade-head">
        {grade
          ? <span className="grade-score" style={{ color: ratioColor }}>{marks}<span style={{ color: "var(--ink-3)", fontWeight: 400 }}>/{total}</span></span>
          : <span className="grade-score" style={{ color: "var(--ink-3)" }}>·<span style={{ fontSize: 14 }}> grading</span></span>}
        <div className="grade-meta">
          {grade && (
            <div style={{ display: "flex", gap: 10, alignItems: "center", marginBottom: 8, flexWrap: "wrap" }}>
              <span className="sm2-chip" style={{ color: ratioColor, borderColor: "color-mix(in srgb," + ratioColor + " 40%, transparent)" }}>SM-2 grade {grade.sm2_grade} · {SM2[grade.sm2_grade] || ""}</span>
              {(grade.error_tags || []).map((t, i) => <span className="tag" key={i} style={{ color: "var(--warn)" }}>{t}</span>)}
            </div>
          )}
          <div className="bar"><div className="bar-fill" style={{ width: (ratio * 100) + "%", background: ratioColor }} /></div>
        </div>
        {stage === "grading" && <span className="mono" style={{ fontSize: 12, color: "var(--ink-3)" }}>grading…<span className="cursor-blink" /></span>}
      </div>

      <div className="fb-summary" style={{ marginTop: 6 }}>
        {grade ? <Markdown>{grade.feedback || streamText}</Markdown> : <><MathText>{streamText}</MathText><span className="cursor-blink" /></>}
      </div>

      {stage === "graded" && (
        <div style={{ display: "flex", gap: 10, marginTop: 22, flexWrap: "wrap" }}>
          <button className="btn btn-primary btn-lg" onClick={nextQuestion}><Icon name="arrow" size={16} /> {pos + 1 >= questions.length ? "Finish session" : "Next question"}</button>
          <button className="btn btn-lg" onClick={() => onConsolidate && onConsolidate([{ session_id: sessionId, position: q.position, topic: q.paper_label || "Generated question", marks: `${marks}/${total}`, question: q.text, markscheme: q.markscheme, feedback: grade ? grade.feedback : "" }])}>
            <Icon name="book" size={15} /> Review &amp; consolidate
          </button>
          <button className="btn btn-lg btn-ghost" onClick={endSession}>End session</button>
        </div>
      )}
    </div></div>
  );
}

function MockSummary({ subjectId }) {
  const { data } = useData(() => getPapers(subjectId), [subjectId]);
  const papers = (data && data.ok ? data.papers : data) || [];
  if (!papers || papers.length === 0) {
    return <div className="mock-summary"><div><div className="ms-title display">No past papers</div><div className="ms-meta mono">Upload past-paper PDFs in Learn to enable mock papers.</div></div><span className="badge mode-conc">MOCK</span></div>;
  }
  return <div className="mock-summary"><div><div className="ms-title display">{papers.length} paper{papers.length === 1 ? "" : "s"} available</div><div className="ms-meta mono">Sticky count-up timer · no mid-session feedback · batch graded</div></div><span className="badge mode-conc">MOCK</span></div>;
}
