"""Provenance of a ScoringHero scoring file: which app version wrote it, and when.

The scoring file is `[records, events, meta]`; `meta` is the dict built here. Files
written before this was added have only `[records, events]`: their version is unknown
and cannot be recovered from the content (the file's modification time is the only
hint). `meta["history"]` grows by one entry per save, oldest first, so a scoring passed
through several versions keeps the whole chain; the top-level `version`/`saved` repeat
the last entry so a reader never has to dig.
"""

import json
from datetime import datetime
from functools import cache
from importlib.metadata import PackageNotFoundError, version as _pkg_version

FORMAT_VERSION = 1
HISTORY_LIMIT = 50  # keeps the file bounded; the oldest entries are dropped first


@cache
def app_version():
    """The running ScoringHero version as published (prerelease suffix included), or
    None when the package metadata is unavailable (a plain source checkout)."""
    try:
        return _pkg_version("scoringhero")
    except PackageNotFoundError:
        return None


def _now():
    return datetime.now().astimezone().replace(microsecond=0).isoformat()


def next_meta(previous=None):
    """Meta for a save over a file whose meta was `previous` (None or {} for a new file
    or one written before provenance existed)."""
    entry = {"version": app_version(), "saved": _now()}
    history = list((previous or {}).get("history", []))[-(HISTORY_LIMIT - 1):] + [entry]
    return {"format": FORMAT_VERSION, "app": "ScoringHero", **entry, "history": history}


def read_meta(path):
    """The meta of the scoring file at `path`, or {} if the file is missing, unreadable
    or has no meta. Never raises: provenance is never a reason to fail a save."""
    try:
        with open(path, "r") as file:
            data = json.load(file)
    except Exception:
        return {}
    if isinstance(data, list) and len(data) > 2 and isinstance(data[2], dict):
        return data[2]
    return {}


def describe(meta):
    """One line naming the version that last wrote the file, for a report header."""
    version = (meta or {}).get("version")
    if not version:
        return "Scored with ScoringHero (version not recorded in the scoring file)"
    saved = meta.get("saved", "")
    date = saved[:10] if saved else ""
    first = (meta.get("history") or [{}])[0].get("version")
    chain = f", first saved with v.{first}" if first and first != version else ""
    return f"Scored with ScoringHero v.{version}" + (f" on {date}" if date else "") + chain
