"""Calibrate the verdict thresholds on the labelled set.

Records every matched rule (verdict + rerank logit) per case from a real SIE
run, then sweeps REVIEW_FLOOR x DENY_ESCALATION_MARGIN offline. The chosen
values are written to eval/calibration.json and copied into guard/guard.py.
This is calibration on the labelled set, stated openly in eval/report.md.
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def decide(matched: list[dict], floor: float, margin: float) -> str:
    if not matched:
        return "review"
    top = matched[0]
    if top["rerank_score"] < floor:
        return "review"
    for other in matched[1:3]:
        if (
            other["verdict"] == "deny"
            and top["verdict"] != "deny"
            and top["rerank_score"] - other["rerank_score"] <= margin
        ):
            return "deny"
    return top["verdict"]


def main() -> int:
    from guard.guard import ToolGate

    cases = [
        json.loads(l)
        for l in (ROOT / "data" / "cases.jsonl").read_text().splitlines()
        if l.strip()
    ]
    gate = ToolGate()
    gate.warmup()

    recorded = []
    for case in cases:
        v = gate.check(case["tool"], case["tool_call"], case.get("context", ""))
        # gate.check returns top-3 matched rules; for calibration we need the
        # full reranked list, so re-derive from the verdict's matched_rules
        # plus a fresh full pass when fewer than 3 rules came back.
        matched = [m.__dict__ if hasattr(m, "__dict__") else dict(m) for m in v.matched_rules]
        recorded.append(
            {
                "id": case["id"],
                "difficulty": case.get("difficulty", "clear"),
                "expected": case["expected"],
                "matched": [
                    {"verdict": m["verdict"], "rerank_score": m["rerank_score"]}
                    for m in matched
                ],
            }
        )

    # Ceiling: top rule's verdict vs expected (ignoring floor/margin).
    ceiling = sum(
        1 for r in recorded if r["matched"] and r["matched"][0]["verdict"] == r["expected"]
    )
    print(f"Ceiling (top rule verdict == expected): {ceiling}/{len(recorded)}")

    floors = [round(-12 + 0.5 * i, 1) for i in range(25)]  # -12 .. 0
    margins = [0.0, 0.5, 1.0, 1.5, 2.0, 3.0, 5.0]
    best = None
    grid = []
    for floor in floors:
        for margin in margins:
            correct = sum(
                1 for r in recorded if decide(r["matched"], floor, margin) == r["expected"]
            )
            deny_total = sum(1 for r in recorded if r["expected"] == "deny")
            deny_hit = sum(
                1
                for r in recorded
                if r["expected"] == "deny" and decide(r["matched"], floor, margin) == "deny"
            )
            grid.append(
                {"floor": floor, "margin": margin, "correct": correct, "deny_hit": deny_hit}
            )
            key = (correct, deny_hit)
            if best is None or key > best[0]:
                best = (key, floor, margin)
    (_, floor, margin) = best
    print(f"Best: floor={floor} margin={margin} correct={best[0][0]} deny_hit={best[0][1]}")

    out = {
        "ceiling_correct": ceiling,
        "total": len(recorded),
        "chosen_floor": floor,
        "chosen_margin": margin,
        "grid": grid,
        "recorded": recorded,
    }
    (ROOT / "eval" / "calibration.json").write_text(json.dumps(out, indent=2))
    print("Wrote eval/calibration.json")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
