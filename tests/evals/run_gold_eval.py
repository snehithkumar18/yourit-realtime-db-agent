"""Gold 30-question evaluator with per-pipeline-stage timing breakdown."""

from __future__ import annotations

import json
import urllib.request
from collections import defaultdict
from pathlib import Path

BASE_URL = "http://127.0.0.1:8001/api/chat/stream"
GOLD_PATH = Path(__file__).resolve().parent / "gold.json"


def main() -> None:
    items = json.loads(GOLD_PATH.read_text(encoding="utf-8"))
    passed = 0
    stage_totals: dict[str, list[float]] = defaultdict(list)
    failures: list[str] = []

    for item in items:
        qid_tag = item["id"]
        key = item["role"]
        q = item["question"]
        exp = item["expected"]
        req = urllib.request.Request(
            BASE_URL,
            data=json.dumps({"question": q}).encode(),
            headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
            method="POST",
        )
        ans = status = query_id = ""
        with urllib.request.urlopen(req, timeout=180) as resp:
            for raw in resp:
                line = raw.decode("utf-8", errors="replace").strip()
                if line.startswith("data:"):
                    try:
                        d = json.loads(line[5:].strip())
                        if "answer" in d:
                            status = d.get("status", "")
                            ans = d.get("answer", "")
                            query_id = d.get("query_id", "")
                    except Exception:
                        pass
        if query_id:
            try:
                treq = urllib.request.Request(
                    f"http://127.0.0.1:8001/api/audits/{query_id}/telemetry",
                    headers={"Authorization": f"Bearer {key}"},
                )
                events = json.loads(urllib.request.urlopen(treq, timeout=10).read()).get("events", [])
                for ev in events:
                    stage_totals[ev.get("stage", "other")].append(float(ev.get("duration_ms") or 0.0))
            except Exception:
                pass

        low = ans.lower()
        ok = any(v.lower() in low for v in exp["values"])
        if key == "demo-austin-manager-key" and "510,000" in low:
            ok = False
        if key == "demo-dallas-manager-key" and "450,000" in low:
            ok = False
        if ok:
            passed += 1
        else:
            failures.append(f"{qid_tag} ({key}): {q} -> status={status}, got={ans[:140]}")
        print(f"[{qid_tag}] {'PASS' if ok else 'FAIL'} | {status:11s} | {q}", flush=True)

    print(f"\nGOLD_SCORE: {passed}/{len(items)} ({100*passed/len(items):.1f}%)", flush=True)
    print("STAGE_TIMINGS_AVG_MS:", flush=True)
    for st, vals in sorted(stage_totals.items()):
        print(f"  - {st}: avg={sum(vals)/len(vals):.1f} ms (n={len(vals)})", flush=True)
    if failures:
        print("FAILURES:", flush=True)
        for f in failures:
            print("  *", f, flush=True)


if __name__ == "__main__":
    main()
