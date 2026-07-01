# Provenance Guard

A backend that classifies submitted text as likely AI-generated, likely human-written, or uncertain — scores its confidence, shows a plain-language transparency label, and lets creators appeal a classification. See [planning.md](planning.md) for the full design spec and architecture diagrams.

## Setup

```
pip install -r requirements.txt
echo "GROQ_API_KEY=your-key-here" > .env
python app.py
```

Runs on `http://localhost:5000`.

**Endpoints:**
- `POST /submit` — `{ "text": "...", "creator_id": "..." }` → classification + confidence + label
- `POST /appeal` — `{ "content_id": "...", "creator_reasoning": "..." }` → marks the submission `under_review`
- `GET /log` — returns the structured audit log

## Architecture Overview

A submission's path from input to transparency label, end to end (full diagram in [planning.md](planning.md#architecture)):

1. **`POST /submit`** hits the rate limiter (`flask-limiter`) first — a client over `10/minute` or `100/day` is rejected with `429` before any other code runs.
2. The request is assigned a `content_id` and the raw text is stored in-memory (`content_store.py`).
3. The same raw text is sent, independently, to **both** detection signals: `llm_signal.classify_with_llm()` (a Groq API call) and `stylometry_signal.analyze_stylometry()` (local, pure-Python feature extraction). Neither signal knows about the other's output.
4. `scoring.score_confidence()` combines the two `[0,1]` scores into one `combined_score` plus a `disagreement` value, and maps that onto a `classification` of `ai` / `human` / `uncertain` using the weighted-average + threshold + disagreement-override logic (see Confidence Scoring below).
5. `label.build_label()` turns `(classification, combined_score)` into the exact user-facing transparency-label text (see Transparency Label below).
6. Before responding, the full decision — both signal scores, the combined confidence, the disagreement value, the classification, and the `content_id` — is written to the structured audit log (`audit_log.py`).
7. The response returns `content_id`, `classification`, `confidence`, `label`, and the per-signal breakdown to the client.

A separate, shorter path handles appeals: `POST /appeal` looks up the submission by `content_id`, appends the creator's reasoning and flips `status` to `under_review` (`content_store.add_appeal()`), and logs the appeal — linked to the original decision by the same `content_id` — without re-running any of the steps above.

## Detection Signals

Two independent signals, each producing a score in `[0,1]` representing P(AI-generated):

**1. LLM-based classification (Groq, `llm_signal.py`)** — sends the text to an LLM and asks it to judge authorship holistically: genericness of phrasing, predictability of structure, presence of idiosyncratic personal voice, specific sensory/personal detail, natural imperfections. This captures *semantic and stylistic coherence* — the kind of judgment a well-read human would make.

**2. Stylometric heuristics (pure Python, `stylometry_signal.py`)** — computes four measurable statistics: sentence-length variance, clause-count variance (commas + coordinating conjunctions per sentence), type-token ratio (vocabulary diversity), and expressive-punctuation density (`!?;—…`). AI text tends to be structurally uniform; human writing tends to be structurally uneven. This captures *purely structural* properties, with zero regard for meaning.

**Why these two:** they fail independently. The LLM signal is a black box that can be fooled by polished/formal human writing; the stylometric signal is blind to meaning entirely and can be fooled by naturally consistent human writers. A text that fools one won't necessarily fool the other, so combining them is more informative than either alone — that was the explicit design goal from [planning.md](planning.md).

**If deploying this for real**, the first thing I'd change is calibrating both signals against an actual labeled dataset instead of hand-picked thresholds — right now "confidence" is an operational definition (agreement + distance from 0.5), not a statistically validated probability. I'd also add a minimum-length gate before trusting the stylometric signal at all, since testing showed it's close to noise below a few sentences.

## Confidence Scoring

```
combined_score = 0.7 * llm_score + 0.3 * stylometric_score
disagreement   = abs(llm_score - stylometric_score)

if disagreement > 0.35:      classification = "uncertain"   # signals contradict
elif combined_score >= 0.70: classification = "ai"
elif combined_score <= 0.30: classification = "human"
else:                        classification = "uncertain"   # too close to call
```

The LLM signal is weighted higher (0.7) because it evaluates meaning and is the stronger standalone predictor; the stylometric signal still pulls the score when the two disagree. The `disagreement` check exists so that two signals landing on a "confident-looking" average for contradictory reasons don't get treated the same as two signals that actually agree.

**Testing narrative:** I originally weighted the signals 0.6/0.4 per the initial design in planning.md. Running the four test cases below (plus my own hand-picked samples) showed the stylometric signal frequently lands near-neutral (0.45–0.60) on short paragraphs — it just doesn't have enough sentences to produce a meaningful variance/TTR reading. At 0.4 weight, that near-noise score was enough to dilute a confident LLM verdict: a clearly-human sample (`llm_score=0.2`) combined to `0.308`, just barely missing the human threshold and landing "uncertain" instead. Reweighting to 0.7/0.3 fixed that specific case without changing behavior on the clearly-AI or genuinely-ambiguous samples — this is empirical evidence the score isn't a constant and that recalibration based on real testing mattered.

