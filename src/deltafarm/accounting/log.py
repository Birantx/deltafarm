from __future__ import annotations
import json
import time
from pathlib import Path


def append_event(path: str | Path, event: dict) -> None:
    """Append one JSON event with a timestamp. Funding/fee logging from day one."""
    record = {"ts": time.time(), **event}
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record) + "\n")


def read_events(path: str | Path) -> list[dict]:
    """Read all JSON events from the log. Missing file ⇒ empty list; malformed
    lines are skipped (a half-written tail line never crashes the dashboard)."""
    p = Path(path)
    if not p.exists():
        return []
    out: list[dict] = []
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out
