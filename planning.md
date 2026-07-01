# Provenance Guard — Planning

## 1. Detection Signals

Two independent signals, each producing a score in `[0, 1]` representing **P(AI-generated)**.

**Signal 1 — LLM-based classification (Groq)**
- **Measures:** Holistic semantic/stylistic coherence — the model reads the whole passage and judges authorship the way a well-read human would (tone, idiosyncrasy, phrasing, narrative logic).
- **Output shape:** `{ "score": float [0,1], "rationale": string }`. The prompt asks Groq to return a probability-style score plus a one-sentence justification (used for audit logging, not for scoring math).
- **Blind spot:** Black-box judgment — no inspectable feature. Biased toward flagging *any* polished/formal writing as AI (skilled human writers, careful ESL writers, academic/technical prose). Depends on an external API being available.

**Signal 2 — Stylometric heuristics (pure Python)**
- **Measures:** Structural statistics — sentence-length variance, type-token ratio (vocabulary diversity), punctuation density, average sentence complexity (clauses per sentence via conjunction/comma count).
- **Output shape:** `{ "score": float [0,1], "features": { "sentence_len_variance": float, "ttr": float, "punct_density": float, "avg_clauses_per_sentence": float } }`. Each raw feature is normalized against a fixed empirical range and averaged into a single `[0,1]` score, where higher = more "AI-typical" (i.e., more structurally uniform).
- **Blind spot:** Purely structural, blind to meaning entirely. Human writers with very consistent structure (minimalists, technical writers) score as AI-like; unreliable on short text (too few sentences for variance/TTR to mean anything).

**Combining into one confidence score:**
```
combined_score = 0.7 * llm_score + 0.3 * stylometric_score
disagreement   = abs(llm_score - stylometric_score)
```
The LLM signal is weighted higher (0.7) because it evaluates meaning, not just structure, and is the stronger standalone predictor. The stylometric signal still meaningfully pulls the combined score when the two disagree. `disagreement` is carried forward into the uncertainty logic below — two independent signals disagreeing sharply is itself evidence the system shouldn't be confident, regardless of what the weighted average lands on.

*Calibration note (found during M4 testing):* the weights started at 0.6/0.4 per the original design, but testing on short paragraphs showed the stylometric score frequently lands near-neutral (0.45–0.60) regardless of authorship — exactly the "insufficient sample size" blind spot named in `## 5. Anticipated Edge Cases`. At 0.4 weight, that near-noise score was enough to dilute a confident LLM verdict (a clearly-human sample at `llm=0.2` combined to `0.308`, just barely miscrossing into "uncertain" instead of "human"). Reweighting to 0.7/0.3 fixed that case without changing behavior on clearly-AI or genuinely-ambiguous inputs. This is a real, disclosed limitation, not fully solved: the disagreement override can still misfire when the stylometric score is simply uninformative (near 0.5) rather than genuinely voting the opposite direction — a confident LLM score paired with a neutral stylometric score can trigger the disagreement override into "uncertain" even though the LLM alone would have been confident. See README for the specific test case.

## 2. Uncertainty Representation

**What a 0.6 means:** `combined_score` is not a rounded "verdict," it's a continuous estimate of how strongly the two signals, together, lean toward AI authorship. A 0.6 means: leans AI, but not strongly enough to say so with confidence — the system will report this as `uncertain`, not round it up to "AI."

**Calibration approach:** Neither signal is trained against a labeled ground-truth dataset, so "confidence" here is defined operationally rather than statistically: distance from 0.5 (how far the *combined* score is from a coin flip) tempered by whether the two independent signals actually agree. A score can be numerically close to 1.0 but still get demoted to `uncertain` if the two signals contradict each other — see the override rule below. This is tested in M4 by feeding known-AI text, known-human text, and deliberately-mixed-signal text and confirming the scores/labels move in the expected direction (see `## AI Tool Plan`, M4 verification).

**Thresholds:**
```
if disagreement > 0.35:
    classification = "uncertain"          # signals contradict — don't trust either
elif combined_score >= 0.70:
    classification = "ai"                 # high-confidence AI
elif combined_score <= 0.30:
    classification = "human"              # high-confidence human
else:
    classification = "uncertain"          # combined score itself is too close to 0.5
```
The `0.30`–`0.70` band is intentionally wide: it's the system's admission that mid-range scores are genuinely ambiguous, not a rounding zone. The disagreement override exists so that two signals landing on the same combined number for different (contradictory) reasons doesn't get treated the same as two signals genuinely agreeing — e.g., `llm_score=0.95, stylometric_score=0.55` averages to `0.83` (would read "high-confidence AI"), but a `0.40` disagreement between two supposedly independent signals means they don't actually agree, so it's forced to `uncertain` instead.

