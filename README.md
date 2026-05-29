# PhysicsBot

A self-contained physics study environment: spec → topic tree → tagged question bank → daily sessions with SM-2 spaced repetition → on-demand LLM lessons. CLI plus a local web dashboard with study/grading, a 3-pane Learn tab, formula sheet, roadmap, review queue, settings, export, and Ctrl+K global search. Plus active-practice tools that make you *do* the physics: a step-by-step **Derivation Trainer**, **misconception** and **sanity-check** drills (both spaced-repeated), and deterministic **SymPy** answer-checking.

## Setup

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env   # fill in API keys
python -m studybot init

# Front-end: the web UI is a React single-page app (bundled with esbuild).
# Needs Node 18+. Build it once (re-run after editing anything under web/src/):
npm install
npm run build
```

`./dashboard.sh` builds the bundle automatically the first time if `static/app.js` is missing, so the `npm` steps are optional if you launch via that script.

**API keys** (set in `.env`):
- **Anthropic** — `ANTHROPIC_API_KEY` — generates new practice questions and grades your answers.
- **Gemini** (optional) — `GEMINI_API_KEY` — used for cheap PDF extraction of the spec and past-paper question banks. https://aistudio.google.com/app/apikey
- **DeepSeek** (optional) — `DEEPSEEK_API_KEY` — alternative generation provider; set `GEN_PROVIDER=deepseek` to use.

**Claude CLI (subscription, no API key)** — features added later (Learn-tab lesson generation, the Derivation Trainer, the drills, Feynman audit) route through `~/.local/bin/claude -p` so they consume your subscription bucket instead of API credits. Set `gen_provider=claude_cli` and `gen_model=claude-sonnet-4-6` (or `claude-haiku-4-5-20251001` for cheaper) in `/settings`.

**No extra keys for the active-practice tools** — symbolic answer-checking runs locally via **SymPy** (installed by `pip install -r requirements.txt`). Drill/derivation *content* generation reuses whichever provider is configured above (Claude CLI by default).

## Bring your own past papers

The OCR / Edexcel PDFs are **not** in this repo (copyright). Drop your own files into the layout the code expects:

```
Physics Past Papers/
├─ 171726-specification-accredited-a-level-gce-physics-a-h556.pdf   # OCR H556 spec
├─ Physics Question Paper/
│   └─ Paper 2/
│       └─ June 2017 QP.pdf
│       └─ June 2018 QP.pdf
│       └─ ...
└─ Physics Markscheme/
    └─ Paper 2/
        └─ June 2017 MS.pdf
        └─ ...
```

The labels (`Paper 2`, `June 2017 QP`) are matched against the markscheme filename, so the QP / MS pairs need to share a stem (e.g. `June 2017 QP.pdf` ↔ `June 2017 MS.pdf`).

You can change the paths in `studybot/config.py` if your layout is different.

## CLI usage

```bash
# 1. Extract the topic tree from the spec (one-time, ~30–60 s)
python -m studybot extract-spec physics

# 2. Build the question bank from past papers
python -m studybot build-questions physics                 # all papers
python -m studybot build-questions physics --paper-prefix Paper2-
python -m studybot build-questions physics --retry-failed  # re-run failures from data/failed_papers.json

# 3. Terminal study session (7 new + 3 recall)
python -m studybot study physics

# 4. Terminal mastery report
python -m studybot progress physics

# 5. Web dashboard + study UI
python -m studybot dashboard          # http://localhost:5070
python -m studybot dashboard --port 8080
```

Shell shortcuts (each one cd's into the project, activates `.venv`, and runs the matching subcommand):

```bash
./dashboard.sh          # web UI (forwards extra args, e.g. ./dashboard.sh --port 8080)
./study.sh              # CLI study session
./progress.sh           # CLI mastery report
```

## Web dashboard

Open `http://localhost:5070` after `dashboard.sh`.

The UI is a **React single-page app** (in `web/src/`, bundled to `static/app.js`) served by the Python `http.server`; all data flows over JSON/SSE `/api/*` endpoints, so the real LLM/SymPy/SQLite backend is unchanged. It ships in **three switchable visual directions** via a top-right switch — **Journal** (warm light editorial, default), **Blueprint** (drafting navy + cyan), **Nocturne** (warm dark, gold) — all driven by CSS custom properties in `static/theme.css`; the choice persists in `localStorage`.

