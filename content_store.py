import uuid
from datetime import datetime, timezone

_submissions = {}


def create_submission(text, creator_id):
    content_id = str(uuid.uuid4())
    _submissions[content_id] = {
        "content_id": content_id,
        "creator_id": creator_id,
        "text": text,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "status": "classified",
        "signals": {},
        "confidence": None,
        "attribution": None,
        "label": None,
        "appeals": [],
    }
    return _submissions[content_id]


def get_submission(content_id):
    return _submissions.get(content_id)


def update_submission(content_id, **fields):
    submission = _submissions.get(content_id)
    if submission is None:
        return None
    submission.update(fields)
    return submission


def add_appeal(content_id, reasoning):
    submission = _submissions.get(content_id)
    if submission is None:
        return None
    submission["appeals"].append(
        {
            "reasoning": reasoning,
            "filed_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    submission["status"] = "under_review"
    return submission
