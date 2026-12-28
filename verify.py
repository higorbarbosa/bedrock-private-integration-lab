"""Offline consistency checks for a completed run."""

import json, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent / "code"))
from adapter import parse

d = json.loads(Path(sys.argv[1] if len(sys.argv) > 1 else "sample.json").read_text())
events = {x["detail"]["id"]: x["detail"] for x in d["events"]}
assert len(events) == len(d["rows"]) == 30
assert set(events) == {r["id"] for r in d["rows"]}
assert all(
    r["delta"] == events[r["id"]]["posted"] - events[r["id"]]["expected"]
    for r in d["rows"]
)
assert parse(d["xml"])["id"] == d["events"][0]["detail"]["id"]
assert d["bad"]["status"] == 400
assert [d[k]["tcp"] for k in ("before", "blocked", "restored")] == [
    "OPEN",
    "TIMEOUT",
    "OPEN",
]
assert d["held"] == dict(visible=1, completed=29)
assert d["moved"]["Status"] == "COMPLETED"
assert len(d["rows"][0]["waits"]) == 2
print("PASS | XML, network, redrive and 30 unique reconciled IDs")
