HIGH_CONFIDENCE_AI = (
    "This content is very likely AI-generated. Our detection system found "
    "strong signals of AI authorship (confidence: {pct}%)."
)
HIGH_CONFIDENCE_HUMAN = (
    "This content is very likely written by a human. Our detection system "
    "found strong signals of human authorship (confidence: {pct}%)."
)
UNCERTAIN = (
    "We're not confident how this content was created — it shows a mix of "
    "AI and human writing signals (confidence: {pct}%). Treat the authorship "
    "as unverified."
)


def build_label(classification, combined_score):
    if classification == "ai":
        return HIGH_CONFIDENCE_AI.format(pct=round(combined_score * 100))
    if classification == "human":
        return HIGH_CONFIDENCE_HUMAN.format(pct=round((1 - combined_score) * 100))
    return UNCERTAIN.format(pct=round(combined_score * 100))
