import re

_EXPRESSIVE_PUNCTUATION = set("!?;—…")
_CONJUNCTIONS = {
    "and", "but", "or", "so", "because", "although", "though",
    "however", "therefore", "since", "while", "yet",
}


def _split_sentences(text):
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    return [s for s in sentences if s.strip()]


def _words(text):
    return re.findall(r"[a-z']+", text.lower())


def _variance(values):
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return sum((v - mean) ** 2 for v in values) / len(values)


def _normalize(value, scale):
    """Maps a non-negative raw value into (0, 1); larger `scale` = less sensitive."""
    return value / (value + scale)


def _clause_count(sentence):
    words = _words(sentence)
    commas = sentence.count(",")
    conjunctions = sum(1 for w in words if w in _CONJUNCTIONS)
    return 1 + commas + conjunctions


def analyze_stylometry(text):
    sentences = _split_sentences(text)
    words = _words(text)

    sentence_lengths = [len(_words(s)) for s in sentences] or [len(words)]
    clause_counts = [_clause_count(s) for s in sentences] or [1]

    sentence_len_variance = _variance(sentence_lengths)
    clause_count_variance = _variance(clause_counts)
    ttr = len(set(words)) / len(words) if words else 0.0
    expressive_marks = sum(1 for ch in text if ch in _EXPRESSIVE_PUNCTUATION)
    punct_density = expressive_marks / max(len(words), 1)

    features = {
        "sentence_len_variance": round(sentence_len_variance, 3),
        "clause_count_variance": round(clause_count_variance, 3),
        "type_token_ratio": round(ttr, 3),
        "expressive_punct_density": round(punct_density, 3),
    }

    # Each sub-score estimates P(AI-typical) in [0,1]. AI writing tends toward
    # uniform sentence/clause structure, more repetitive vocabulary, and
    # conventional (non-expressive) punctuation than human writing.
    uniformity_score = 1 - _normalize(sentence_len_variance, 20)
    clause_uniformity_score = 1 - _normalize(clause_count_variance, 2)
    vocab_score = 1 - ttr
    punct_score = 1 - _normalize(punct_density, 0.05)

    score = (uniformity_score + clause_uniformity_score + vocab_score + punct_score) / 4
    return {"score": round(max(0.0, min(1.0, score)), 3), "features": features}
