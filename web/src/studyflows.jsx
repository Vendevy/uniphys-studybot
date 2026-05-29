/* MockPaper + Consolidate — the study-flow overlays/screens. */
import { useState, useEffect, useRef } from "react";
import { Icon, MathText, Markdown } from "./lib.jsx";
import { getPapers, mockStart, mockSubmit, studyConsolidate } from "./api.js";

/* ---------- Mock paper (sit full paper, batch-graded) ---------- */
export function MockPaper({ dir, subjectId, onClose, onConsolidate }) {
  const [stage, setStage] = useState("loading"); // loading|empty|sitting|submitting|results
  const [papers, setPapers] = useState([]);
  const [session, setSession] = useState(null); // {session_id, questions, paper_label, total_marks}
  const [pos, setPos] = useState(0);
  const [answers, setAnswers] = useState({});
  const [seconds, setSeconds] = useState(0);
  const [results, setResults] = useState(null);
  const [err, setErr] = useState(null);

  useEffect(() => {
    getPapers(subjectId).then(r => {
      const list = (r && r.ok ? r.papers : r) || [];
      setPapers(list);
      setStage(list.length ? "pick" : "empty");
    }).catch(e => { setErr(String(e)); setStage("empty"); });
  }, [subjectId]);

  useEffect(() => {
    if (stage !== "sitting") return;
    const t = setInterval(() => setSeconds(s => s + 1), 1000);
    return () => clearInterval(t);
  }, [stage]);

  const begin = (paperId) => {
    setErr(null);
    mockStart({ subject_id: subjectId, paper_id: paperId }).then(r => {
      if (r.ok) { setSession(r); setPos(0); setSeconds(0); setStage("sitting"); }
      else setErr(r.error || "Could not start paper");
    }).catch(e => setErr(String(e)));
  };

  const finish = () => {
    setStage("submitting");
    const attempts = (session.questions || []).map(q => ({ position: q.position, answer: answers[q.position] || "" }));
    mockSubmit({ session_id: session.session_id, attempts }).then(r => {
      if (r.ok) { setResults(r); setStage("results"); } else { setErr(r.error || "Submit failed"); setStage("sitting"); }
    }).catch(e => { setErr(String(e)); setStage("sitting"); });
  };

  const fmt = (s) => `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;

  if (stage === "loading") return <div className="page page-enter"><div className="study-wrap"><div className="panel" style={{ padding: 24 }}>Loading papers…</div></div></div>;

  if (stage === "empty") return (
    <div className="page page-enter"><div className="study-wrap">
      <div className="panel signature" style={{ padding: 30, textAlign: "center" }}>
        <Icon name="book" size={30} style={{ color: "var(--ink-4)" }} />
        <p style={{ color: "var(--ink-2)", margin: "14px 0", maxWidth: 360, marginInline: "auto" }}>No past papers are uploaded for this subject. Add past-paper PDFs from the Learn screen to sit a mock.</p>
        <button className="btn" onClick={onClose}>Back</button>
      </div>
    </div></div>
  );

  if (stage === "pick") return (
    <div className="page page-enter"><div className="study-wrap">
      <p className="section-label" style={{ marginBottom: 14 }}>Choose a paper</p>
      {err && <div className="panel" style={{ padding: 14, marginBottom: 14, color: "var(--bad)" }}>{err}</div>}
      <div className="queue-card">
        {papers.map((p, i) => (
          <div className="pq-item clickable" key={i} onClick={() => begin(p.id)}>
            <div className="pq-info"><div className="pq-title">{p.label || p.filename || ("Paper " + p.id)}</div></div>
            <Icon name="arrow" size={14} style={{ color: "var(--ink-3)" }} />
          </div>
        ))}
      </div>
      <button className="btn btn-ghost" style={{ marginTop: 14 }} onClick={onClose}>Cancel</button>
    </div></div>
  );

  if (stage === "results" && results) {
    const ratio = results.total_possible ? results.total_awarded / results.total_possible : 0;
    const col = ratio >= 0.8 ? "var(--good)" : ratio >= 0.5 ? "var(--warn)" : "var(--bad)";
    return (
      <div className="page page-enter"><div className="study-wrap" style={{ textAlign: "center", paddingTop: 30 }}>
        <p className="section-label">Paper submitted</p>
        <div className="grade-score" style={{ color: col, fontSize: 44 }}>{results.total_awarded}<span style={{ color: "var(--ink-3)", fontWeight: 400 }}>/{results.total_possible}</span></div>
        <p className="mono" style={{ color: "var(--ink-3)", marginTop: 8 }}>{results.graded_count} questions graded</p>
        <div style={{ display: "flex", gap: 10, justifyContent: "center", marginTop: 24 }}>
          <button className="btn btn-primary" onClick={onClose}>Done</button>
        </div>
      </div></div>
    );
  }

  // sitting / submitting
  const q = session.questions[pos];
  return (
    <div className="page page-enter"><div className="study-wrap">
      <div className="q-head">
        <span className="q-progress mono">{session.paper_label} · {pos + 1} / {session.questions.length}</span>
        <span className="q-marks-pill">{q.marks} marks</span>
        <span className="q-timer"><Icon name="timer" size={14} />{fmt(seconds)}</span>
      </div>
      <div className="pip-strip" style={{ display: "flex", gap: 4, marginBottom: 14, flexWrap: "wrap" }}>
        {session.questions.map((qq, i) => (
          <span key={i} onClick={() => setPos(i)} title={"Q" + (i + 1)}
            style={{ width: 18, height: 6, borderRadius: 3, cursor: "pointer", background: i === pos ? "var(--accent)" : (answers[qq.position] || "").trim() ? "var(--good)" : "var(--bg2)" }} />
        ))}
      </div>
      <div className="panel signature q-card">
        {q.qnum && <div className="q-topic">{session.paper_label} {q.qnum}</div>}
        <div className="q-part"><span className="pt"><MathText>{q.text}</MathText></span></div>
      </div>
      <div className="answer-area">
        <textarea className="answer-box" value={answers[q.position] || ""} onChange={e => setAnswers(a => ({ ...a, [q.position]: e.target.value }))}
          placeholder="Your working. No feedback until you finish the paper." />
        {err && <div style={{ color: "var(--bad)", fontSize: 13, marginTop: 8 }}>{err}</div>}
        <div className="answer-actions">
          {pos + 1 < session.questions.length
            ? <button className="btn btn-primary" onClick={() => setPos(p => p + 1)}><Icon name="arrow" size={15} /> Submit &amp; next</button>
            : <button className="btn btn-primary" onClick={finish} disabled={stage === "submitting"}><Icon name="check" size={15} /> {stage === "submitting" ? "Grading…" : "Finish & submit paper"}</button>}
          {pos > 0 && <button className="btn" onClick={() => setPos(p => p - 1)}>Back</button>}
          <button className="btn btn-ghost" onClick={onClose}>Exit</button>
        </div>
      </div>
    </div></div>
  );
}

/* ---------- Review & Consolidate (walk each question, write a note) ---------- */
export function Consolidate({ items, onClose }) {
  const [idx, setIdx] = useState(0);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  if (!items || !items.length) return null;
  const it = items[idx];
  const last = idx >= items.length - 1;

  const advance = () => {
    setSaving(true);
    const go = () => {
      setSaving(false);
      if (last) onClose();
      else { setIdx(i => i + 1); setNote(""); }
    };
    if (it.session_id != null && it.position != null && note.trim()) {
      studyConsolidate({ session_id: it.session_id, position: it.position, note }).then(go).catch(go);
    } else go();
  };

  return (
    <div className="practice-modal" onClick={onClose}>
      <div className="practice-content" onClick={e => e.stopPropagation()}>
        <div className="practice-head">
          <div className="ph-left">
            <span className="ph-kind">✎ Review &amp; consolidate</span>
            <div className="ph-title">{it.topic || "Question"} {it.marks && <span className="mono" style={{ color: "var(--ink-3)", fontSize: 13 }}>· {it.marks}</span>}</div>
          </div>
          <div className="ph-right">
            <span className="mono ph-prog">{idx + 1} / {items.length}</span>
            <button className="pdf-close" onClick={onClose}>×</button>
          </div>
        </div>
        <div className="practice-body">
          {it.question && (<>
            <div className="dsec-label">Question</div>
            <div className="fb-summary" style={{ marginBottom: 14 }}><MathText>{it.question}</MathText></div>
          </>)}
          {(it.markscheme || it.feedback) && (<>
            <div className="dsec-label">{it.markscheme ? "Mark scheme" : "Feedback"}</div>
            <div className="fb-summary" style={{ marginBottom: 14 }}><Markdown>{it.markscheme || it.feedback}</Markdown></div>
          </>)}
          <div className="dsec-label">Your consolidation note <span style={{ color: "var(--bad)" }}>*</span></div>
          <textarea className="deriv-input" value={note} onChange={e => setNote(e.target.value)}
            placeholder="What did you get wrong, and what will you remember next time? LaTeX in $…$ allowed." />
          <div className="deriv-actions" style={{ marginTop: 12 }}>
            <button className="btn btn-primary" onClick={advance} disabled={!note.trim() || saving} style={{ opacity: note.trim() && !saving ? 1 : .5 }}>
              <Icon name="check" size={14} /> {saving ? "Saving…" : last ? "File note & finish" : "File note & next"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