**Two examples showing meaningfully different scores** (pulled directly from testing):

| Input (truncated) | llm_score | stylometric_score | combined confidence | classification |
|---|---|---|---|---|
| *"Artificial intelligence represents a transformative paradigm shift in modern society..."* | 0.90 | 0.567 | **0.80** | `ai` (high confidence) |
| *"I've been thinking a lot about remote work lately. There are genuine tradeoffs..."* | 0.40 | 0.49 | **0.427** | `uncertain` (low confidence, deliberately ambiguous — this is lightly-edited-sounding AI text) |

A 0.80 and a 0.427 produce different classifications and different label text (see below) — the score is not a binary flip at 0.5.

## Transparency Label

Exact text per variant (`{pct}` is computed at request time — see `label.py`):

| Variant | Exact label text |
|---|---|
| High-confidence AI | `"This content is very likely AI-generated. Our detection system found strong signals of AI authorship (confidence: {pct}%)."` |
| High-confidence human | `"This content is very likely written by a human. Our detection system found strong signals of human authorship (confidence: {pct}%)."` |
| Uncertain | `"We're not confident how this content was created — it shows a mix of AI and human writing signals (confidence: {pct}%). Treat the authorship as unverified."` |

All three lead with the plain-language result and always surface the numeric confidence, so a non-technical reader can see *how sure* the system is, not just what it decided. Verified reachable with three real submissions:

- `"This content is very likely AI-generated. Our detection system found strong signals of AI authorship (confidence: 80%)."`
- `"This content is very likely written by a human. Our detection system found strong signals of human authorship (confidence: 81%)."`
- `"We're not confident how this content was created — it shows a mix of AI and human writing signals (confidence: 43%). Treat the authorship as unverified."`

## Appeals Workflow

`POST /appeal` accepts `{ "content_id": "...", "creator_reasoning": "..." }`. On receipt it: looks up the submission (404 if unknown), appends an appeal record (`reasoning` + timestamp), flips `status` from `classified` to `under_review`, and logs the appeal in the audit log linked to the original decision by `content_id`. No automated re-classification — a human reviewer makes the final call. Verified end-to-end:

```
$ curl -s -X POST http://localhost:5000/appeal \
  -H "Content-Type: application/json" \
  -d '{"content_id": "b5babc5f-9a9c-4d9c-b5ad-3f9f6d41015b", "creator_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical."}'

{"appeal_received": true, "content_id": "b5babc5f-9a9c-4d9c-b5ad-3f9f6d41015b", "status": "under_review"}
```

The corresponding audit log entry (see below) shows `"status": "under_review"` and the `appeal_reasoning` field populated, next to the original `"event_type": "decision"` entry for the same `content_id`.

## Rate Limiting

`POST /submit` is limited to **10 requests per minute and 100 per day per client** (`flask-limiter`, in-memory store):

```python
@app.post("/submit")
@limiter.limit("10 per minute;100 per day")
def submit(): ...
```

**Reasoning:** a real creator submitting their own work — a poem, a story excerpt — does so a handful of times per sitting, not dozens of times a minute; 10/minute comfortably covers even someone submitting several drafts back-to-back while making a burst-scripted flood of requests impractical. 100/day is generous enough for a prolific creator or a small platform batch-checking a day's submissions, while still bounding the cost of the paid Groq API call behind every submission.

**Evidence** — 12 rapid requests against a fresh limiter window:
```
200
200
200
200
200
200
200
200
200
429
429
429
```
(9 succeeded before the limit tripped, rather than exactly 10, because a few `/submit` calls made earlier in the same test session fell inside the same 60-second fixed window — expected behavior of a fixed-window in-memory limiter, not a bug. The important evidence is that `429`s appear once the limit is exceeded.)

## Audit Log

`GET /log` returns every submission decision and appeal as a structured JSON entry. Sample (5 real entries from testing, includes a decision-then-appeal pair on the same `content_id`):

