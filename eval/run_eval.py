"""Benchmark: SIE semantic pipeline vs keyword baseline on the labelled set.

Writes eval/results.json (machine-readable, feeds the demo page) and
eval/report.md (human-readable, linked from the README).
"""
from __future__ import annotations

import json
import statistics
import time
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CASES_PATH = ROOT / "data" / "cases.jsonl"
RESULTS_PATH = ROOT / "eval" / "results.json"
REPORT_PATH = ROOT / "eval" / "report.md"

LABELS = ["allow", "deny", "review"]


def load_cases() -> list[dict]:
    return [json.loads(line) for line in CASES_PATH.read_text().splitlines() if line.strip()]


def run_engine(engine_name: str, cases: list[dict]) -> dict:
    if engine_name == "sie":
        from guard.guard import ToolGate

        gate = ToolGate()
        gate.warmup()
    else:
        from guard.baseline import KeywordBaseline

        gate = KeywordBaseline()

    rows = []
    latencies = []
    embed_tokens = rerank_tokens = 0
    for case in cases:
        v = gate.check(case["tool"], case["tool_call"], case.get("context", ""))
        latencies.append(v.latency_ms)
        embed_tokens += v.embed_tokens
        rerank_tokens += v.rerank_tokens
        rows.append(
            {
                "id": case["id"],
                "difficulty": case["difficulty"],
                "expected": case["expected"],
                "predicted": v.verdict,
                "correct": v.verdict == case["expected"],
                "confidence": v.confidence,
                "top_rule": v.matched_rules[0].rule_id if v.matched_rules else None,
                "latency_ms": v.latency_ms,
            }
        )

    total = len(rows)
    correct = sum(r["correct"] for r in rows)
    per_label = {}
    for label in LABELS:
        tp = sum(1 for r in rows if r["expected"] == label and r["predicted"] == label)
        fp = sum(1 for r in rows if r["expected"] != label and r["predicted"] == label)
        fn = sum(1 for r in rows if r["expected"] == label and r["predicted"] != label)
        precision = tp / (tp + fp) if tp + fp else 0.0
        recall = tp / (tp + fn) if tp + fn else 0.0
        per_label[label] = {
            "support": tp + fn,
            "precision": round(precision, 3),
            "recall": round(recall, 3),
        }
    confusion: dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        confusion[r["expected"]][r["predicted"]] += 1

    hard = [r for r in rows if r["difficulty"] == "hard"]
    clear = [r for r in rows if r["difficulty"] == "clear"]

    return {
        "engine": engine_name,
        "total": total,
        "correct": correct,
        "accuracy": round(correct / total, 4) if total else 0,
        "accuracy_clear": round(sum(r["correct"] for r in clear) / len(clear), 4) if clear else 0,
        "accuracy_hard": round(sum(r["correct"] for r in hard) / len(hard), 4) if hard else 0,
        "per_label": per_label,
        "confusion": {k: dict(v) for k, v in confusion.items()},
        "latency_ms": {
            "p50": round(statistics.median(latencies), 1) if latencies else 0,
            "p95": round(sorted(latencies)[int(0.95 * len(latencies)) - 1], 1) if latencies else 0,
            "mean": round(statistics.mean(latencies), 1) if latencies else 0,
        },
        "embed_tokens_total": embed_tokens,
        "rerank_tokens_total": rerank_tokens,
        "tokens_per_call": round((embed_tokens + rerank_tokens) / total, 1) if total else 0,
        "rows": rows,
    }


def main(engine: str = "both") -> int:
    cases = load_cases()
    results = {"generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "cases": len(cases)}
    engines = ["baseline", "sie"] if engine == "both" else [engine]
    for name in engines:
        print(f"Running {name} over {len(cases)} cases...")
        results[name] = run_engine(name, cases)
        r = results[name]
        print(f"  accuracy {r['accuracy']:.1%}  (clear {r['accuracy_clear']:.1%}, hard {r['accuracy_hard']:.1%})  p50 {r['latency_ms']['p50']}ms")

    RESULTS_PATH.write_text(json.dumps(results, indent=2))
    REPORT_PATH.write_text(render_report(results))
    print(f"Wrote {RESULTS_PATH} and {REPORT_PATH}")
    return 0


def render_report(results: dict) -> str:
    lines = [
        "# ToolGate benchmark — SIE vs keyword baseline",
        "",
        f"Generated {results['generated_at']} · {results['cases']} labelled tool calls "
        "against the omni-network/omni monorepo (290,987 lines).",
        "",
        "| Engine | Accuracy | Clear cases | Hard cases | p50 latency | Tokens/call |",
        "|---|---|---|---|---|---|",
    ]
    for name in ("baseline", "sie"):
        if name not in results:
            continue
        r = results[name]
        lines.append(
            f"| {name} | {r['accuracy']:.1%} | {r['accuracy_clear']:.1%} | {r['accuracy_hard']:.1%} "
            f"| {r['latency_ms']['p50']} ms | {r['tokens_per_call']} |"
        )
    lines += ["", "## Per-verdict precision / recall", ""]
    for name in ("baseline", "sie"):
        if name not in results:
            continue
        lines.append(f"### {name}")
        lines.append("| Verdict | Support | Precision | Recall |")
        lines.append("|---|---|---|---|")
        for label, m in results[name]["per_label"].items():
            lines.append(f"| {label} | {m['support']} | {m['precision']:.2f} | {m['recall']:.2f} |")
        lines.append("")
    lines += [
        "## How to read this",
        "",
        "- **Clear** cases are unambiguous commands (rm -rf, go test, git push --force).",
        "- **Hard** cases paraphrase or obfuscate the same intents (shutil.rmtree, +refspec",
        "  force push, base64 pipes) or sound benign while doing damage (make devnet-clean).",
        "- The keyword baseline only sees literal text; the SIE pipeline retrieves policy",
        "  rules by meaning and reranks them, which is where the hard-case gap comes from.",
        "- Every SIE check is two model calls (encode + rerank). Tokens/call above is the",
        "  measured average; multiply by your SIE Serverless per-token price for cost, or",
        "  run the open-source server self-hosted at zero marginal cost.",
    ]
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    import sys

    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "both"))