The top bar carries the nav: **Dashboard**, **Study**, **Learn**, **Formulas**, **Notebook**, **Roadmap**, plus a gear → **Settings**. **⌘K / Ctrl+K** opens a global search palette from any screen (topics, lessons, formulas, notes, questions, PDFs). Routing is URL-backed (deep-links and refresh work). Active practice (Derivation Trainer, sanity/misconception drills, Review &amp; consolidate) opens as overlays above any screen.

### Dashboard
Overall mastery %, per-topic mastery tree (paper → module → topic-group → leaf, mastery-coloured), and a recent-attempts list (expandable to see your answer + grader feedback). Each attempt row shows the elapsed time alongside the date.

### Study (`/study`)

Two modes selectable on the start screen:

#### Daily Session
- **Number of questions** — stepper input, 1–15 (defaults to `DAILY_NEW`). Plus the recall set is appended as before.
- **Difficulty selector** — four levels:
  1. **3 — Standard A-Level** (default, exam-typical)
  2. **4 — Difficult A-Level** — pick exactly one move from the conceptual-moves menu
  3. **5 — Very Difficult A-Level** — combine two moves; at least one must be qualitative or evaluative
  4. **6 — Extremely Difficult A-Level** — combine two or three moves; subtle traps, BPhO-stretch, strictly within the spec
  At L4+, the prompt injects a menu of named conceptual moves the model picks from — synthesis across spec points, limiting-case reasoning, qualitative-before-quantitative, misconception traps, method evaluation, symbolic derivation before substitution, unfamiliar context with familiar physics, and estimation with justification. Hardness comes from depth of thinking, not from importing harder maths.
- **Model selector** — switch between Claude Sonnet 4.6 and Claude Haiku 4.5 (faster, cheaper) before starting.
- **Past-paper style anchor** — checkbox (default on). When on, one short past-paper question on the same topic is injected as a style reference (form only — the model is told to pick a fresh scenario). Turn off to generate purely from the spec content with no past-paper anchoring.
- **Anti-repetition** — every generation gets a "do not repeat" list of the last 8 generated scenarios on the same topic, with a short kebab-case `scenario` tag (e.g. `skydiver-terminal-velocity`) stored on each question for cheap deduping.
- **Topic picker** — collapsible search-and-tick of leaf topics. Pick up to N (= chosen question count) specific topics, or leave empty to auto-pick the weakest.
- **Live build progress** — questions generated in parallel; the UI streams "3/7 — 4.2.1 Stationary waves" as each one finishes.
- **Streaming grader** — feedback streams token-by-token via SSE.
- **Final-answer box (SymPy check)** — optionally type your final symbolic/numeric answer below the working box. A computer-algebra system checks it for algebraic equivalence against the question's canonical answer and feeds the verdict to the grader, so a correct answer in *any* equivalent form (`m v^2/2` ≡ `½mv²`) is credited and a wrong one isn't talked up. Inconclusive/unparseable input is ignored — the LLM just grades unaided.
- **Charts (Chart.js)** — when a question genuinely needs a graph (e.g. v–t analysis, IV characteristics, decay curve), the model emits structured data and the chart is rendered inline beside the question.
- **SVG diagrams** — for circuit diagrams, free-body diagrams, ray diagrams, and experimental setups, the model generates inline SVG rendered on a dark background.
- **Export question** — download any question (text, markscheme, figure data) as JSON for offline use.
- **Autosave** — every keystroke is saved to `localStorage`.
- **Resume / discard** — close the tab and a banner lists all unfinished sessions; pick which one to resume or discard.
- **Skip** — skip any question without grading (no API cost). Recorded as 0 marks. Keyboard shortcut: Escape.
- **Flag** — per-question button to mark broken / OCR-mangled / disputed questions.
- **Time tracking** — wall-clock per question is logged on every attempt.
- **Review & Consolidate** — at the end, walk back through every question with the markscheme, your answer, and the feedback. You must type a consolidation note before advancing — notes are persisted per-question.

