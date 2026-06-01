/* IMPORT — add your own questions without spending API tokens.
   Flow: copy the prompt → run it in your own ChatGPT/Claude with your question(s)
   → paste the JSON it returns here → optionally attach diagram images → save.
   Imported questions live in the SQLite `questions` table (source='imported') and
   are answer-checked offline with SymPy (zero tokens). */
import { useState, useEffect, useMemo } from "react";
import { Icon, MathText, Markdown, QuestionFigure, MathField } from "./lib.jsx";
import { importQuestions, getImportedQuestions, uploadQuestionImage, deleteQuestion, checkAnswer } from "./api.js";

// The prompt the user pastes into their own ChatGPT/Claude session. It pins the
// output to the same JSON shape the backend importer + KaTeX renderer expect.
const PROMPT = `You are a physics question formatter. I will paste one or more physics questions (from a textbook or the web). Convert them to JSON for a study app that renders math with KaTeX.

Output ONLY a valid JSON array — no prose, no markdown code fences. Each element has these fields:
- "text": the full question. Put ALL mathematics in LaTeX delimited by $...$ (inline) or $$...$$ (display), using standard KaTeX commands (\\frac, \\sqrt, \\vec, \\times, \\cdot, ^, _) with SINGLE backslashes. Keep multi-part questions whole, preserving the (a)/(b)/(c) structure.
- "marks": integer. Use the stated marks; if absent, estimate from the question.
- "markscheme": concise but complete marking points (M1/A1/B1 style), with math in $...$.
- "answer_expr": the final answer as a single plain-ASCII expression suitable for SymPy when there is a closed-form answer (use sqrt(), pi, *, ** or ^, omit units) — otherwise null.
- "topic": a short topic name (e.g. "Projectile motion") — or null.
- "difficulty": "easy", "standard", or "hard" — or null.
- "has_diagram": true ONLY if the question needs a figure to be answerable; otherwise false. Do not invent figures.
- "diagram_caption": a short description of the figure when has_diagram is true — otherwise null.

Do not solve beyond the markscheme and do not add commentary.

Questions:
`;

function resultBadge(result) {
  switch (result) {
    case "correct": return { color: "var(--good)", icon: "check", label: "Correct — matches the stored answer." };
    case "incorrect": return { color: "var(--bad)", icon: "flag", label: "Not equivalent to the stored answer — check your working." };
    case "no_answer": return { color: "var(--ink-3)", icon: "book", label: "No final answer was stored — self-mark with the markscheme." };
    case "error": return { color: "var(--bad)", icon: "flag", label: "Couldn't run the check." };
    default: return { color: "var(--warn)", icon: "spark", label: "Couldn't auto-check this form — compare with the markscheme." };
  }
}

// A focused, zero-token answer view: render the question, take a final answer,
// check it offline with SymPy, and reveal the imported markscheme on demand.
function PracticePanel({ q, onClose }) {
  const [work, setWork] = useState("");
  const [finalAns, setFinalAns] = useState("");
  const [checking, setChecking] = useState(false);
  const [result, setResult] = useState(null);
  const [revealed, setRevealed] = useState(false);

  const check = () => {
    setChecking(true); setResult(null);
    checkAnswer(q.id, finalAns)
      .then(r => setResult(r && r.ok ? r.result : "error"))
      .catch(() => setResult("error"))
      .finally(() => setChecking(false));
  };

  const badge = result ? resultBadge(result) : null;
  return (
    <div className="page page-enter"><div className="study-wrap">
      <div className="q-head">
        <button className="btn btn-ghost btn-sm" onClick={onClose}><Icon name="arrow" size={14} style={{ transform: "rotate(180deg)" }} /> Back to import</button>
        <span className="q-marks-pill">{q.marks} marks</span>
        {q.topic && <span className="badge mode-conc">{q.topic}</span>}
        <span className="badge mode-conc">imported</span>
      </div>
      <div className="panel signature q-card">
        <div className="q-part"><span className="pt"><MathText>{q.text}</MathText></span></div>
        <QuestionFigure figure={q.figure} />
      </div>

      <div className="answer-area">
        <MathField value={work} onChange={setWork} placeholder="Optional scratch working — type math directly (/ for fractions, ^ for powers, sqrt for roots)." />
        <div className="final-answer">
          <label>Final answer (offline SymPy check · no tokens)</label>
          <input value={finalAns} onChange={e => setFinalAns(e.target.value)} placeholder="e.g.  sqrt(2*g*h)" />
        </div>
        <div className="answer-actions">
          <button className="btn btn-primary" onClick={check} disabled={checking || !finalAns.trim()} style={{ opacity: finalAns.trim() ? 1 : .5 }}>
            <Icon name="check" size={15} /> {checking ? "Checking…" : "Check answer"}
          </button>
          <button className="btn" onClick={() => setRevealed(r => !r)}><Icon name="book" size={14} /> {revealed ? "Hide" : "Reveal"} markscheme</button>
        </div>
        {badge && (
          <div className="panel" style={{ padding: "12px 16px", marginTop: 14, color: badge.color, display: "flex", alignItems: "center", gap: 9 }}>
            <Icon name={badge.icon} size={16} /> <span>{badge.label}</span>
          </div>
        )}
        {revealed && (
          <div className="fb-summary" style={{ marginTop: 14 }}>
            {q.markscheme ? <Markdown>{q.markscheme}</Markdown> : <span className="mono" style={{ color: "var(--ink-3)" }}>No markscheme was provided for this question.</span>}
          </div>
        )}
      </div>
    </div></div>
  );
}

