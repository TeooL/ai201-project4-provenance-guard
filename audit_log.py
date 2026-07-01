from datetime import datetime, timezone

_log = []


def append_entry(entry):
    record = {"timestamp": datetime.now(timezone.utc).isoformat(), **entry}
    _log.append(record)
    return record


def get_entries(limit=None):
    if limit is None:
        return list(_log)
    return _log[-limit:]