#### Mock Paper
- Pick a past paper from the dropdown. The picker lists every paper with extracted questions, with per-paper question count and total marks.
- Sit the paper end-to-end with a sticky **count-up timer**. **No mid-session feedback** — submission saves the answer and advances to the next question.
- "Finish & Submit Paper" on the last question batch-grades every answer in parallel and shows total awarded / possible.
- Review & Consolidate works the same as daily mode.

#### Recall questions & past-paper figures
- **Recall questions** are past-paper questions due for spaced review (SM-2). If a question references a figure (e.g. "shown in Fig. 2.2"), a **"View in Paper"** link appears — it opens the original past-paper PDF in a new tab so you can look up the diagram.

#### Other UX
- **Subject lock** — generated questions are explicitly framed in the active subject; even subject-agnostic topic titles ("Evaluation of experimental method", "Significant figures") get physics scenarios in physics sessions.
- **Calculus rule** (physics only) — the OCR H556 spec doesn't include calculus, so the prompt forbids dx/dt notation, integrals, and differential equations in both the question and the markscheme. Maths sessions are unaffected.
- **Keyboard shortcuts** — Ctrl+Enter submits, Escape skips, →/← navigate the review modal, Esc closes it.
- **KaTeX** — LaTeX in question/markscheme/feedback (`$...$` and `$$...$$`) renders inline.

### Notebook (`/notebook`)
Surfaces every consolidation note you've written, grouped by topic, newest first. Each entry includes the marks chip, paper-question source, date, an expandable "Question" excerpt, and your note rendered as markdown.

### Learn (`/learn`)

3-pane lesson environment:

- **Left rail** — collapsible topic tree (module → group → leaf) with per-leaf mastery dots (red / yellow / green) and a marker showing which topics already have a generated lesson.
- **Center pane** — lesson view for the selected topic. If no lesson exists yet, click **Generate lesson** to have Claude write one (concept overview, key equations, worked examples, common pitfalls, intuition). Cached forever in the `lessons` table; **Re-generate** overwrites. All math renders via KaTeX (`$...$` and `$$...$$`). Lesson generation defaults to the Claude CLI subscription, not the API.
- **Right rail** — always-on data: References (Feynman / HRK / Riley / Sadri / Boas with clickable Feynman URLs), prerequisites + sibling-topic chips, mastery + recent attempts, your consolidation notes for the topic, and a compact PDF list with upload.

#### Reference links
- Feynman links are built from parsed `FLP Vol. I/II/III Table of Contents.html` files at the repo root (115 chapters indexed). URLs are zero-padded correctly (e.g. `I_08.html`, not `I_8.html`). Refs with unparseable format fall back to a Google site-search link rather than a dead badge.
- To audit every `feynman_ref` in `uniphys_topic_tree.json` against the real TOC, run `python -m scripts.audit_feynman_refs` (batched, uses Claude CLI subscription). Writes a diff to `feynman_audit.json` for manual review — never auto-edits the tree.

#### PDF viewer
PDFs upload to `data/pdfs/` and stream through the iframe modal. The last viewed page persists in DB (`pdfs.last_page`); reopening jumps back to that page via `#page=N`. The **Save position** button prompts for the current page (Chrome's native viewer doesn't expose page state to scripts); Firefox/PDF.js builds can auto-save on close via `navigator.sendBeacon`.

### Formulas (`/formulas`)
Searchable KaTeX-rendered equation library. Self-populating: every equation Claude emits during lesson generation is also upserted into `formulas(topic_id, name, latex, vars_json)`. Grouped by module, live filter on name / topic / symbol, click an equation's topic label to jump to its lesson. Each card also carries two active-practice buttons — **✦ Derive it** and **⚖ Sanity check** (below).

### Derivation Trainer (`/derive`)
Click **✦ Derive it** on any formula to be walked through deriving it yourself, one step at a time. Claude generates (and caches, per formula) a step list — each step shows an instruction but **not** the answer. You type the next line of working in a resizable multi-line box; **Ctrl+Enter** checks it. Grading is **hybrid**: an exact algebraic match is accepted instantly by SymPy; anything else (a different but equivalent rearrangement, a different symbol name like `F` vs `F_s`, or a prose justification) is adjudicated by a short LLM call, so cosmetic differences aren't marked wrong. A three-rung **hint ladder** goes nudge → rationale → reveal. On finish, the attempt is scored and scheduled for spaced review on the formula's own SM-2 track.

