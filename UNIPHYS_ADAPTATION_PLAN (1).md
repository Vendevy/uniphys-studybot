# PhysicsBot → UniPhysBot: Adaptation Brief for Claude Code

## Goal

Adapt the existing A-Level `PhysicsBot` system to generate, grade, and spaced-repeat
**first-year university physics** questions, sourced from **Halliday, Resnick & Krane —
Physics (HRK, the rigorous edition)** and **The Feynman Lectures on Physics**, organised around the
**University of Liverpool Year 1 module structure**.

The existing architecture (spec → topic tree → question bank → SM-2 spaced repetition →
streaming grader → dashboard/notebook) is sound and should be **reused, not rebuilt**.
This is an extension, not a rewrite.

---

## Context for the agent: how the current system works

Read the project `README.md` fully before starting. Key facts you must internalise:

- A **subject** (currently `physics`, `maths`) drives config: spec PDF path, topic tree,
  question bank, prompt rules.
- The pipeline is: `extract-spec` (PDF → topic tree JSON) → `build-questions`
  (past papers → tagged question bank) → `study` (generate + grade) → SM-2 scheduling.
- Question generation uses **Claude Sonnet 4.6**; validation uses **Haiku 4.5**;
  grading uses **Sonnet 4.6**. Keep these roles.
- There is a hard **"calculus rule"** in the physics prompt that *forbids* `dx/dt`,
  integrals, and differential equations because OCR H556 excludes calculus.
  **This must be inverted for the new subject.**
- The **past-paper anchor** is optional (a checkbox) — generation already works
  from spec content alone when it's off.
- SM-2, mastery EMA, error-tag boosting, dashboard, notebook, KaTeX, charts, and SVG
  diagrams are all subject-agnostic and should work unchanged.

**Guiding principle:** add a new subject `uniphys` alongside `physics`. Do not break or
remove the existing A-Level subject — it should keep working exactly as-is.

---

## The four big changes