```json
{
  "entries": [
    {
      "content_id": "b5babc5f-9a9c-4d9c-b5ad-3f9f6d41015b",
      "creator_id": "tester-ai",
      "event_type": "decision",
      "attribution": "ai",
      "confidence": 0.8,
      "disagreement": 0.333,
      "llm_score": 0.9,
      "stylometric_score": 0.567,
      "status": "classified",
      "timestamp": "2026-07-01T04:13:26.644401+00:00"
    },
    {
      "content_id": "a2ddd805-b7cd-45d9-9ffa-76e31ef55af4",
      "creator_id": "tester-uncertain",
      "event_type": "decision",
      "attribution": "uncertain",
      "confidence": 0.427,
      "disagreement": 0.09,
      "llm_score": 0.4,
      "stylometric_score": 0.49,
      "status": "classified",
      "timestamp": "2026-07-01T04:13:27.759641+00:00"
    },
    {
      "content_id": "f3fceeca-5c01-479f-bcb5-4e691d9e220a",
      "creator_id": "tester-human-2",
      "event_type": "decision",
      "attribution": "human",
      "confidence": 0.192,
      "disagreement": 0.308,
      "llm_score": 0.1,
      "stylometric_score": 0.408,
      "status": "classified",
      "timestamp": "2026-07-01T04:14:29.921097+00:00"
    },
    {
      "content_id": "b5babc5f-9a9c-4d9c-b5ad-3f9f6d41015b",
      "event_type": "appeal",
      "appeal_reasoning": "I wrote this myself from personal experience. I am a non-native English speaker and my writing style may appear more formal than typical.",
      "original_attribution": "ai",
      "original_confidence": 0.8,
      "status": "under_review",
      "timestamp": "2026-07-01T04:14:37.296608+00:00"
    }
  ]
}
```

Every decision entry captures `content_id`, `attribution`, the combined `confidence`, both individual signal scores, and `disagreement`. Appeal entries share the same `content_id` as their original decision, so filtering the log by `content_id` reconstructs the full history of any submission.

## Known Limitations

1. **Repetitive, simple-vocabulary poetry gets pushed toward "AI" by the stylometric signal.** A villanelle, a nursery-rhyme-style poem, or anaphora-heavy free verse will show low sentence-length variance and low type-token ratio — exactly the structural uniformity `stylometry_signal.py` treats as AI-typical — even though the repetition is a deliberate human artistic choice. This is a direct consequence of the signal measuring *uniformity* as a proxy for AI-ness with no way to distinguish "uniform because generated" from "uniform because it's a poetic form."

2. **A confident human LLM verdict can still get overridden to "uncertain" by a merely-neutral stylometric score.** During testing, a text with `llm_score=0.1` (strongly human) and `stylometric_score=0.569` (near-neutral, not actually voting AI — just uninformative on a short sample) produced `disagreement=0.469`, which exceeds the 0.35 override threshold and forced the classification to `uncertain` instead of `human`, even though the combined score (0.24) sat well inside the human band. This happens because `disagreement = |llm - style|` can't distinguish "the two signals genuinely contradict" from "one signal simply has no opinion" — both look the same as a raw numeric gap. It's a real, reproducible gap in the current design, disclosed here rather than patched, since fixing it properly would mean redefining what "disagreement" means for a signal that's frequently uninformative on short text, not just tweaking a threshold.

## Spec Reflection

**Where the spec helped:** writing out the exact confidence-scoring formula and thresholds in `planning.md` *before* touching code made Milestone 4 verification concrete instead of vibes-based — I could literally check whether `score_confidence()`'s output matched the documented thresholds, and that check is what surfaced the 0.6/0.4-weight miscalibration described above. Without a written formula to check against, "the scores look reasonable" would have been the only bar, and I likely wouldn't have caught the clearly-human sample landing in "uncertain."

**Where implementation diverged from the spec:** the signal weighting changed from the planned 0.6 (LLM) / 0.4 (stylometric) to 0.7/0.3, and the plan itself was updated after the fact to match — a divergence driven by empirical testing on real inputs rather than a flaw in the original reasoning. The original 0.6/0.4 split assumed the stylometric signal would meaningfully anchor the score even when it disagreed with the LLM; testing on short paragraphs showed it's often just noise near 0.5, so giving it 40% weight let noise dilute a confident LLM read more than intended.

## AI Usage

This project was built by directing an AI coding assistant (Claude Code) through each milestone, generating code from the `planning.md` spec sections rather than writing everything from scratch. Two specific instances:

1. **Milestone 3 — LLM signal + Flask skeleton.** I gave the AI the "Detection Signals" spec section (output shape `{score, rationale}`) and asked it to generate `llm_signal.py` and a `/submit` route stub. It produced a Groq-based classifier using `response_format={"type": "json_object"}` for structured output — I reviewed and kept this largely as-is, but verified it independently first (called `classify_with_llm()` directly on 3 hand-picked texts before wiring it into the endpoint) rather than trusting the generated code on the strength of "it looks right."

2. **Milestone 4 — confidence scoring.** I gave the AI the "Uncertainty Representation" section (weights, thresholds, disagreement override) and asked it to implement `score_confidence()` exactly as specified. The generated function matched the spec's formula correctly, but running the four provided test inputs through it revealed the weighting itself was miscalibrated (see Confidence Scoring above) — I directed a specific fix (0.6/0.4 → 0.7/0.3), re-ran the verification, and updated `planning.md` to document why, rather than accepting the first working version as final.

## Portfolio Walkthrough

*(recorded separately — see submission)*
