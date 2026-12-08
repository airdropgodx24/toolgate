"""Append-only audit log. Every guard decision lands here as one JSON line:
what was proposed, what the guard decided, which rules matched, and what it cost.
This is the auditable trail the brief asks for."""
from __future__ import annotations

import json
import time
from pathlib import Path

DEFAULT_LOG = Path(__file__).resolve().parent.parent / "data" / "audit.jsonl"


class AuditLog:
    def __init__(self, path: Path = DEFAULT_LOG):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def record(self, tool: str, tool_call: str, context: str, verdict, key_id: str | None = None) -> None:
        entry = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "tool": tool,
            "tool_call": tool_call,
            "context": context,
            "verdict": verdict.verdict,
            "confidence": verdict.confidence,
            "reason": verdict.reason,
            "matched_rules": [
                {
                    "rule_id": m.rule_id,
                    "title": m.title,
                    "verdict": m.verdict,
                    "severity": m.severity,
                    "retrieval_score": m.retrieval_score,
                    "rerank_score": m.rerank_score,
                }
                for m in verdict.matched_rules
            ],
            "latency_ms": verdict.latency_ms,
            "embed_tokens": verdict.embed_tokens,
            "rerank_tokens": verdict.rerank_tokens,
            "engine": verdict.engine,
        }
        if key_id is not None:
            # The key's id only — never the key itself.
            entry["key_id"] = key_id
        with self.path.open("a") as fh:
            fh.write(json.dumps(entry) + "\n")

    def tail(self, n: int = 20) -> list[dict]:
        if not self.path.exists():
            return []
        lines = self.path.read_text().strip().splitlines()
        return [json.loads(line) for line in lines[-n:]]
