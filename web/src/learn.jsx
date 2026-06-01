/* LEARN — 3-pane lesson environment: topic tree, lesson, right rail + PDFs.
   Data: /api/dashboard (tree), /api/learn/lesson, /api/learn/topic-detail,
   /api/formulas (per-topic practice), /api/learn/pdf*. */
import { useState, useEffect, useRef } from "react";
import { Icon, Tex, MathText, Markdown, masteryVar, useData } from "./lib.jsx";
import { getDashboard, getLesson, generateLesson, getTopicDetail, getFormulas, uploadPdf, pdfUrl, savePdfPage, getGrounding, groundingIndex, groundingParse } from "./api.js";

function PdfModal({ pdf, onClose }) {
  const [page, setPage] = useState(1);
  const [saved, setSaved] = useState(false);
  useEffect(() => {
    if (!pdf) return;
    setPage(pdf.lastPage || 1); setSaved(false);
    const h = (e) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", h);
    return () => window.removeEventListener("keydown", h);
  }, [pdf]);
  if (!pdf) return null;
  const save = () => { if (pdf.id != null) savePdfPage(pdf.id, page).then(() => setSaved(true)).catch(() => {}); else setSaved(true); };
  return (
    <div className="pdf-modal" onClick={onClose}>
      <div className="pdf-modal-content" onClick={e => e.stopPropagation()}>
        <div className="pdf-modal-head">
          <div>
            <div className="pmh-name">{pdf.name}</div>
            <div className="pmh-meta mono">{pdf.pages ? `page ${page} / ${pdf.pages}` : `page ${page}`}</div>
          </div>
          <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
            <div className="pager">
              <button onClick={() => setPage(p => Math.max(1, p - 1))}>−</button>
              <input className="mono" value={page} onChange={e => setPage(Math.max(1, Math.min(pdf.pages || 9999, +e.target.value || 1)))} />
              <button onClick={() => setPage(p => Math.min(pdf.pages || 9999, p + 1))}>+</button>
            </div>
            <button className="mini-btn" onClick={save}><Icon name="check" size={12} style={{ verticalAlign: "-1px" }} /> {saved ? "Saved" : "Save position"}</button>
            <button className="pdf-close" onClick={onClose}>×</button>
          </div>
        </div>
        <div className="pdf-modal-body">
          {pdf.url
            ? <iframe src={pdf.url + "#page=" + page} title={pdf.name} />
            : <div className="pdf-placeholder"><Icon name="book" size={40} style={{ color: "var(--ink-4)" }} /><div className="mono" style={{ color: "var(--ink-2)", marginTop: 14 }}>{pdf.name}</div></div>}
        </div>
      </div>
    </div>
  );
}

const SECTIONS = [["concept", "Concept"], ["equations", "Equations"], ["worked", "Worked examples"], ["pitfalls", "Pitfalls"], ["intuition", "Intuition"]];

