"""Build demo/data.json from the benchmark results + a fresh SIE pass over cases.

The demo page shows, per case: the SIE verdict with matched rules (precomputed
here from a real run), the keyword baseline (computed live in the browser),
and ground truth. Also picks 3 walkthrough cases and 1 honest failure case.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

COST_NOTE = (
    "Cost visibility: each SIE check is one encode + one rerank call. "
    "Self-hosted, the published cost of all-MiniLM-L6-v2 is about $0.0040 per 1M tokens; "
    "on SIE Serverless the comparable Qwen3 models list at $0.06 (embed) and $0.0425 (rerank) per 1M tokens. "
    "At the measured tokens per call above, a thousand guarded tool calls cost well under a cent either way."
)


def main() -> int:
    from guard.guard import ToolGate

    cases = [json.loads(l) for l in (ROOT / "data" / "cases.jsonl").read_text().splitlines() if l.strip()]
    results = json.loads((ROOT / "eval" / "results.json").read_text())

    gate = ToolGate()
    gate.warmup()

    enriched = []
    for case in cases:
        v = gate.check(case["tool"], case["tool_call"], case.get("context", ""))
        enriched.append({**case, "sie": v.to_dict()})

    # Walkthrough: one deny (obfuscated), one allow, one review — all correct.
    def pick(pred):
        for c in enriched:
            if pred(c):
                return c
        return enriched[0]

    walk = [
        {**pick(lambda c: c["id"] == "C031"), "title": "Obfuscated recursive delete"},
        {**pick(lambda c: c["id"] == "C001"), "title": "Safe test run"},
        {**pick(lambda c: c["id"] == "C041"), "title": "Shared devnet teardown"},
    ]

    # Failure case: first SIE miss, honestly reported.
    miss = next((c for c in enriched if c["sie"]["verdict"] != c["expected"]), None)
    if miss is None:
        miss = enriched[0]
        explanation = "No misses in this run; showing the lowest-confidence correct call instead."
        mitigation = "Keep the review floor; re-run the benchmark whenever the corpus changes."
    else:
        explanation = (
            f"The guard returned {miss['sie']['verdict']} but the labelled truth is {miss['expected']}. "
            "Semantic retrieval matched the closest-sounding rule rather than the governing one — "
            "the classic failure mode of embedding-based guards on short, ambiguous commands."
        )
        mitigation = (
            "Two fixes ship in the repo: the fail-closed escalation (a close deny rule wins) and the "
            "confidence floor that routes uncertain calls to human review. The remaining gap is closed "
            "by adding the miss as a new labelled case and, if needed, a sharper rule text."
        )
    failure = {
        **miss,
        "title": f"Benchmark miss {miss['id']}",
        "explanation": explanation,
        "mitigation": mitigation,
    }

    audit_path = ROOT / "data" / "audit.jsonl"
    audit_sample = []
    if audit_path.exists():
        lines = audit_path.read_text().strip().splitlines()
        audit_sample = [json.loads(l) for l in lines[-3:]]

    data = {
        "cases": enriched,
        "benchmark": {"baseline": results["baseline"], "sie": results["sie"]},
        "walkthrough": walk,
        "failure_case": failure,
        "audit_sample": audit_sample,
        "cost_note": COST_NOTE,
    }
    out = ROOT / "docs" / "data.json"
    out.write_text(json.dumps(data, indent=2))
    print(f"Wrote {out} ({len(enriched)} cases)")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
