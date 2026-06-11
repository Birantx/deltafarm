import json
from deltafarm.accounting.log import append_event


def test_append_event_writes_jsonl(tmp_path):
    path = tmp_path / "events.jsonl"
    append_event(path, {"kind": "enter", "coin": "ETH", "fee_usd": 0.012})
    append_event(path, {"kind": "funding", "coin": "ETH", "usd": 0.003})
    lines = path.read_text().strip().splitlines()
    assert len(lines) == 2
    assert json.loads(lines[0])["kind"] == "enter"
    assert "ts" in json.loads(lines[0])      # timestamp auto-added