export function Learn({ dir, subjectId, launchPractice, topic, setTopic }) {
  const { data: dash } = useData(() => getDashboard(subjectId), [subjectId]);
  const { data: formulasResp } = useData(() => getFormulas(subjectId), [subjectId]);
  const modules = (dash && dash.ok ? dash.modules : []) || [];
  const allFormulas = (formulasResp && formulasResp.ok ? formulasResp.formulas : []) || [];

  const [sel, setSel] = useState(topic || null);
  const [lesson, setLesson] = useState(undefined);  // undefined=loading, null=none, obj=lesson
  const [detail, setDetail] = useState(null);
  const [generating, setGenerating] = useState(false);
  const [cached, setCached] = useState(() => new Set());
  const [uploads, setUploads] = useState([]);
  const [viewing, setViewing] = useState(null);
  const [dragOver, setDragOver] = useState(false);
  const fileRef = useRef(null);
  const [grounding, setGrounding] = useState(null);   // {suggestions, needs_index, grounded, configured}
  const [gBusy, setGBusy] = useState("");             // pdf_id currently parsing/indexing
  const [gErr, setGErr] = useState("");               // last grounding error (shown in the card)
  const [ranges, setRanges] = useState({});           // pdf_id -> {start,end} (1-indexed, user-editable)

  // sync external topic selection (from palette / openTopic / dashboard links)
  useEffect(() => { if (topic && topic !== sel) setSel(topic); }, [topic]);
  // default selection once the tree loads
  useEffect(() => {
    if (sel == null && modules.length) {
      const first = modules.flatMap(m => m.groups.flatMap(g => g.leaves))[0];
      if (first) setSel(first.id);
    }
  }, [modules]);

  // load lesson + detail + grounding status when selection changes
  useEffect(() => {
    if (sel == null) return;
    setLesson(undefined); setDetail(null); setGrounding(null); setRanges({}); setGErr("");
    getLesson(sel).then(r => {
      const l = r && r.ok ? r.lesson : null;
      setLesson(l);
      if (l) setCached(c => new Set([...c, sel]));
    }).catch(() => setLesson(null));
    getTopicDetail(sel).then(r => setDetail(r && r.ok ? r : null)).catch(() => {});
    getGrounding(sel).then(r => setGrounding(r && r.ok ? r : null)).catch(() => setGrounding(null));
  }, [sel]);

  // user-editable 1-indexed page range, defaulting to the suggested range
  const rangeFor = (sug) => ({ start: sug.start + 1, end: sug.end + 1, ...(ranges[sug.pdf_id] || {}) });
  const setRange = (pdfId, patch) => setRanges(rs => ({ ...rs, [pdfId]: { ...rs[pdfId], ...patch } }));

  // build a book's chapter→page index (one-time, parses ~18 front pages)
  const doIndex = (item) => {
    setGBusy(item.pdf_id); setGErr("");
    groundingIndex(sel, item.pdf_id)
      .then(res => { if (res && res.ok) setGrounding(res); else setGErr((res && res.error) || "Indexing failed."); })
      .catch(e => setGErr(String(e && e.message || e))).finally(() => setGBusy(""));
  };
  // parse the confirmed page range for a suggestion (0-indexed inclusive)
  const doParse = (sug) => {
    const r = rangeFor(sug);
    setGBusy(sug.pdf_id); setGErr("");
    groundingParse(sel, sug.pdf_id, r.start - 1, r.end - 1)
      .then(res => { if (res && res.ok) setGrounding(res); else setGErr((res && res.error) || "Parsing failed."); })
      .catch(e => setGErr(String(e && e.message || e))).finally(() => setGBusy(""));
  };
  // (re)generate the lesson grounded in the parsed source material
  const generateGrounded = () => {
    setGenerating(true); setGErr("");
    generateLesson(sel, true, true).then(r => {
      if (r && r.ok) {
        setLesson(r.lesson); setCached(c => new Set([...c, sel]));
        getGrounding(sel).then(g => setGrounding(g && g.ok ? g : null)).catch(() => {});
      } else setGErr((r && r.error) || "Generation failed.");
    }).catch(e => setGErr(String(e && e.message || e))).finally(() => setGenerating(false));
  };
  const anyParsed = !!(grounding && grounding.suggestions && grounding.suggestions.some(s => s.parsed));

  // locate selected leaf + its module/group context
  let selLeaf = null, selModule = null, selGroup = null;
  for (const m of modules) {
    for (const g of m.groups) {
      const f = g.leaves.find(l => l.id === sel);
      if (f) { selLeaf = f; selModule = m; selGroup = g; break; }
    }
    if (selLeaf) break;
  }

  const topicFormulas = allFormulas.filter(f => f.topic_id === sel);
  const formulaIdForEq = (eq) => {
    const m = topicFormulas.find(f => f.name === eq.name);
    return (m || topicFormulas[0] || {}).id;
  };

  const generate = (force) => {
    setGenerating(true);
    generateLesson(sel, force).then(r => {
      if (r && r.ok) { setLesson(r.lesson); setCached(c => new Set([...c, sel])); }
    }).catch(() => {}).finally(() => setGenerating(false));
  };

  const addFiles = (fileList) => {
    [...fileList].filter(f => /pdf$/i.test(f.type) || /\.pdf$/i.test(f.name)).forEach(f => {
      const local = { name: f.name, size: (f.size / 1048576).toFixed(1) + " MB", url: URL.createObjectURL(f), lastPage: 1 };
      setUploads(u => [local, ...u]);
      uploadPdf(subjectId, sel, f).catch(() => {});
    });
  };

  const scrollTo = (id) => {
    const el = document.getElementById(id);
    if (el) window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - 78, behavior: "smooth" });
  };

  const mastery = detail && detail.mastery ? detail.mastery : null;
  const score = mastery ? (mastery.score || 0) : (selLeaf ? selLeaf.score : 0);
  const refs = detail ? detail.references : null;
  const refRows = refs ? [
    refs.feynman && { book: "Feynman", loc: refs.feynman, url: refs.feynman_url },
    refs.hrk && { book: "HRK", loc: "ch. " + refs.hrk },
    refs.riley && { book: "Riley", loc: refs.riley },
    refs.boas && { book: "Boas", loc: refs.boas },
    refs.sadri && { book: "Sadri", loc: refs.sadri },
    refs.other && { book: "Ref", loc: refs.other },
  ].filter(Boolean) : [];
  const detailPdfs = (detail && detail.pdfs ? detail.pdfs : []).map(p => ({
    id: p.id, name: p.filename, size: ((p.size || 0) / 1048576).toFixed(1) + " MB",
    url: pdfUrl(p.id), lastPage: p.last_page || 1,
  }));
  const pdfs = [...uploads, ...detailPdfs];

  return (
    <div className="page page-enter">
      <PdfModal pdf={viewing} onClose={() => setViewing(null)} />
      <div className="learn-grid">
        {/* LEFT — topic tree */}
        <aside className="learn-rail">
          <p className="section-label bare" style={{ marginBottom: 14 }}>Topics</p>
          {modules.map((m, i) => (
            <div className="tree-mod" key={i}>
              <div className="tree-mod-title">{m.code} · {m.title}</div>
              {m.groups.map((g, j) => (
                <div className="tree-group" key={j}>
                  <div className="tree-group-title">{g.title}</div>
                  {g.leaves.map((l, k) => (
                    <div key={k} className={"tree-leaf" + (sel === l.id ? " sel" : "")} onClick={() => { setSel(l.id); setTopic && setTopic(l.id); }}>
                      <span className="tdot" style={{ background: masteryVar(l.score) }} />
                      <span className="tname">{l.title}</span>
                      {cached.has(l.id) && <span className="tcheck"><Icon name="check" size={11} /></span>}
                    </div>
                  ))}
                </div>
              ))}
            </div>
          ))}
        </aside>

        {/* CENTER — lesson */}
        <main className="lesson">
          <h1 className="lesson-title">{selLeaf ? selLeaf.title : "Select a topic"}</h1>
          <div className="lesson-module">{selModule ? `${selModule.code} — ${selModule.title}` : ""}{selGroup ? ` · ${selGroup.title}` : ""}</div>

          {lesson === undefined && sel != null && (
            <div className="panel" style={{ padding: 28, color: "var(--ink-3)" }}>Loading lesson…</div>
          )}

          {lesson === null && !generating && (
            <div className="panel signature" style={{ textAlign: "center", padding: "50px 30px" }}>
              <p style={{ color: "var(--ink-2)", fontSize: 14.5, marginBottom: 20, maxWidth: 380, marginInline: "auto", lineHeight: 1.7 }}>
                No lesson cached for this topic yet. Generate one — it’s written once and stored forever.
              </p>
              <button className="btn btn-primary btn-lg" onClick={() => generate(false)}><Icon name="spark" size={16} /> Generate lesson</button>
              <p className="mono" style={{ color: "var(--ink-4)", fontSize: 11, marginTop: 14 }}>via your configured model · cached after first write</p>
            </div>
          )}

          {generating && (
            <div className="panel signature" style={{ textAlign: "center", padding: "50px 30px" }}>
              <div className="big-number accent-glow" style={{ fontSize: 30, color: "var(--accent)", marginBottom: 12 }}><Icon name="spark" size={26} /></div>
              <p className="mono" style={{ color: "var(--ink-2)", fontSize: 13 }}>Writing lesson with Claude<span className="cursor-blink" /></p>
              <p className="mono" style={{ color: "var(--ink-4)", fontSize: 11, marginTop: 8 }}>concept · equations · worked examples · pitfalls · intuition</p>
            </div>
          )}

          {lesson && !generating && (
            <>
              {lesson.sources && lesson.sources.length > 0 && (
                <div className="lesson-grounded mono">
                  <Icon name="book" size={12} /> Grounded in {lesson.sources
                    .map(s => `${s.display} p.${s.page}`)
                    .filter((v, i, a) => a.indexOf(v) === i).join(" · ")}
                </div>
              )}
              <div className="lesson-nav">
                {SECTIONS.map(([id, label]) => (
                  <button key={id} className="lesson-nav-pill" onClick={() => scrollTo("sec-" + id)}>{label}</button>
                ))}
              </div>

              <h4 id="sec-concept">Concept</h4>
              <Markdown>{lesson.concept_md}</Markdown>

              {lesson.equations && lesson.equations.length > 0 && <>
                <h4 id="sec-equations">Key equations</h4>
                <div className="eq-grid">
                  {lesson.equations.map((eq, i) => {
                    const fid = formulaIdForEq(eq);
                    return (
                      <div className="eq-card" key={i}>
                        <div className="eq-name">{eq.name}</div>
                        <div className="eq-body"><Tex tex={eq.latex} display /></div>
                        {fid != null && (
                          <div className="eq-actions">
                            <button className="eq-mini-btn" onClick={() => launchPractice("derive", fid)}><Icon name="spark" size={11} style={{ verticalAlign: "-1px" }} /> Derive it</button>
                            <button className="eq-mini-btn" onClick={() => launchPractice("sanity", fid)}>⚖ Sanity check</button>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </>}

              <h4 id="sec-worked">Worked examples</h4>
              {Array.isArray(lesson.worked_examples) && lesson.worked_examples.length > 0
                ? lesson.worked_examples.map((w, i) => (
                  <div className="worked" key={i} style={{ marginTop: i ? 12 : 0 }}>
                    <div className="worked-prompt"><strong>{w.title}</strong> — <MathText>{w.problem}</MathText></div>
                    <div className="ws-m"><Markdown>{w.solution_steps_md}</Markdown></div>
                  </div>
                ))
                : <div className="worked"><Markdown>{lesson.worked_examples_md}</Markdown></div>}

              <h4 id="sec-pitfalls">Common pitfalls</h4>
              <Markdown>{lesson.pitfalls_md}</Markdown>

              <h4 id="sec-intuition">Intuition</h4>
              <div className="intuition"><Markdown>{lesson.intuition_md}</Markdown></div>

              {topicFormulas.length > 0 && (
                <div className="test-yourself">
                  <div>
                    <div className="ty-title display">Ready to test it?</div>
                    <div className="ty-sub">Walk through a guided derivation, or pressure-test it with a sanity check.</div>
                  </div>
                  <div style={{ display: "flex", gap: 8 }}>
                    <button className="btn" onClick={() => launchPractice("derive", topicFormulas[0].id)}><Icon name="spark" size={15} /> Derive it</button>
                    <button className="btn btn-primary" onClick={() => launchPractice("sanity", topicFormulas[0].id)}>⚖ Sanity check</button>
                  </div>
                </div>
              )}

              <div style={{ marginTop: 22, display: "flex", gap: 10 }}>
                <button className="btn" onClick={() => generate(true)}><Icon name="refresh" size={14} /> Re-generate</button>
              </div>
            </>
          )}
        </main>

        {/* RIGHT — rail */}
        <aside className="lesson-rail">
          <div className="rail-card">
            <h5>Mastery</h5>
            <div style={{ display: "flex", alignItems: "baseline", gap: 8, marginBottom: 10 }}>
              <span className="big-number" style={{ fontSize: 30, color: masteryVar(score) }}>{Math.round(score * 100)}</span>
              <span className="mono" style={{ color: "var(--ink-3)", fontSize: 13 }}>% · {detail ? detail.attempts.length : 0} recent</span>
            </div>
            <div className="bar"><div className="bar-fill" style={{ width: (score * 100) + "%", background: masteryVar(score) }} /></div>
            <div className="ra-list">
              {detail && detail.attempts.map((a, i) => {
                const ratio = a.total_marks ? a.marks_awarded / a.total_marks : 0;
                const c = ratio >= 0.8 ? "var(--good)" : ratio > 0 ? "var(--warn)" : "var(--bad)";
                return (
                  <div className="ra-item" key={i}>
                    <span className="ra-score mono" style={{ color: c }}>{a.marks_awarded}/{a.total_marks}</span>
                    <span className="ra-src mono">SM-2 {a.sm2_grade}</span>
                    <span className="ra-date mono">{(a.answered_at || "").slice(0, 10)}</span>
                  </div>
                );
              })}
            </div>
          </div>

          <div className="rail-card">
            <h5>Past papers &amp; PDFs</h5>
            <div className={"pdf-drop" + (dragOver ? " over" : "")}
              onClick={() => fileRef.current && fileRef.current.click()}
              onDragOver={e => { e.preventDefault(); setDragOver(true); }}
              onDragLeave={() => setDragOver(false)}
              onDrop={e => { e.preventDefault(); setDragOver(false); addFiles(e.dataTransfer.files); }}>
              <Icon name="book" size={18} style={{ color: "var(--ink-3)" }} />
              <span>Drop a PDF or <span style={{ color: "var(--accent)" }}>browse</span></span>
              <input ref={fileRef} type="file" accept="application/pdf" multiple style={{ display: "none" }} onChange={e => addFiles(e.target.files)} />
            </div>
            <div className="pdf-list">
              {pdfs.map((p, i) => (
                <div className="pdf-list-item" key={i}>
                  <div className="pli-info" onClick={() => setViewing(p)}>
                    <div className="pli-name">{p.name}</div>
                    <div className="pli-meta mono">{p.size}{p.lastPage ? ` · last p.${p.lastPage}` : " · new"}</div>
                  </div>
                  <button className="pli-open" onClick={() => setViewing(p)} title="Open"><Icon name="arrow" size={13} /></button>
                </div>
              ))}
              {pdfs.length === 0 && <div className="mono" style={{ color: "var(--ink-4)", fontSize: 11, padding: "4px 2px" }}>No PDFs yet.</div>}
            </div>
          </div>

          {grounding && (grounding.suggestions.length > 0 || grounding.needs_index.length > 0 || !grounding.configured) && (
            <div className="rail-card">
              <h5>Ground in your textbooks</h5>
              {gErr && <div className="ground-err mono">{gErr}</div>}
              {!grounding.configured ? (
                <div className="mono" style={{ color: "var(--ink-4)", fontSize: 11, lineHeight: 1.5 }}>
                  Add a LlamaParse API key (repo-root “llmaparse key” file or LLAMA_CLOUD_API_KEY) to ground lessons in your own PDFs.
                </div>
              ) : (<>
                {grounding.suggestions.map((sug, i) => {
                  const r = rangeFor(sug);
                  const busy = gBusy === sug.pdf_id;
                  return (
                    <div className="ground-item" key={"s" + i}>
                      <div className="ground-src">{sug.display}{sug.chapter_label ? ` · §${sug.chapter_label}` : ""}<span className="ground-file">{sug.file}</span></div>
                      <div className="ground-range">
                        <span>p.</span>
                        <input type="number" min="1" value={r.start}
                          onChange={e => setRange(sug.pdf_id, { start: Math.max(1, +e.target.value || 1) })} />
                        <span>–</span>
                        <input type="number" min="1" value={r.end}
                          onChange={e => setRange(sug.pdf_id, { end: Math.max(1, +e.target.value || 1) })} />
                      </div>
                      {sug.parsed
                        ? <span className="ground-ok"><Icon name="check" size={11} style={{ verticalAlign: "-1px" }} /> parsed</span>
                        : <button className="mini-btn" disabled={busy} onClick={() => doParse(sug)}>{busy ? "Parsing…" : "Parse pages"}</button>}
                    </div>
                  );
                })}
                {grounding.needs_index.map((it, i) => (
                  <div className="ground-item" key={"n" + i}>
                    <div className="ground-src">{it.display}{it.ref ? ` · ch. ${it.ref}` : ""}<span className="ground-file">{it.file}</span></div>
                    <button className="mini-btn" disabled={gBusy === it.pdf_id} onClick={() => doIndex(it)}>
                      {gBusy === it.pdf_id ? "Indexing…" : "Build contents index"}
                    </button>
                  </div>
                ))}
                {grounding.suggestions.length > 0 && (
                  <button className="btn btn-primary" style={{ width: "100%", marginTop: 10, opacity: anyParsed && !generating ? 1 : .5 }}
                    disabled={!anyParsed || generating} onClick={generateGrounded}>
                    <Icon name="spark" size={13} /> {grounding.grounded ? "Re-ground lesson" : "Generate grounded lesson"}
                  </button>
                )}
                <div className="mono" style={{ color: "var(--ink-4)", fontSize: 10, marginTop: 8, lineHeight: 1.5 }}>
                  Parses just the chapter pages (agentic OCR → LaTeX), then writes the lesson from them. Adjust the range before parsing.
                </div>
              </>)}
            </div>
          )}

          {refRows.length > 0 && (
            <div className="rail-card">
              <h5>References</h5>
              {refRows.map((r, i) => (
                <div className="ref-row" key={i}>
                  <span className="ref-book">{r.book}</span>
                  <span className="ref-loc">{r.loc}</span>
                  {r.url && <a className="ref-link" href={r.url} target="_blank" rel="noreferrer"><Icon name="arrow" size={13} /></a>}
                </div>
              ))}
            </div>
          )}

          {detail && detail.siblings && detail.siblings.length > 0 && (
            <div className="rail-card">
              <h5>Related topics</h5>
              <div className="chip-row">{detail.siblings.map((s, i) => <span className="tag" key={i} style={{ cursor: "pointer" }} onClick={() => { setSel(s.id); setTopic && setTopic(s.id); }}>{s.title}</span>)}</div>
            </div>
          )}

          {detail && detail.notes && detail.notes.length > 0 && (
            <div className="rail-card">
              <h5>Your notes</h5>
              {detail.notes.map((n, i) => (
                <div className="note-item" key={i}>
                  <div className="note-date">{(n.at || "").slice(0, 10)}</div>
                  <Markdown>{n.note}</Markdown>
                </div>
              ))}
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