| # | Change | Why |
|---|--------|-----|
| 1 | New subject `uniphys` with its own config block | Isolation from A-Level |
| 2 | New topic-tree source: textbook TOC, not a spec PDF | No exam spec exists |
| 3 | Invert the calculus rule (encourage, don't forbid) | University physics is calculus-based |
| 4 | Add a question **mode**: `computational` vs `conceptual` | Halliday-style vs Feynman-style |

Everything else is additive polish.

---

## Step 1 — Add the `uniphys` subject to config

In `studybot/config.py`:

1. Add a `uniphys` entry to whatever subject registry/dict exists. Mirror the `physics`
   entry's shape so all downstream code finds it.
2. Point its topic-tree path at a new JSON file (Step 2), e.g.
   `data/uniphys_topic_tree.json`.
3. It has **no spec PDF** and **no past-paper directory** — make these optional/nullable
   if the code currently assumes they exist. Add guards so `build-questions` and the
   recall/"View in Paper" feature degrade gracefully (skip, don't crash) when a subject
   has no past papers.
4. Set a `calculus_allowed: true` flag (or invert the existing `forbid_calculus` flag
   into a per-subject setting). Default the A-Level `physics` subject to the old behaviour.

**Acceptance check:** `python -m studybot study uniphys` should reach the generation
step without throwing on missing spec/past-paper paths.

---

## Step 2 — Build the topic tree from the textbook structure

Replace the `extract-spec` step (which parses a spec PDF) with a static, hand-curated
topic tree. The structure should mirror the existing tree's JSON schema (paper → module →
topic-group → leaf) but remapped to:

```
Liverpool module (PHYS101…) 
  └─ Halliday chapter range 
       └─ topic group 
            └─ leaf topic   (+ feynman_ref tag)
```

Create `data/uniphys_topic_tree.json`. Each **leaf** node should carry:
- `id` — stable kebab-case id, e.g. `phys101-newtons-laws`
- `title` — human readable
- `module` — Liverpool module code
- `halliday_ch` — chapter number(s)
- `feynman_ref` — Feynman volume + chapter(s), or `null`
- `mode_default` — `computational` or `conceptual` (used to bias generation)

Use this mapping as the seed content (agent: expand each module into ~4–8 leaf topics
following Halliday's section granularity):

### PHYS101 — Dynamics & Relativity
- HRK ch. 2–13 (kinematics, Newton's laws, work-energy, momentum, rotation)
  + ch. 20 (special relativity)
- Feynman Vol 1 ch. 8–20; relativity Vol 1 ch. 15–17
- `mode_default`: mostly `computational`, relativity leaves `conceptual`

### PHYS102 — Thermal Physics & Properties of Matter
- HRK ch. 21–24 (temperature, kinetic theory, first law, entropy)
- Feynman Vol 1 ch. 39–46 (**prioritise Feynman here — it's exceptional on thermo**)
- `mode_default`: mixed; entropy/2nd-law leaves `conceptual`

### PHYS103 — Electricity, Magnetism & Waves
- HRK ch. 25–34 (E&M) + ch. 17–19 (oscillations & waves)
- Feynman Vol 1 ch. 21–30 (waves); Vol 2 (E&M, dip in lightly)
- `mode_default`: `computational`; "what is a field" type leaves `conceptual`
- **Heaviest module — give it the most leaf topics.**

### PHYS104 — Foundations of Quantum Physics
- HRK ch. 45–48
- Feynman Vol 1 ch. 37–38, then **Vol 3 ch. 1–3** (best quantum intuition intro)
- `mode_default`: lean `conceptual` early, `computational` for quantisation/energy levels

### PHYS105 — Introduction to Computational Physics
- **No textbook leaves.** Instead create leaves for Python fundamentals:
  numpy arrays, matplotlib plotting, numerical integration (trapezium/Euler),
  curve fitting, reading data files.
- `mode_default`: `computational`, but questions should ask the student to *describe
  an algorithm / pseudocode*, not just compute. Tag these `mode: code`.

### PHYS106 — Practical Physics I
- Leaves: random vs systematic error, uncertainty propagation, combining uncertainties,
  significant figures, graph fitting & gradients, writing a method.
- `mode_default`: `conceptual` / evaluative — reuse the existing "method evaluation"
  and "estimation with justification" conceptual moves.

### PHYS107 / PHYS108 — Mathematics for Physicists I & II
- Leaves: differentiation, integration techniques, vectors & dot/cross products,
  complex numbers, ODEs (1st & 2nd order), partial derivatives, series expansions,
  matrices & eigenvalues.
- Reference: **Boas — Mathematical Methods in the Physical Sciences** as `textbook_ref`.
- `mode_default`: `computational`. **These underpin everything — weight them so the
  weakest-topic picker surfaces them early.**

### Optional modules (only if the student selects them)
- **PHYS115 Medical Physics** — HRK modern-physics ch. (45–48); `conceptual`
- **PHYS135 Nuclear Science** — HRK ch. 50–52, Feynman Vol 1 ch. 52; mixed
- **PHYS155 Astrophysics** — Feynman Vol 1 ch. 7 (gravity), Carroll & Ostlie
  *Intro to Modern Astrophysics* ch. 1–3 as `textbook_ref`; mixed.
  (Stellar properties, HR diagrams, luminosity–distance — `computational`.)

Add a CLI command `python -m studybot load-tree uniphys` that validates and loads this
JSON (replacing `extract-spec` for this subject), or have config load it directly.

**Acceptance check:** `python -m studybot progress uniphys` renders the full tree with
0% mastery across all modules.

---

## Step 3 — Invert the calculus rule + add textbook context

In the generation prompt (wherever the `physics` calculus prohibition lives):

1. Gate the prohibition behind the subject's `calculus_allowed` flag.
2. For `uniphys`, replace it with a **positive** instruction, e.g.:
   > "This is first-year university physics. Use calculus freely where appropriate —
   > derivatives, integrals, and differential equations are expected. Prefer deriving
   > a result symbolically before substituting numbers. Match the rigour of Halliday,
   > Resnick & Krane (Physics)."
3. Add a **textbook-context injection**: since there's no past-paper anchor, give the
   generator a short context string per leaf — the `halliday_ch`, `feynman_ref`, and a
   one-line topic description from the tree — so questions stay on-syllabus and at the
   right level. This replaces the "past-paper style anchor" role for `uniphys`.
   **The topic tree alone is sufficient** — full textbook PDFs are NOT required for the
   system to work. If the human supplies legitimately-owned chapter text or short
   summaries, fold them into this context string for higher fidelity, but treat them as
   an optional enhancement, not a dependency. (The Feynman Lectures are freely and
   legally available online at feynmanlectures.caltech.edu; HRK should only be used from
   a copy the human owns or borrows.)
4. Keep the **anti-repetition** "do not repeat last 8 scenarios" mechanism unchanged.

**Acceptance check:** Generated `uniphys` questions use calculus notation and KaTeX
renders it. A `phys101` projectile question should look like an HRK problem, not an
A-Level one.

---

## Step 4 — Add the computational / conceptual question mode

Extend the difficulty system (don't replace it):

1. Add a **mode selector** to the study start screen (alongside the existing difficulty
   selector): `Computational` (Halliday-style numeric problem-solving) vs `Conceptual`
   (Feynman-style "explain / why / estimate" questions) vs `Mixed`.
2. Pass the mode into the generation prompt:
   - **Computational** → reuse existing quantitative behaviour, calculus on.
   - **Conceptual** → force the existing qualitative/evaluative conceptual moves
     (qualitative-before-quantitative, limiting-case reasoning, misconception traps,
     estimation with justification). No final numeric answer required; grade on
     reasoning quality.
3. When a leaf has a `feynman_ref`, **conceptual** mode should explicitly reference the
   Feynman framing in the prompt context ("in the spirit of Feynman Vol X ch. Y").
4. Store `mode` on each generated question (like the existing `scenario` tag) so the
   dashboard and notebook can filter by it.

The grader needs a small tweak: for `conceptual`/`mode: code` questions, weight the
markscheme toward **reasoning, correct physical picture, and valid alternative
approaches** rather than a single numeric answer. The existing "award marks for valid
alternative physics approaches" rule already covers most of this — extend it.

**Acceptance check:** Switching to Conceptual mode on a thermodynamics leaf produces an
"explain why entropy increases…" style question, graded on reasoning, no calculus-heavy
markscheme required.

---

## Step 4b — Replace the A-Level difficulty ladder with a university one

**Why:** the existing ladder topped out at "BPhO/olympiad stretch, strictly within the
spec." That framing is wrong for university physics. There is no fixed spec ceiling,
calculus is now allowed, and the hardest university problems are NOT competition tricks —
they are problems demanding *deeper use of the proper machinery*. The new ladder scales
difficulty by **depth of physical reasoning, not arithmetic load.**

Replace the four A-Level difficulty levels with these five (keep the internal 1–6
numbering if other code depends on it; just remap the meanings):

- **L1 — Direct application.** Single concept, relation essentially implied by context,
  plug-and-chug. (e.g. mass on a spring, given k and m, find the period.)
- **L2 — Standard problem.** Typical HRK end-of-chapter question. One main concept;
  student selects the right relation and executes cleanly. Symbolic-then-numeric.
- **L3 — Multi-step / synthesis.** Two+ concepts combined, or a derivation required
  before substitution. The default "real exam question" level — most daily generation
  should sit here.
- **L4 — Deep reasoning.** Requires exactly one genuine conceptual move (see menu).
  Maths stays first-year; difficulty lives in the thinking. Misconception traps that
  punish formula-matching belong here.
- **L5 — Hard problem-class level.** Combines two+ conceptual moves, at least one
  qualitative/evaluative or a first-principles derivation. Unfamiliar context wrapping
  familiar physics; subtle traps. The final-part exam question that separates a first
  from a 2:1 — always solvable with first-year tools used insightfully, NEVER by
  importing harder maths.

### The non-negotiable guardrail (put this verbatim in the generation prompt)

> "Increase difficulty through depth of physical reasoning — derivations, multi-concept
> synthesis, limiting cases, qualitative analysis, and conceptual traps — NOT through
> heavier arithmetic, larger numbers, or more algebraic grinding. A harder question must
> demand more *understanding*, not more *calculation*. A question that is merely
> computationally tedious is a FAILED hard question."

The final sentence gives both the generator and the Haiku validator an explicit failure
criterion. Have the validator reject L4/L5 questions whose difficulty comes only from
arithmetic.

### Reworked conceptual-moves menu

Keep the existing moves but make these two **first-class and prominent**, as they are the
most authentically "university" and the hardest to fake by formula-matching:

- **Symbolic derivation before substitution** — derive the result in symbols first; only
  then (optionally) put numbers in.
- **Limiting-case verification** — after deriving, ask the student to check a limit
  (parameter → 0 or → ∞), confirm units, or predict behaviour qualitatively.

Plus the carried-over moves: multi-concept synthesis, qualitative-before-quantitative,
recognising the right framework among several, misconception traps, method evaluation,
unfamiliar-context-familiar-physics, estimation with justification.

**Acceptance check:** Generate the same topic at L2 and L5. The L5 version should be
harder because it demands a derivation, a limiting case, or a conceptual trap — NOT
because the numbers are messier. If the only difference is uglier arithmetic, the prompt
or validator is wrong.

---

## Step 4c — Add a "Common Misconceptions" block to the end of every markscheme

**Goal:** every generated markscheme (and ideally extracted ones too) ends with a short
**Misconceptions** section listing the typical wrong turns for that question, so the
student sees not just the right answer but the traps they (or others) fall into.

1. **Generation:** extend the markscheme prompt so the model appends a final section,
   clearly delimited (e.g. a `## Common Misconceptions` heading or a `MISCONCEPTIONS:`
   field in the structured output). Ask for 2–4 bullet points, each naming a specific
   wrong approach or belief and a one-line correction. Keep them concrete and
   topic-specific (e.g. "Treating tension as equal on both sides of a massive pulley —
   it isn't when the pulley has moment of inertia"), not generic ("be careful with
   signs").
2. **Storage:** store the misconceptions as a distinct field on the question record
   (don't bury them inside the markscheme text), so the UI and grader can use them
   separately.
3. **Validation:** the Haiku validator should check the misconceptions are actually
   relevant to the question and physically correct (a wrong "correction" is worse than
   none).
4. **Grader integration:** when grading, if the student's `ERROR_TAGS` include
   `misconception`, the grader should reference the matching misconception bullet in its
   feedback ("this is the tension-on-a-massive-pulley trap from the markscheme").
5. **UI:** render the misconceptions block in the **Review & Consolidate** step and in
   the **Notebook**, collapsed by default. This is high-value revision material — the
   notebook could even grow a per-topic "misconceptions you've hit" view later.

**Acceptance check:** A generated SHM question's markscheme ends with a Misconceptions
block naming SHM-specific traps (e.g. confusing amplitude with displacement, assuming
period depends on amplitude). The block is stored separately and shows in Review.

---

## Step 5 — Wire up the study plan / scheduling for a summer sprint (optional but useful)

The student is doing ~3–4 hrs/day, June→October, ~400 effective hours, aiming to cover
most of Year 1 before term. Add a lightweight **study-plan** feature:

1. A `--plan` flag or dashboard panel that, given a target end date and hours/week,
   distributes leaf topics across weeks in this priority order:
   `PHYS107/108 maths → PHYS101 → PHYS103 → PHYS102 → PHYS104 → PHYS105 → PHYS106`.
2. The weakest-topic picker already exists — bias it by this priority weight so maths
   and PHYS101 surface first, then the heavy E&M module.
3. Show "weeks remaining / topics remaining / on-track?" on the dashboard.

Keep this simple — it's a sort + a progress readout, not a new scheduler. SM-2 still
drives day-to-day recall.

---

## Step 6 — Testing & rollout

1. `python -m studybot load-tree uniphys` (or config load) — tree validates, no errors.
2. `python -m studybot study uniphys` — generates 7 questions across weakest topics,
   calculus present, KaTeX renders, grader returns marks + SM-2 grade + error tags.
3. Run one **Conceptual** session and one **Computational** session — confirm the prompt
   and grader behave differently.
4. Open the dashboard — confirm the `uniphys` tree, mastery colours, and notebook all
   render and that the **A-Level `physics` subject still works untouched**.
5. Confirm graceful handling everywhere past-papers are assumed (recall set,
   "View in Paper" links, mock-paper mode should hide or disable cleanly for `uniphys`).

---

## What NOT to touch

- SM-2 logic, mastery EMA, error-pattern boosting — reuse as-is.
- The grader's partial-credit / error-tag / alternative-approach machinery — extend, don't replace.
- Dashboard / notebook / autosave / resume / KaTeX / Chart.js / SVG rendering — all reusable.
- The existing `physics` (A-Level) and `maths` subjects — must keep working unchanged.

---

## Suggested commit sequence

1. `feat(config): add uniphys subject scaffold + nullable spec/past-paper paths`
2. `feat(tree): add Halliday/Feynman topic tree mapped to Liverpool modules`
3. `feat(prompt): per-subject calculus rule + textbook context injection`
4. `feat(study): computational/conceptual question mode + grader weighting`
5. `feat(difficulty): replace A-Level ladder with depth-based university levels + guardrail`
6. `feat(markscheme): add Common Misconceptions block (gen, validate, store, grade, UI)`
7. `feat(plan): summer study-plan priority weighting + progress readout` *(optional)*
8. `test: end-to-end uniphys session + regression check on A-Level physics`

---

## Open decisions for the human (flag these, don't guess)

- Which **optional module(s)** (PHYS115 / 135 / 155) to include in the tree.
- Whether to buy/borrow HRK & Boas, or rely purely on prompt context + Feynman
  (which is free online). The system works either way — the topic tree is enough on its
  own. Real chapter summaries fed as context only improve question fidelity; they are
  not required, and HRK should only be sourced from a legitimately owned/borrowed copy.
- Whether to keep **mock-paper mode** for `uniphys` (no past papers) or hide it.
