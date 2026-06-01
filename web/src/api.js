/* API client. One function per studybot endpoint, replacing the prototype's
   mock window.PB. JSON over fetch; SSE for streaming build/grade flows. */

async function req(method, path, body) {
  const opts = { method, headers: {} };
  if (body !== undefined && !(body instanceof FormData)) {
    opts.headers["Content-Type"] = "application/json";
    opts.body = JSON.stringify(body);
  } else if (body instanceof FormData) {
    opts.body = body;
  }
  const res = await fetch(path, opts);
  if (!res.ok) throw new Error(`${method} ${path} → ${res.status}`);
  const ct = res.headers.get("content-type") || "";
  return ct.includes("application/json") ? res.json() : res.text();
}
export const getJSON = (p) => req("GET", p);
export const postJSON = (p, b) => req("POST", p, b ?? {});
export const del = (p) => req("DELETE", p);

export function qs(params) {
  const u = new URLSearchParams();
  for (const [k, v] of Object.entries(params || {})) if (v != null && v !== "") u.set(k, v);
  const s = u.toString();
  return s ? "?" + s : "";
}

/* ---- SSE helpers ---- */
// GET stream via EventSource. onEvent(parsedData). Returns the EventSource (call .close()).
export function openSSE(path, onEvent, onError) {
  const es = new EventSource(path);
  es.onmessage = (e) => {
    if (!e.data) return;
    let data; try { data = JSON.parse(e.data); } catch { data = e.data; }
    onEvent(data, es);
  };
  if (onError) es.onerror = onError;
  return es;
}
// POST stream: parse text/event-stream from a fetch body. Calls onEvent per `data:` frame.
export async function postSSE(path, body, onEvent, signal) {
  const res = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
    signal,
  });
  if (!res.ok || !res.body) throw new Error(`POST ${path} → ${res.status}`);
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) !== -1) {
      const frame = buf.slice(0, idx); buf = buf.slice(idx + 2);
      const dataLines = frame.split("\n").filter(l => l.startsWith("data:")).map(l => l.slice(5).trim());
      if (!dataLines.length) continue;
      const payload = dataLines.join("\n");
      let data; try { data = JSON.parse(payload); } catch { data = payload; }
      onEvent(data);
    }
  }
}

/* ---- Subjects ---- */
export const getSubjects = () => getJSON("/api/subjects");

/* ---- Read endpoints (screen data) ---- */
export const getDashboard = (subjectId) => getJSON("/api/dashboard" + qs({ subject_id: subjectId }));
export const getNotebook = (subjectId) => getJSON("/api/notebook" + qs({ subject_id: subjectId }));
export const getRoadmap = (subjectId) => getJSON("/api/roadmap" + qs({ subject_id: subjectId }));
export const getReview = (subjectId) => getJSON("/api/review" + qs({ subject_id: subjectId }));
export const getFormulas = (subjectId) => getJSON("/api/formulas" + qs({ subject_id: subjectId }));
export const search = (query, subjectId) => getJSON("/api/search" + qs({ q: query, subject_id: subjectId }));
export const getStudyPlan = (subjectId, params) => getJSON("/api/study-plan" + qs({ subject_id: subjectId, ...(params || {}) }));

/* ---- Settings ---- */
export const getSettings = () => getJSON("/api/settings");
export const saveSettings = (settings) => postJSON("/api/settings", settings);
export const getModelOptions = () => getJSON("/api/model-options");

/* ---- Work timer: daily focus-time log (SQLite) ---- */
export const getWorklog = () => getJSON("/api/worklog");
export const logWork = (day, seconds) => postJSON("/api/worklog", { day, seconds });