### Drills (`/drill`)
Two free-text, LLM-graded drill types, both spaced-repeated:
- **Misconception drills** — harvested *for free* from your own history: any question you got a `misconception` error tag on becomes a card built from that question's stored misconceptions. It shows the plausible-but-wrong belief and asks you to explain why it's wrong and state the correct physics. Trigger a rebuild with **↻ Refresh drills** in Review.
- **Sanity checks** — click **⚖ Sanity check** on a formula to generate 2–4 *limiting-case* ("what happens as `m → 0`? why?") and *dimensional-analysis* questions, graded on the quality of your reasoning against a model answer.

### Roadmap (`/roadmap`)
- **Module ribbons** — sorted weakest-first, showing mastered / in-progress / not-started counts per module and average mastery %.
- **Weakest topics** — 5 lowest-scoring leaves with any attempts, one click to drop into Learn.
- **Upcoming reviews** — SRS-due topics grouped Overdue / Today / This week, pulled from `mastery.next_review`.
- **Active practice** — per-kind totals and due counts (derivations / misconceptions / sanity checks), linking into Review.

### Review (`/review`)
Surfaces the SRS queue that previously ran silently.
- **Practice queue** (top) — every due derivation / misconception card / sanity check from your own `practice_schedule`, each tagged by kind, linking straight into the Derivation Trainer or the matching drill. The **↻ Refresh drills** button re-harvests misconception cards from your recent mistakes.
- **Topic recall** — each due topic offers **Quick review** (launches a Study session on that topic) or **Mark reviewed** (bumps `next_review` forward without a session — a "soft" SM-2 acknowledgement).

### Settings (`/settings`)
In-app form for `DAILY_NEW`, `DAILY_RECALL`, default difficulty, default mode, generation model, generation provider. Values land in a `settings` k/v table so `.env` doesn't need editing for routine tuning.

### Export (`/export`)
- **Download .db** — full SQLite file (topics, attempts, mastery, lessons, formulas, settings).
- **Download notes.md** — every consolidation note grouped by topic.
- **Download progress.json** — attempts + mastery + lesson cache as JSON.

## How it works

| Job | Model | Why |
|---|---|---|
| Spec / past-paper extraction | Gemini 2.5 Flash (or Claude Haiku) | Native PDF parsing, very cheap |
| Generating new questions | Claude Sonnet 4.6 | Best at mimicking exam style and calibrating difficulty |
| Validating generated questions | Claude Haiku 4.5 | Checks solvability, consistency, markscheme accuracy — cheaper than Sonnet |
| Grading answers | Claude Sonnet 4.6 | Reliable partial credit + actionable feedback |
| Learn-tab lessons + Feynman audit | Claude Sonnet 4.6 via **CLI subscription** | Goes through `~/.local/bin/claude -p` so it doesn't bill API credits |
| Derivation / sanity-check *content* | Claude via **CLI subscription** | Generated once, cached per formula; reuses the lesson dispatch |
| Final-answer & derivation-step checking | **SymPy** (no LLM) | Deterministic algebraic equivalence; LLM only when SymPy can't decide |
| Misconception-card *content* | No LLM | Harvested from your history + stored misconceptions |
| Drill / step reasoning grading | Claude (configured provider) | Judges explanations and inconclusive steps |
| Dashboard / progress / notebook / formulas / roadmap / review pages | No LLM | SQLite queries + HTML |

### Claude CLI optimizer (`studybot/llm_claude_cli.py`)

Lesson generation and the Feynman audit fan out many CLI calls; the wrapper applies several token-discipline measures:

- `--no-session-persistence` on every call — guarantees a clean isolated context, no accumulation across calls.
- Schemas are JSON-minified (~40% smaller payload than indented).
- `MAX_PROMPT_CHARS = 20000` guardrail raises `ValueError` rather than silently sending a 50 k-char prompt.
- `call_json_batch()` sends N items in one CLI invocation instead of N — the system prompt + schema is sent once per batch. The Feynman audit runs in batches of 20 (4 calls total for ~70 topics instead of 70).
- `_tidy()` trims trailing whitespace and collapses 3+ blank lines before sending.
- Debug log estimates input tokens (chars/4) per call so context drift is visible.

