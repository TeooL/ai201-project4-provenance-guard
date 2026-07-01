_LLM_WEIGHT = 0.7
_STYLE_WEIGHT = 0.3
_DISAGREEMENT_THRESHOLD = 0.35
_AI_THRESHOLD = 0.70
_HUMAN_THRESHOLD = 0.30


def score_confidence(llm_score, style_score):
    combined_score = _LLM_WEIGHT * llm_score + _STYLE_WEIGHT * style_score
    disagreement = abs(llm_score - style_score)

    if disagreement > _DISAGREEMENT_THRESHOLD:
        # Two independent signals pulling in different directions is itself
        # evidence of low confidence, regardless of where the average lands.
        classification = "uncertain"
    elif combined_score >= _AI_THRESHOLD:
        classification = "ai"
    elif combined_score <= _HUMAN_THRESHOLD:
        classification = "human"
    else:
        classification = "uncertain"

    return {
        "combined_score": round(combined_score, 3),
        "disagreement": round(disagreement, 3),
        "classification": classification,
    }