export function ImportQuestions({ subjectId }) {
  const [copied, setCopied] = useState(false);
  const [raw, setRaw] = useState("");
  const [parsed, setParsed] = useState(null);
  const [parseError, setParseError] = useState("");
  const [images, setImages] = useState({});        // index -> File
  const [imageUrls, setImageUrls] = useState({});  // index -> object URL (preview)
  const [dragIdx, setDragIdx] = useState(-1);
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState("");
  const [bank, setBank] = useState([]);
  const [bankLoading, setBankLoading] = useState(false);
  const [practicing, setPracticing] = useState(null);
  const [filter, setFilter] = useState("");
  const [collapsed, setCollapsed] = useState(() => new Set());

  const loadBank = () => {
    if (!subjectId) return;
    setBankLoading(true);
    getImportedQuestions(subjectId)
      .then(r => setBank(r && r.ok ? (r.questions || []) : []))
      .catch(() => setBank([]))
      .finally(() => setBankLoading(false));
  };
  useEffect(() => { loadBank(); }, [subjectId]); // eslint-disable-line

  const copyPrompt = () => {
    const done = () => { setCopied(true); setTimeout(() => setCopied(false), 1800); };
    if (navigator.clipboard && navigator.clipboard.writeText) navigator.clipboard.writeText(PROMPT).then(done).catch(done);
    else done();
  };

  const doParse = () => {
    setParseError(""); setSaveMsg("");
    const txt = raw.trim();
    if (!txt) { setParseError("Paste the JSON the AI returned first."); return; }
    let data;
    try { data = JSON.parse(txt); }
    catch {
      // ChatGPT often wraps the JSON in a ```json … ``` fence — salvage it.
      const m = txt.match(/```(?:json)?\s*([\s\S]*?)```/i);
      if (m) { try { data = JSON.parse(m[1].trim()); } catch { /* fall through */ } }
    }
    if (data === undefined) { setParsed(null); setParseError("That doesn't look like valid JSON. Paste exactly what the AI returned (it should start with [ )."); return; }
    const items = Array.isArray(data) ? data : (data && typeof data === "object" ? [data] : null);
    if (!items) { setParsed(null); setParseError("Expected a JSON array of question objects."); return; }
    const clean = items.filter(it => it && typeof it === "object" && String(it.text || "").trim()).map(it => ({
      text: String(it.text).trim(),
      marks: Number.isFinite(+it.marks) ? Math.max(0, Math.round(+it.marks)) : 0,
      markscheme: it.markscheme ? String(it.markscheme) : "",
      answer_expr: it.answer_expr ? String(it.answer_expr).trim() : "",
      topic: it.topic ? String(it.topic).trim() : "",
      difficulty: it.difficulty ? String(it.difficulty).trim() : "",
      has_diagram: !!it.has_diagram,
      diagram_caption: it.diagram_caption ? String(it.diagram_caption).trim() : "",
    }));
    if (!clean.length) { setParsed(null); setParseError("No questions found — each one needs a \"text\" field."); return; }
    Object.values(imageUrls).forEach(u => { try { URL.revokeObjectURL(u); } catch { /* noop */ } });
    setImages({}); setImageUrls({});
    setParsed(clean);
  };

  const attachImage = (i, file) => {
    if (!file || !/^image\//.test(file.type || "")) return;
    setImages(m => ({ ...m, [i]: file }));
    setImageUrls(m => {
      if (m[i]) { try { URL.revokeObjectURL(m[i]); } catch { /* noop */ } }
      return { ...m, [i]: URL.createObjectURL(file) };
    });
  };
  const removeImage = (i) => {
    setImageUrls(m => { if (m[i]) { try { URL.revokeObjectURL(m[i]); } catch { /* noop */ } } const n = { ...m }; delete n[i]; return n; });
    setImages(m => { const n = { ...m }; delete n[i]; return n; });
  };

  const save = async () => {
    if (!parsed || !parsed.length) return;
    setSaving(true); setSaveMsg("");
    try {
      const res = await importQuestions({ subject_id: subjectId, questions: parsed });
      if (!res || !res.ok) { setSaveMsg((res && res.error) || "Save failed."); setSaving(false); return; }
      const ids = res.ids || [];   // 1:1 with `parsed` (every parsed item has text)
      let imgFails = 0;
      for (let i = 0; i < ids.length; i++) {
        if (images[i]) { try { await uploadQuestionImage(ids[i], images[i]); } catch { imgFails++; } }
      }
      Object.values(imageUrls).forEach(u => { try { URL.revokeObjectURL(u); } catch { /* noop */ } });
      setRaw(""); setParsed(null); setImages({}); setImageUrls({});
      setSaveMsg(`Saved ${ids.length} question${ids.length === 1 ? "" : "s"}.` + (imgFails ? ` (${imgFails} image${imgFails === 1 ? "" : "s"} failed to upload)` : ""));
      loadBank();
    } catch (e) { setSaveMsg(String((e && e.message) || e)); }
    setSaving(false);
  };

  const remove = (id) => { deleteQuestion(id).then(() => setBank(b => b.filter(q => q.id !== id))).catch(() => {}); };

  // A one-line, KaTeX-friendly preview: display math ($$…$$) collapsed to inline
  // ($…$) and newlines flattened, so each row clamps cleanly to a single line.
  const snippet = (t) => (t || "").replace(/\$\$/g, "$").replace(/\s*\n\s*/g, " ");
  const filtering = filter.trim().length > 0;
  // Bucket questions by topic (the imported `topic`), "Other" last. A search
  // matches question text or topic and (while active) forces every group open.
  const groups = useMemo(() => {
    const needle = filter.trim().toLowerCase();
    const map = new Map();
    for (const item of bank) {
      if (needle && !((item.text || "").toLowerCase().includes(needle) || (item.topic || "").toLowerCase().includes(needle))) continue;
      const key = (item.topic && item.topic.trim()) ? item.topic.trim() : "Other";
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(item);
    }
    return [...map.entries()].sort((a, b) => a[0] === "Other" ? 1 : b[0] === "Other" ? -1 : a[0].localeCompare(b[0]));
  }, [bank, filter]);
  const allCollapsed = groups.length > 0 && groups.every(([k]) => collapsed.has(k));
  const toggleGroup = (t) => setCollapsed(s => { const n = new Set(s); n.has(t) ? n.delete(t) : n.add(t); return n; });
  const toggleAll = () => setCollapsed(allCollapsed ? new Set() : new Set(groups.map(([k]) => k)));

  if (practicing) return <PracticePanel q={practicing} onClose={() => setPracticing(null)} />;

  return (
    <div className="page page-enter">
      <div className="import-wrap">
        <p className="section-label">Import your own questions</p>
        <p className="import-intro">
          Add questions from a textbook or the web without spending API tokens. Copy the prompt, run it in your own
          ChatGPT/Claude with your question(s), then paste the JSON it returns. Answers are checked offline with SymPy.
        </p>

        {/* STEP 1 — copy the prompt */}
        <div className="panel signature import-step">
          <div className="import-step-head"><span className="import-step-num">1</span> Copy the prompt</div>
          <pre className="import-prompt mono">{PROMPT}</pre>
          <div className="import-step-foot">
            <button className="btn btn-primary" onClick={copyPrompt}><Icon name={copied ? "check" : "spark"} size={15} /> {copied ? "Copied!" : "Copy prompt"}</button>
            <span className="import-hint mono">Paste this + your question into ChatGPT or Claude, then copy the JSON it replies with.</span>
          </div>
        </div>

        {/* STEP 2 — paste the result */}
        <div className="panel signature import-step">
          <div className="import-step-head"><span className="import-step-num">2</span> Paste the result</div>
          <textarea className="import-textarea mono" value={raw} onChange={e => setRaw(e.target.value)}
            placeholder={'Paste the JSON array here, e.g.  [{"text": "...", "marks": 3, "answer_expr": "sqrt(2*g*h)"}]'} />
          <div className="import-step-foot">
            <button className="btn btn-primary" onClick={doParse}><Icon name="arrow" size={15} /> Parse &amp; preview</button>
            {parseError && <span style={{ color: "var(--bad)", fontSize: 13 }}>{parseError}</span>}
          </div>
        </div>

        {/* STEP 3 — preview, attach diagrams, save */}
        {parsed && parsed.length > 0 && (
          <div className="panel signature import-step">
            <div className="import-step-head"><span className="import-step-num">3</span> Preview &amp; attach diagrams · {parsed.length} question{parsed.length === 1 ? "" : "s"}</div>
            <div className="import-preview-list">
              {parsed.map((it, i) => (
                <div className="import-preview" key={i}>
                  <div className="ip-top">
                    <span className="q-marks-pill">{it.marks} marks</span>
                    {it.topic && <span className="badge mode-conc">{it.topic}</span>}
                    {it.difficulty && <span className="badge mode-conc">{it.difficulty}</span>}
                    {it.answer_expr && <span className="ip-flag mono"><Icon name="check" size={11} /> auto-check</span>}
                  </div>
                  <div className="q-part"><span className="pt"><MathText>{it.text}</MathText></span></div>
                  {imageUrls[i] && <div className="q-figure"><img className="q-figure-img" src={imageUrls[i]} alt="diagram preview" /></div>}
                  <div className={"import-drop" + (dragIdx === i ? " over" : "") + (it.has_diagram && !images[i] ? " needed" : "")}
                    onClick={() => { const el = document.getElementById("imgfile-" + i); if (el) el.click(); }}
                    onDragOver={e => { e.preventDefault(); setDragIdx(i); }}
                    onDragLeave={() => setDragIdx(-1)}
                    onDrop={e => { e.preventDefault(); setDragIdx(-1); attachImage(i, e.dataTransfer.files && e.dataTransfer.files[0]); }}>
                    <Icon name="book" size={15} style={{ color: "var(--ink-3)" }} />
                    <span>{images[i] ? images[i].name : (it.has_diagram ? (it.diagram_caption ? `Needs a diagram — ${it.diagram_caption}` : "This question needs a diagram — attach it") : "Attach a diagram (optional)")}</span>
                    <input id={"imgfile-" + i} type="file" accept="image/*" style={{ display: "none" }} onChange={e => attachImage(i, e.target.files && e.target.files[0])} />
                  </div>
                  {images[i] && <button className="mini-btn" onClick={() => removeImage(i)}>Remove image</button>}
                </div>
              ))}
            </div>
            <div className="import-step-foot">
              <button className="btn btn-primary btn-lg" onClick={save} disabled={saving}><Icon name="check" size={16} /> {saving ? "Saving…" : `Save ${parsed.length} question${parsed.length === 1 ? "" : "s"}`}</button>
              {saveMsg && <span className="mono" style={{ fontSize: 12.5, color: "var(--ink-2)" }}>{saveMsg}</span>}
            </div>
          </div>
        )}

        {!parsed && saveMsg && <div className="panel" style={{ padding: 14, color: "var(--good)" }}>{saveMsg}</div>}

        {/* BANK — grouped by topic, searchable, compact single-line rows */}
        <div className="import-bank">
          <div className="import-bank-head">
            <p className="section-label" style={{ margin: 0 }}>
              Your imported questions {bank.length > 0 && <span className="mono" style={{ color: "var(--ink-3)" }}>· {bank.length}</span>}
            </p>
            {bank.length > 0 && (
              <div className="import-bank-tools">
                <div className="import-search">
                  <Icon name="search" size={13} />
                  <input value={filter} onChange={e => setFilter(e.target.value)} placeholder="Search questions or topics…" />
                  {filter && <button className="import-search-x" title="Clear" onClick={() => setFilter("")}>×</button>}
                </div>
                {groups.length > 1 && <button className="mini-btn" onClick={toggleAll}>{allCollapsed ? "Expand all" : "Collapse all"}</button>}
              </div>
            )}
          </div>

          {bankLoading && <div className="rd-empty mono">Loading…</div>}
          {!bankLoading && bank.length === 0 && <div className="rd-empty mono">Nothing imported yet — add some above.</div>}
          {!bankLoading && bank.length > 0 && groups.length === 0 && <div className="rd-empty mono">No questions match “{filter.trim()}”.</div>}

          <div className="import-groups">
            {groups.map(([topic, items]) => {
              const open = filtering || !collapsed.has(topic);
              return (
                <div className="import-group" key={topic}>
                  <button className="import-group-head" onClick={() => toggleGroup(topic)}>
                    <Icon name="arrow" size={12} style={{ transform: open ? "rotate(90deg)" : "none", transition: "transform .15s" }} />
                    <span className="igh-title">{topic}</span>
                    <span className="igh-count mono">{items.length}</span>
                  </button>
                  {open && (
                    <div className="import-group-list">
                      {items.map(q => (
                        <div className="ibi-row" key={q.id}>
                          <button className="ibi-row-main" onClick={() => setPracticing(q)} title="Practice this question">
                            <span className="ibi-row-text"><MathText>{snippet(q.text)}</MathText></span>
                            <span className="ibi-row-meta mono">
                              {q.marks}m
                              {q.has_answer && <span className="ibi-tag good" title="Final answer is auto-checkable">✓</span>}
                              {q.has_image && <span className="ibi-tag" title="Has a diagram">📎</span>}
                            </span>
                          </button>
                          <button className="rc-discard" title="Delete this question" onClick={() => remove(q.id)}>×</button>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      </div>
    </div>
  );
}