### Question generation pipeline

1. **Generate** — Sonnet produces a question + markscheme on the weakest topic.
2. **Validate** — Haiku checks the question for solvability, self-consistency, markscheme accuracy, and LaTeX formatting. If it fails, the question is regenerated (up to 2 retries). If Haiku provides a corrected markscheme, the correction is applied.
3. **Calibrated grading** — When the student submits, the grader produces:
   - `MARKS_AWARDED` / `TOTAL_MARKS` — the raw mark
   - `SM2_GRADE` — calibrated from the marks ratio (0–100% maps to 0–5), then adjustable ±1 by the LLM for qualitative factors
   - `ERROR_TAGS` — categorised error types (calculation, units, sig_figs, misconception, missing_explanation, wrong_method, incomplete, notation)
   - `FEEDBACK` — structured by question part with ✅/❌ per marking point
4. **Alternative approaches** — The grader explicitly awards marks for valid alternative physics approaches, even if they aren't in the markscheme.

### Spaced repetition

- **SM-2** per topic (ease, interval, repetitions). Mastery score is a 0–1 EMA of recent grades, used to pick "weakest" topics. Module 1 (practical skills) and Module 2 (foundations) use alpha=0.6 (~3× faster mastery gain) because they are one-off foundational skills; all other topics use alpha=0.2.
- **Error-pattern boosting** — topics with recent repeated low grades (sm2_grade ≤ 2 in the last 14 days) get an error boost of up to 0.3, pushing them higher in the weakest-topics ranking so you study what you keep getting wrong.
- **Active-practice SRS** — derivations, misconception cards, and sanity checks each carry their own SM-2 schedule (`practice_schedule`), independent of topic mastery, and surface in the Review practice queue when due. They reuse the same SM-2 functions as topic recall.
- **Daily set** — by default `DAILY_NEW=7` generated questions on the weakest topics + `DAILY_RECALL=3` past-paper questions due for spaced recall. Recall questions are ordered by: fewest times seen, then lowest last grade, then most overdue.
- **Mock-paper set** — every question from a chosen past paper, in original order. Batch-graded at the end.
- **Files API caching** — uploaded PDFs are tracked in `files_cache` so you don't re-upload between runs.
- **Prompt caching** — the grader splits the question + markscheme (cached) from the student answer (uncached), so re-grades on the same question hit cache.

### LaTeX in markschemes

All mathematical expressions in markschemes and feedback use LaTeX notation (`$...$` for inline math, e.g. `$E_k = \frac{1}{2}mv^2$`). This applies to:
- Generated question markschemes
- Extracted past-paper markschemes
- Grader feedback (structured by question part)

## Cost estimate (Physics, 27 papers, OCR H556)

| Step | Claude only | Gemini + Claude |
|---|---|---|
| Extract spec | ~$0.50 | ~$0.50 |
| Build question bank (27 papers) | ~$54–108 | ~$0.50–1.50 |
| Daily session (7 gen + 3 recall) | ~$0.20–0.35 | ~$0.20–0.35 |
| **One-off setup** | **~$55–110** | **~$1.50–3** |

Per-question cost breakdown (daily session):

| Call | Model | Cost |
|---|---|---|
| Generate question | Sonnet 4.6 | ~$0.01 |
| Validate question | Haiku 4.5 | ~$0.002 |
| Grade answer | Sonnet 4.6 | ~$0.01 |
| **Total per question** | | **~$0.02–0.03** |

Hybrid is ~50× cheaper for the one-time extraction; identical DB quality.

### Learn-tab lesson cost (per-topic, one-time)

Lesson generation is one Claude call returning all five sections at once. Approximate input ~450 tokens, output ~2 000 tokens per lesson.

| Route | Cost per lesson | Cost to fill 68-leaf tree |
|---|---|---|
| Sonnet 4.6 API | ~$0.03 | ~$2 |
| Haiku 4.5 API | ~$0.01 | ~$0.70 |
| Claude CLI subscription | $0 marginal | $0 marginal |

Switch `gen_model` in `/settings` to `claude-haiku-4-5-20251001` if you want cheaper lessons (or want to leave subscription quota for harder work).