/* ---- Learn ---- */
export const getLearnTopics = (subjectId) => getJSON("/api/learn/topics" + qs({ subject_id: subjectId }));
export const getLesson = (topicId) => getJSON("/api/learn/lesson/" + encodeURIComponent(topicId));
export const generateLesson = (topicId, force, grounded) => postJSON(`/api/learn/lesson/${encodeURIComponent(topicId)}/${force ? "regenerate" : "generate"}`, { grounded: !!grounded });
export const getTopicDetail = (topicId) => getJSON("/api/learn/topic-detail/" + encodeURIComponent(topicId));
export const toggleLearned = (topicId, learned) => postJSON("/api/learn/toggle", { topic_id: topicId, learned });
export const getPdfs = (subjectId) => getJSON("/api/learn/pdfs" + qs({ subject_id: subjectId }));
export const getPdfMeta = (pdfId) => getJSON(`/api/learn/pdf/${encodeURIComponent(pdfId)}/meta`);
export const pdfUrl = (pdfId) => `/api/learn/pdf/${encodeURIComponent(pdfId)}`;
export const savePdfPage = (pdfId, page) => postJSON(`/api/learn/pdf/${encodeURIComponent(pdfId)}/page`, { page });
export const deletePdf = (pdfId) => del(`/api/learn/pdf/${encodeURIComponent(pdfId)}`);
export function uploadPdf(subjectId, topicId, file) {
  const fd = new FormData();
  fd.append("file", file);
  if (subjectId != null) fd.append("subject_id", subjectId);
  if (topicId != null) fd.append("topic_id", topicId);
  return req("POST", "/api/learn/upload-pdf", fd);
}

/* ---- Learn: ground lessons in the user's own textbook PDFs (LlamaParse) ---- */
export const getGrounding = (topicId) => getJSON("/api/learn/grounding/" + encodeURIComponent(topicId));
export const groundingIndex = (topicId, pdfId) => postJSON(`/api/learn/grounding/${encodeURIComponent(topicId)}/index`, { pdf_id: pdfId });
export const groundingParse = (topicId, pdfId, start, end) => postJSON(`/api/learn/grounding/${encodeURIComponent(topicId)}/parse`, { pdf_id: pdfId, start, end });

/* ---- Study (daily) ---- */
export const studyStart = (payload) => postJSON("/api/study/start", payload);
export const studyResume = (subjectId, sessionId) => getJSON("/api/study/resume" + qs({ subject_id: subjectId, session_id: sessionId }));
export const studyTopics = (subjectId) => getJSON("/api/study/topics" + qs({ subject_id: subjectId }));
export const markLearned = (subjectId, topicIds, learned) => postJSON("/api/study/mark-learned", { subject_id: subjectId, topic_ids: topicIds, learned });
export const getPapers = (subjectId) => getJSON("/api/papers" + qs({ subject_id: subjectId }));
export const buildStatusURL = (buildId) => "/api/study/build-status" + qs({ build_id: buildId });
export const studySubmit = (payload) => postJSON("/api/study/submit", payload);
export const studySkip = (payload) => postJSON("/api/study/skip", payload);
export const studyFlag = (payload) => postJSON("/api/study/flag", payload);
export const studyDiscard = (payload) => postJSON("/api/study/discard", payload);
export const studyConsolidate = (payload) => postJSON("/api/study/consolidate", payload);
export const studyComplete = (sessionId) => getJSON("/api/study/complete" + qs({ session_id: sessionId }));

/* ---- Study (mock paper) ---- */
export const mockStart = (payload) => postJSON("/api/study/mock-start", payload);
export const mockSubmit = (payload) => postJSON("/api/study/mock-submit", payload);

/* ---- Derivation trainer ---- */
export const deriveStart = (params) => getJSON("/api/derive/start" + qs(params));
export const deriveGradeStep = (payload) => postJSON("/api/derive/grade-step", payload);
export const deriveHint = (payload) => postJSON("/api/derive/hint", payload);
export const deriveFinish = (payload) => postJSON("/api/derive/finish", payload);

/* ---- Drills (sanity / misconception) ---- */
export const drillStart = (params) => getJSON("/api/drill/start" + qs(params));
export const drillGrade = (payload) => postJSON("/api/drill/grade", payload);
export const drillFinish = (payload) => postJSON("/api/drill/finish", payload);
export const drillHarvest = (payload) => postJSON("/api/drill/harvest", payload);

/* ---- Review ---- */
export const reviewMark = (payload) => postJSON("/api/review/mark", payload);

/* ---- Imported questions (user-supplied, token-free) ---- */
export const importQuestions = (payload) => postJSON("/api/questions/import", payload);
export const getImportedQuestions = (subjectId) => getJSON("/api/questions/imported" + qs({ subject_id: subjectId }));
export const deleteQuestion = (id) => del("/api/questions/" + encodeURIComponent(id));
export const checkAnswer = (questionId, finalAnswer) => postJSON("/api/questions/check", { question_id: questionId, final_answer: finalAnswer });
export function uploadQuestionImage(questionId, file) {
  const fd = new FormData();
  fd.append("file", file);
  return req("POST", "/api/questions/" + encodeURIComponent(questionId) + "/image", fd);
}
