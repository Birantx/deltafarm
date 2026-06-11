from __future__ import annotations
import json
import time
from pathlib import Path


def append_event(path: str | Path, event: dict) -> None:
    """Append one JSON event with a timestamp. Funding/fee logging from day one."""
    record = {"ts": time.time(), **event}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")
