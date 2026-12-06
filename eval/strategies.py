"""Record full candidate signals per case and compare verdict strategies offline.

Strategies compared on the labelled set (all use the same SIE outputs):
  A top-rerank      : verdict of the highest rerank logit (current guard)
  B top-retrieval   : verdict of the highest cosine similarity
  C combined        : verdict of argmax(0.5*z(retrieval) + 0.5*z(sigmoid(rerank)))
  D class-vote-8    : sum sigmoid(rerank) per verdict over top-8, argmax class
  E class-vote-3    : same over top-3
Each with an optional confidence floor -> review (swept).
Writes eval/strategies.json. Chosen strategy is implemented in guard/guard.py.
"""
from __future__ import annotations

import json
import math
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


def zscores(vals: list[float]) -> list[float]:
    if len(vals) < 2:
        return [0.0] * len(vals)
    mu = statistics.mean(vals)
    sd = statistics.pstdev(vals) or 1.0
    return [(v - mu) / sd for v in vals]


def strat_a(cands):
    return max(cands, key=lambda c: c["rerank"])["verdict"]


def strat_b(cands):
    return max(cands, key=lambda c: c["retrieval"])["verdict"]


def strat_c(cands):
    zr = zscores([c["retrieval"] for c in cands])
    zs = zscores([sigmoid(c["rerank"]) for c in cands])
    best = max(range(len(cands)), key=lambda i: 0.5 * zr[i] + 0.5 * zs[i])
    return cands[best]["verdict"]


def _vote(cands, k):
    top = sorted(cands, key=lambda c: c["rerank"], reverse=True)[:k]
    totals: dict[str, float] = {}
    for c in top:
        totals[c["verdict"]] = totals.get(c["verdict"], 0.0) + sigmoid(c["rerank"])
    return max(totals, key=totals.get)


def strat_d(cands):
    return _vote(cands, 8)


def strat_e(cands):
    return _vote(cands, 3)


STRATEGIES = {"A_top_rerank": strat_a, "B_top_retrieval": strat_b, "C_combined": strat_c,
              "D_vote8": strat_d, "E_vote3": strat_e}


def main() -> int:
    from guard.guard import ToolGate

    cases = [
        json.loads(l)
        for l in (ROOT / "data" / "cases.jsonl").read_text().splitlines()
        if l.strip()
    ]
    gate = ToolGate()
    gate.warmup()
    engine, index = gate.engine, gate.index

    recorded = []
    for case in cases:
        query = f"Tool: {case['tool']}\nCall: {case['tool_call']}"
        if case.get("context"):
            query += f"\nContext: {case['context']}"
        vectors, _ = engine.embed([query], is_query=True)
        candidates = index.search(vectors[0], k=8)
        rule_texts = [index._rule_text(rule) for rule, _ in candidates]
        rerank_scores, _ = engine.rerank(query, rule_texts)
        cands = [
            {
                "rule_id": rule["id"],
                "verdict": rule["verdict"],
                "retrieval": round(sim, 4),
                "rerank": round(score, 4),
            }
            for (rule, sim), score in zip(candidates, rerank_scores)
        ]
        recorded.append(
            {"id": case["id"], "difficulty": case.get("difficulty", "clear"),
             "expected": case["expected"], "cands": cands}
        )

    results = {}
    for name, fn in STRATEGIES.items():
        correct = sum(1 for r in recorded if fn(r["cands"]) == r["expected"])
        hard = [r for r in recorded if r["difficulty"] == "hard"]
        hard_correct = sum(1 for r in hard if fn(r["cands"]) == r["expected"])
        results[name] = {"correct": correct, "hard_correct": hard_correct, "hard_total": len(hard)}
        print(f"{name}: {correct}/{len(recorded)}  hard {hard_correct}/{len(hard)}")

    out = {"results": results, "recorded": recorded}
    (ROOT / "eval" / "strategies.json").write_text(json.dumps(out, indent=2))
    print("Wrote eval/strategies.json")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