## 3. Transparency Label Design

Exact label text per variant (`{pct}` = `round(combined_score * 100)` for AI-leaning, `round((1-combined_score) * 100)` for human-leaning, so the percentage always reads as "confidence in the stated direction"):

| Variant | Exact label text |
|---|---|
| High-confidence AI | `"This content is very likely AI-generated. Our detection system found strong signals of AI authorship (confidence: {pct}%)."` |
| High-confidence human | `"This content is very likely written by a human. Our detection system found strong signals of human authorship (confidence: {pct}%)."` |
| Uncertain | `"We're not confident how this content was created — it shows a mix of AI and human writing signals (confidence: {pct}%). Treat the authorship as unverified."` |

All three are plain-language, state the result first, and always surface the numeric confidence so a non-technical reader can see *how sure* the system is, not just what it decided.

## 4. Appeals Workflow

- **Who can appeal:** Any caller with a valid `submission_id` (this project has no auth layer, so the endpoint doesn't restrict to the original `author_id` — it logs whatever `author_id`/contact info is provided with the appeal for the audit trail).
- **What they provide:** `submission_id` (required, must exist), `reason` (required free text, minimum length enforced so empty/placeholder appeals aren't logged as real ones).
- **What the system does on receipt:**
  1. Look up the submission by ID (404 if it doesn't exist).
  2. Append an appeal record to that submission (`reason`, timestamp, appeal count).
  3. Flip the submission's `status` from `finalized` to `under_review` (idempotent — a second appeal on the same submission keeps it `under_review` and is logged as its own entry, it doesn't reset or duplicate state).
  4. Write an audit log entry with `event_type: "appeal"`, linked to the submission's original decision entry by `submission_id`.
  5. **No automated re-classification** — the original `classification`/`confidence`/`label` are left untouched; a human reviewer makes the final call.
- **What a human reviewer sees:** Filtering the audit log (`GET /log`) by `status == "under_review"` or `event_type == "appeal"` surfaces, per case: the original text, original signals/confidence/label, the appeal reason and timestamp, and current status — everything needed to re-judge the case without re-running detection.

## 5. Anticipated Edge Cases

1. **Repetitive, simple-vocabulary poetry** (e.g., a villanelle, a nursery-rhyme-style poem, or anaphora-heavy free verse) will show low type-token ratio and low sentence-length variance — exactly the structural uniformity our stylometric signal treats as "AI-typical" — even though the repetition is a deliberate, skilled human artistic choice. A human poet writing in this style is at elevated risk of a false "AI" push from Signal 2.
2. **Very short submissions** (a haiku, a two-paragraph flash-fiction excerpt) don't give the stylometric analyzer enough sentences to compute meaningful variance or TTR — the resulting score is closer to noise than a real signal. The system doesn't currently detect "insufficient sample size" as its own condition, so short-form writers will land in `uncertain` more often, but *because the measurement is unreliable*, not because their writing is actually ambiguous. Worth flagging to users as a distinct caveat in a future iteration.
3. **Careful, formal ESL (non-native English) writing** tends to read as smoother/more "textbook" than native colloquial writing, which is exactly the pattern the LLM signal associates with AI generation — a genuine risk of systematically mis-flagging non-native English writers more often than native ones.

## Architecture

Submission flow: a request enters through the rate limiter, gets a `submission_id` and is stored, then runs through both signals independently (LLM semantic judgment, stylometric structural analysis), which are combined into one confidence score and mapped to a classification and exact label text, with the full decision written to the audit log before the response is returned. Appeal flow: a request looks up the existing submission, appends an appeal record and flips its status to `under_review` without touching the original decision, and logs the appeal linked to that same `submission_id` so the two records travel together in the audit log.

### Submission flow
```
Client
  │  POST /submit { text, author_id? }
  ▼
[Rate Limiter] ──reject if over quota──▶ 429 response
  │ ok
  ▼
[Content Store] ──assigns submission_id, stores raw text
  │ raw text
  ├─────────────────────────────┐
  ▼                             ▼
[Signal 1: LLM Classifier]   [Signal 2: Stylometric Analyzer]
  (Groq API call)               (pure Python feature extraction)
  │ score_llm, rationale        │ score_style, features
  └──────────────┬──────────────┘
                 ▼
      [Confidence Scorer]
      combined_score = 0.6*llm + 0.4*style
      disagreement   = |llm - style|
      classification = threshold(combined_score, disagreement)
                 │ combined_score, classification
                 ▼
      [Transparency Label Generator]
      maps (classification, combined_score) → exact label text
                 │ label text
                 ▼
      [Audit Log] ◀── appends {timestamp, submission_id, signals,
                                confidence, disagreement, classification, label}
                 │
                 ▼
      Response → Client
      { submission_id, classification, confidence, label, signals }
```

### Appeal flow
```
Client
  │  POST /appeal { submission_id, reason }
  ▼
[Content Store] ──lookup submission_id──▶ 404 if not found
  │ found: original decision record
  ▼
[Status Update] status: finalized → under_review
  │ submission_id, new status, reason
  ▼
[Audit Log] ◀── appends {timestamp, submission_id, event_type: "appeal",
                          reason, linked_to: original decision entry}
  │
  ▼
Response → Client
{ submission_id, status: "under_review", appeal_logged: true }
```

## API Surface (sketch)

**`POST /submit`** — `{ text, author_id? }` → `{ submission_id, classification, confidence, label, signals: { llm, stylometric }, status: "finalized" }` (rate-limited).

**`POST /appeal`** — `{ submission_id, reason }` → `{ submission_id, status: "under_review", appeal_logged: true }` (404 if unknown ID).

**`GET /log`** — `{ entries: [ { timestamp, submission_id, event_type, signals?, confidence?, classification?, label?, reason? }, ... ] }`.

**`GET /submissions/<id>`** *(internal helper, not separately required)* — current status + last decision, used to support appeal lookups.

## AI Tool Plan

**M3 — Submission endpoint + first signal**
- *Spec sections provided:* `## 1. Detection Signals` (Signal 1 only — output shape `{score, rationale}`) + `## Architecture` diagram (submission flow, left half up through Signal 1).
- *What I'll ask for:* a Flask app skeleton with a `/submit` route stub, and a standalone `classify_with_llm(text) -> {score, rationale}` function that calls Groq with a prompt matching the spec.
- *How I'll verify:* call `classify_with_llm` directly (not through the endpoint yet) on 3 hand-picked strings — an obviously AI-generated paragraph, an obviously human diary-style excerpt, and a borderline one — and confirm the AI text scores meaningfully higher than the human text before wiring it into `/submit`.

**M4 — Second signal + confidence scoring**
- *Spec sections provided:* `## 1. Detection Signals` (Signal 2 + the combination formula) + `## 2. Uncertainty Representation` (thresholds, disagreement override) + `## Architecture` diagram (full submission flow).
- *What I'll ask for:* a standalone `analyze_stylometry(text) -> {score, features}` function, and a `score_confidence(llm_score, style_score) -> {combined_score, disagreement, classification}` function implementing the weighted average + disagreement override + threshold mapping exactly as specified.
- *How I'll verify:* run the combiner on the same 3 texts from M3 plus 2 new ones, confirming clearly-AI text lands `>= 0.70`, clearly-human text lands `<= 0.30`, and — critically — construct an artificial case where `llm_score` and `style_score` disagree sharply (e.g., `0.95` vs `0.55`) to confirm the disagreement override actually forces `uncertain` rather than letting the weighted average win.

**M5 — Production layer (labels + appeals)**
- *Spec sections provided:* `## 3. Transparency Label Design` (all 3 exact label strings) + `## 4. Appeals Workflow` + `## Architecture` diagram (appeal flow).
- *What I'll ask for:* a `build_label(classification, combined_score) -> str` function returning the exact label text with the confidence percentage interpolated, and the `/appeal` endpoint implementing lookup → status update → audit log entry.
- *How I'll verify:* call `build_label` with one score from each threshold band and assert exact string equality against the three variants above (not just "looks right"); then submit a real appeal against a submission created in a prior test and confirm its status flips to `under_review` and `GET /log` shows both the original decision entry and the new appeal entry linked by the same `submission_id`.
