import json
from deltafarm.accounting.log import append_event, read_events


def test_append_event_writes_jsonl(tmp_path):
    path = tmp_path / "events.jsonl"
    append_event(path, {"kind": "enter", "coin": "ETH", "fee_usd": 0.012})
    append_event(path, {"kind": "funding", "coin": "ETH", "usd": 0.003})
    lines = path.read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["kind"] == "enter"
    assert "ts" in json.loads(lines[0])      # timestamp auto-added


def test_read_missing_file_returns_empty(tmp_path):
    assert read_events(tmp_path / "nope.jsonl") == []


def test_append_then_read_roundtrip(tmp_path):
    p = tmp_path / "events.jsonl"
    append_event(p, {"kind": "enter", "coin": "HYPE"})
    append_event(p, {"kind": "flatten", "coin": "HYPE", "orders": 2})
    events = read_events(p)
    assert [e["kind"] for e in events] == ["enter", "flatten"]


def test_read_skips_malformed_tail_line(tmp_path):
    p = tmp_path / "events.jsonl"
    p.write_text('{"kind": "enter"}\n{"kind": "broke"\n', encoding="utf-8")
    events = read_events(p)
    assert [e["kind"] for e in events] == ["enter"]  # half-written line dropped
