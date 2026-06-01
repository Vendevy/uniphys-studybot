/* ACTIVE PRACTICE — Derivation Trainer + Drill (sanity / misconception),
   wired to /api/derive/* and /api/drill/*. */
import { useState, useEffect, useRef } from "react";
import { Icon, Tex, MathText, Markdown, MathField, modCombo } from "./lib.jsx";
import { deriveStart, deriveGradeStep, deriveHint, deriveFinish, drillStart, drillGrade, drillFinish } from "./api.js";

function PracticeShell({ kindLabel, title, titleLatex, progress, onClose, children }) {
  useEffect(() => {
    const h = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, []);
  return (
    <div className="practice-modal" onClick={onClose}>
      <div className="practice-content" onClick={e => e.stopPropagation()}>
        <div className="practice-head">
          <div className="ph-left">
            <span className="ph-kind">{kindLabel}</span>
            <div className="ph-title">{title} {titleLatex && <span className="ph-eq"><Tex tex={titleLatex} /></span>}</div>
          </div>
          <div className="ph-right">
            {progress && <span className="mono ph-prog">{progress}</span>}
            <button className="pdf-close" onClick={onClose}>×</button>
          </div>
        </div>
        <div className="practice-body">{children}</div>
      </div>
    </div>
  );
}

function Loading({ label, onClose }) {
  return <PracticeShell kindLabel="✦ Practice" title="Loading…" onClose={onClose}>
    <div className="mono" style={{ color: "var(--ink-3)", padding: 20 }}>{label}<span className="cursor-blink" /></div>
  </PracticeShell>;
}
function Failed({ msg, onClose }) {
  return <PracticeShell kindLabel="✦ Practice" title="Unavailable" onClose={onClose}>
    <div style={{ color: "var(--bad)", padding: 20 }}>{msg}</div>
  </PracticeShell>;
}

function DerivationTrainer({ formulaId, onClose }) {
  const [data, setData] = useState(undefined); // undefined=loading, null=fail
  const [idx, setIdx] = useState(0);
  const [done, setDone] = useState([]);          // [{expected_latex, rationale_md, exact}]
  const [input, setInput] = useState("");
  const [hintLevel, setHintLevel] = useState(0);
  const [hints, setHints] = useState([]);        // accumulated hint texts
  const [verdict, setVerdict] = useState(null);  // last grade-step result (when wrong)
  const [hintsUsed, setHintsUsed] = useState(0);
  const [correctCount, setCorrectCount] = useState(0);
  const [completion, setCompletion] = useState(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    deriveStart({ formula: formulaId }).then(r => setData(r && r.ok ? r : null)).catch(() => setData(null));
  }, [formulaId]);

  const steps = data && data.steps ? data.steps : [];
  const complete = data && idx >= steps.length;

  // finish once when complete
  useEffect(() => {
    if (data && complete && !completion) {
      deriveFinish({ item_id: data.item_id, correct: correctCount, total: steps.length, hints_used: hintsUsed })
        .then(r => setCompletion(r && r.ok ? r : {})).catch(() => setCompletion({}));
    }
  }, [complete]);

  const check = () => {
    if (!input.trim() || busy) return;
    setBusy(true);
    deriveGradeStep({ item_id: data.item_id, step_index: idx, answer: input }).then(res => {
      setBusy(false);
      if (res.correct) {
        setDone(d => [...d, { expected_latex: res.expected_latex, rationale_md: res.rationale_md, method: res.method }]);
        setCorrectCount(c => c + 1);
        setInput(""); setHintLevel(0); setHints([]); setVerdict(null); setIdx(i => i + 1);
      } else {
        setVerdict(res);
      }
    }).catch(() => setBusy(false));
  };

  const nextHint = () => {
    const lvl = Math.min(3, hintLevel + 1);
    setHintLevel(lvl); setHintsUsed(h => h + 1);
    deriveHint({ item_id: data.item_id, step_index: idx, level: lvl }).then(r => {
      if (r && r.hint) setHints(h => [...h, r.hint]);
    }).catch(() => {});
  };

  useEffect(() => {
    const h = (e) => { if (data && !complete && (e.metaKey || e.ctrlKey) && e.key === "Enter") check(); };
    window.addEventListener("keydown", h); return () => window.removeEventListener("keydown", h);
  }, [input, idx, complete, data, busy]);

  if (data === undefined) return <Loading label="Preparing derivation" onClose={onClose} />;
  if (data === null) return <Failed msg="Couldn’t load this derivation." onClose={onClose} />;

  const score = completion && completion.sm2_grade != null ? completion.sm2_grade : Math.max(2, 5 - Math.ceil(hintsUsed / 2));

  return (
    <PracticeShell kindLabel="✦ Derivation Trainer" title={data.name || "Derivation"} titleLatex={data.goal_latex}
      progress={complete ? "complete" : `step ${idx + 1} / ${steps.length}`} onClose={onClose}>
      {data.assumptions_md && idx === 0 && done.length === 0 && (
        <div className="misc-belief" style={{ marginBottom: 14 }}><div className="mb-label">Assumptions</div><div className="mb-text"><Markdown>{data.assumptions_md}</Markdown></div></div>
      )}

      {done.map((d, i) => (
        <div className="deriv-step done" key={i}>
          <span className="ds-num"><Icon name="check" size={12} /></span>
          <div className="ds-body">
            <div className="ds-instruction"><MathText>{steps[i].prompt}</MathText></div>
            {d.expected_latex && <div className="ds-answer"><Tex tex={d.expected_latex} display /></div>}
            <div className="ds-verdict ok">{d.method === "symbolic" ? "SymPy — algebraically equivalent" : "Accepted — adjudicated equivalent"}</div>
          </div>
        </div>
      ))}

      {!complete && (
        <div className="deriv-step active">
          <span className="ds-num current">{idx + 1}</span>
          <div className="ds-body">
            <div className="ds-instruction"><MathText>{steps[idx].prompt}</MathText></div>
            <MathField className="deriv-input" value={input} onChange={setInput}
              placeholder="Type the next line of working — / for fractions, ^ for powers, sqrt for roots." />
            {hints.length > 0 && (
              <div className="hint-stack">
                {hints.map((h, i) => (
                  <div className={"hint-line" + (i === 2 ? " reveal" : "")} key={i}>
                    <span className="hint-rung">{["nudge", "rationale", "reveal"][i] || "hint"}</span><MathText>{h}</MathText>
                  </div>
                ))}
              </div>
            )}
            {verdict && !verdict.correct && (
              <div className="ds-verdict" style={{ color: "var(--warn)" }}>
                {verdict.feedback || "Not quite — try again."}
                {verdict.expected_latex && <div className="ds-answer" style={{ marginTop: 6 }}><Tex tex={verdict.expected_latex} display /></div>}
              </div>
            )}
            <div className="deriv-actions">
              <button className="btn btn-primary" onClick={check} disabled={!input.trim() || busy} style={{ opacity: input.trim() && !busy ? 1 : .5 }}>
                <Icon name="check" size={14} /> Check <span className="kbd" style={{ borderColor: "var(--accent-ink)", color: "var(--accent-ink)", opacity: .8 }}>{modCombo("↵")}</span>
              </button>
              <button className="btn" onClick={nextHint} disabled={hintLevel >= 3}>
                <Icon name="spark" size={13} /> {hintLevel === 0 ? "Hint" : hintLevel < 3 ? "More" : "Revealed"}
                <span className="hint-dots">{[0, 1, 2].map(i => <span key={i} className={"hd" + (i < hintLevel ? " on" : "")} />)}</span>
              </button>
            </div>
          </div>
        </div>
      )}

      {complete && (
        <div className="practice-complete">
          <div className="pc-icon"><Icon name="check" size={26} /></div>
          <div className="pc-title display">Derivation complete</div>
          <div className="pc-stats">
            <div><span className="pc-v" style={{ color: "var(--good)" }}>{score}/5</span><span className="pc-k">SM-2 score</span></div>
            <div><span className="pc-v">{hintsUsed}</span><span className="pc-k">hints used</span></div>
            <div><span className="pc-v">{completion && completion.next_review ? String(completion.next_review).slice(0, 10) : "—"}</span><span className="pc-k">next review</span></div>
          </div>
          <p className="pc-sub">Scheduled on this formula’s own spaced-repetition track — it’ll resurface in the Review queue when due.</p>
          <button className="btn btn-primary btn-lg" onClick={onClose}>Done</button>
        </div>
      )}
    </PracticeShell>
  );
}

