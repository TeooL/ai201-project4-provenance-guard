import json
import os

from groq import Groq

_MODEL = os.environ.get("GROQ_MODEL", "llama-3.3-70b-versatile")

_SYSTEM_PROMPT = (
    "You are an expert at distinguishing AI-generated text from human-written text. "
    "Given a passage, assess how likely it is to be AI-generated based on semantic and "
    "stylistic coherence: genericness of phrasing, predictability of structure, presence "
    "or absence of idiosyncratic personal voice, specific sensory/personal detail, and "
    "natural imperfections. Respond ONLY with a JSON object of the form "
    '{"score": <float between 0 and 1>, "rationale": "<one sentence>"}. '
    "0 means certainly human-written, 1 means certainly AI-generated."
)


def classify_with_llm(text, client=None):
    client = client or Groq(api_key=os.environ["GROQ_API_KEY"])
    response = client.chat.completions.create(
        model=_MODEL,
        messages=[
            {"role": "system", "content": _SYSTEM_PROMPT},
            {"role": "user", "content": text},
        ],
        response_format={"type": "json_object"},
        temperature=0,
    )
    payload = json.loads(response.choices[0].message.content)
    score = max(0.0, min(1.0, float(payload["score"])))
    rationale = str(payload.get("rationale", ""))
    return {"score": score, "rationale": rationale}
