from dotenv import load_dotenv

load_dotenv()

from flask import Flask, jsonify, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

from audit_log import append_entry, get_entries
from content_store import add_appeal, create_submission, get_submission, update_submission
from label import build_label
from llm_signal import classify_with_llm
from scoring import score_confidence
from stylometry_signal import analyze_stylometry

app = Flask(__name__)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=[],
    storage_uri="memory://",
)


@app.post("/submit")
@limiter.limit("10 per minute;100 per day")
def submit():
    data = request.get_json(silent=True) or {}
    text = data.get("text")
    creator_id = data.get("creator_id")

    if not text or not isinstance(text, str) or not text.strip():
        return jsonify({"error": "text is required"}), 400
    if not creator_id:
        return jsonify({"error": "creator_id is required"}), 400

    submission = create_submission(text=text, creator_id=creator_id)
    content_id = submission["content_id"]

    llm_result = classify_with_llm(text)
    style_result = analyze_stylometry(text)
    scoring_result = score_confidence(llm_result["score"], style_result["score"])

    attribution = scoring_result["classification"]
    confidence = scoring_result["combined_score"]
    label = build_label(attribution, confidence)
    signals = {"llm": llm_result, "stylometric": style_result}

    update_submission(
        content_id,
        attribution=attribution,
        confidence=confidence,
        label=label,
        signals=signals,
    )

    append_entry(
        {
            "content_id": content_id,
            "creator_id": creator_id,
            "event_type": "decision",
            "attribution": attribution,
            "confidence": confidence,
            "disagreement": scoring_result["disagreement"],
            "llm_score": llm_result["score"],
            "stylometric_score": style_result["score"],
            "status": "classified",
        }
    )

    return jsonify(
        {
            "content_id": content_id,
            "attribution": attribution,
            "confidence": confidence,
            "label": label,
            "signals": signals,
            "status": "classified",
        }
    )


@app.post("/appeal")
def appeal():
    data = request.get_json(silent=True) or {}
    content_id = data.get("content_id")
    creator_reasoning = data.get("creator_reasoning")

    if not content_id:
        return jsonify({"error": "content_id is required"}), 400
    if not creator_reasoning or not creator_reasoning.strip():
        return jsonify({"error": "creator_reasoning is required"}), 400

    submission = get_submission(content_id)
    if submission is None:
        return jsonify({"error": "content_id not found"}), 404

    add_appeal(content_id, creator_reasoning)

    append_entry(
        {
            "content_id": content_id,
            "event_type": "appeal",
            "status": "under_review",
            "appeal_reasoning": creator_reasoning,
            "original_attribution": submission["attribution"],
            "original_confidence": submission["confidence"],
        }
    )

    return jsonify(
        {
            "content_id": content_id,
            "status": "under_review",
            "appeal_received": True,
        }
    )


@app.get("/log")
def log():
    return jsonify({"entries": get_entries()})


if __name__ == "__main__":
    app.run(debug=True)