function Drill({ startParams, onClose }) {
  const [data, setData] = useState(undefined);
  const [answers, setAnswers] = useState({});
  const [revealed, setRevealed] = useState({});  // index -> grade result {grade, feedback, reference}
  const [finished, setFinished] = useState(null);

  useEffect(() => {
    drillStart(startParams).then(r => setData(r && r.ok ? r : null)).catch(() => setData(null));
  }, []);

  if (data === undefined) return <Loading label="Preparing drill" onClose={onClose} />;
  if (data === null) return <Failed msg="Couldn’t load this drill." onClose={onClose} />;

  const parts = data.parts || [];
  const isMisc = data.kind === "misconception";
  const allDone = parts.length > 0 && parts.every((_, i) => revealed[i]);

  const checkPart = (i) => {
    drillGrade({ item_id: data.item_id, part_index: i, answer: answers[i] || "" }).then(res => {
      setRevealed(r => ({ ...r, [i]: res }));
    }).catch(() => {});
  };
  const finish = () => {
    const grades = parts.map((_, i) => (revealed[i] && revealed[i].grade != null ? revealed[i].grade : 0));
    drillFinish({ item_id: data.item_id, grades }).then(r => setFinished(r && r.ok ? r : {})).catch(() => setFinished({}));
  };

  return (
    <PracticeShell kindLabel={isMisc ? "✺ Misconception drill" : "⚖ Sanity check"} title={data.title || (isMisc ? "Misconception" : "Sanity check")} onClose={onClose}>
      {data.intro_md && (
        isMisc
          ? <div className="misc-belief"><div className="mb-label">The plausible-but-wrong belief</div><div className="mb-text"><Markdown>{data.intro_md}</Markdown></div></div>
          : <div className="fb-summary" style={{ marginBottom: 14 }}><MathText>{data.intro_md}</MathText></div>
      )}
      {parts.map((p, i) => (
        <div className="drill-q" key={i}>
          <div className="dq-prompt"><span className="dq-n mono">{i + 1}</span><MathText>{p.prompt}</MathText></div>
          {!revealed[i] ? (<>
            <textarea className="deriv-input" value={answers[i] || ""}
              onChange={e => setAnswers(a => ({ ...a, [i]: e.target.value }))}
              placeholder="Explain your reasoning…" />
            <button className="btn btn-primary" style={{ marginTop: 10, opacity: (answers[i] || "").trim() ? 1 : .5 }}
              disabled={!(answers[i] || "").trim()} onClick={() => checkPart(i)}>
              <Icon name="check" size={14} /> Check against model answer
            </button>
          </>) : (
            <div className="model-answer">
              <div className="ma-label">✓ Reasoning logged{revealed[i].grade != null ? ` · graded ${revealed[i].grade}/5` : ""}</div>
              {revealed[i].feedback && <div className="ma-body" style={{ marginBottom: 8 }}><Markdown>{revealed[i].feedback}</Markdown></div>}
              {revealed[i].reference && <div className="ma-body"><strong>Reference: </strong><MathText>{revealed[i].reference}</MathText></div>}
            </div>
          )}
        </div>
      ))}
      {allDone && (
        <div className="drill-footer">
          <span className="mono" style={{ color: "var(--ink-3)", fontSize: 12 }}>
            {finished ? `Scheduled · next review ${finished.next_review ? String(finished.next_review).slice(0, 10) : "soon"}` : "Graded on reasoning quality"}
          </span>
          {finished ? <button className="btn btn-primary" onClick={onClose}>Done</button>
            : <button className="btn btn-primary" onClick={finish}>Finish drill</button>}
        </div>
      )}
    </PracticeShell>
  );
}

export function PracticeOverlay({ practice, onClose }) {
  if (!practice) return null;
  const { kind, ref } = practice;

  if (kind === "derive" || kind === "derivation") {
    const formulaId = typeof ref === "number" ? ref : (ref && (ref.formula_id != null ? ref.formula_id : ref.id));
    if (formulaId == null) return <Failed msg="No formula for this derivation." onClose={onClose} />;
    return <DerivationTrainer formulaId={formulaId} onClose={onClose} />;
  }
  // drills: sanity (from formula) or existing practice item (sanity/misconception)
  let params;
  if (ref && typeof ref === "object" && ref.id != null) params = { item: ref.id };
  else if (typeof ref === "number") params = { kind: "sanity_check", formula: ref };
  else return <Failed msg="No drill target." onClose={onClose} />;
  return <Drill startParams={params} onClose={onClose} />;
}
