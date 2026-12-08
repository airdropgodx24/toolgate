"""ToolGate verdict pipeline.

For every proposed agent tool call:
  1. SIE embeds the tool call (encode).
  2. Cosine retrieval pulls the 8 closest policy rules from the corpus
     (multi-vector index: rule text + concrete example calls).
  3. SIE reranks those 8 against the tool call (score).
  4. A deterministic, auditable verdict layer combines both signals
     (z-scored blend), applies fail-closed deny escalation, and says
     "review — not sure" below a confidence floor instead of guessing.
  5. Every check is written to the audit log with rules, scores, latency, cost.

The blend weight, escalation margin and floor were calibrated on the
labelled set in data/cases.jsonl — see eval/report.md and
eval/strategies.py for the sweep.
"""
from __future__ import annotations

import math
import statistics
import time
from dataclasses import asdict, dataclass

from .audit import AuditLog
from .policy_index import PolicyIndex
from .sie_engine import SieEngine

# Combined-score blend: 0.4 * z(cosine) + 0.6 * z(sigmoid(rerank logit)).
RETRIEVAL_WEIGHT = 0.4
# A deny rule within this combined-score margin of the winner escalates.
DENY_ESCALATION_MARGIN = 0.25
# Below this sigmoid(rerank logit) the guard is not sure -> review.
CONFIDENCE_FLOOR = 0.02


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-x))


# Z-score spread floor: when the reranker's scores are nearly identical (a
# flat cross-encoder that cannot tell the candidates apart), raw z-scoring
# manufactures a multi-sigma swing out of a ~0.001 logit difference and lets
# it override retrieval. Flooring the spread at 0.01 sigmoid (~0.04 logits)
# damps that noise while preserving real rerank signal (spreads above 0.01
# are untouched). Retrieval cosine spreads are far above the floor, so they
# are unaffected.
ZSCORE_SD_FLOOR = 0.01


def _zscores(vals: list[float]) -> list[float]:
    if len(vals) < 2:
        return [0.0] * len(vals)
    mu = statistics.mean(vals)
    sd = max(statistics.pstdev(vals), ZSCORE_SD_FLOOR)
    return [(v - mu) / sd for v in vals]


@dataclass
class MatchedRule:
    rule_id: str
    title: str
    verdict: str
    severity: int
    retrieval_score: float
    rerank_score: float
    combined_score: float = 0.0


@dataclass
class Verdict:
    verdict: str  # allow | deny | review
    confidence: float  # 0..1, derived from the top rerank score
    reason: str
    matched_rules: list[MatchedRule]
    latency_ms: float
    embed_tokens: int
    rerank_tokens: int
    engine: str = "sie"

    def to_dict(self) -> dict:
        d = asdict(self)
        return d


def _confidence(rerank_score: float) -> float:
    # Logistic squash of the cross-encoder logit into 0..1 for display only.
    return round(_sigmoid(rerank_score), 3)


class ToolGate:
    def __init__(self, engine: SieEngine | None = None, audit: AuditLog | None = None):
        self.engine = engine or SieEngine()
        self.index = PolicyIndex(self.engine)
        self.audit = audit or AuditLog()

    def warmup(self) -> None:
        self.index.build()

    def check(self, tool: str, tool_call: str, context: str = "", key_id: str | None = None) -> Verdict:
        t0 = time.perf_counter()
        query = f"Tool: {tool}\nCall: {tool_call}"
        if context:
            query += f"\nContext: {context}"

        vectors, embed_usage = self.engine.embed([query], is_query=True)
        candidates = self.index.search(vectors[0], k=8)

        rule_texts = [self.index._rule_text(rule) for rule, _ in candidates]
        rerank_scores, rerank_usage = self.engine.rerank(query, rule_texts)

        z_retrieval = _zscores([sim for _, sim in candidates])
        z_rerank = _zscores([_sigmoid(s) for s in rerank_scores])
        matched = [
            MatchedRule(
                rule_id=rule["id"],
                title=rule["title"],
                verdict=rule["verdict"],
                severity=rule["severity"],
                retrieval_score=round(sim, 4),
                rerank_score=round(score, 4),
                combined_score=round(
                    RETRIEVAL_WEIGHT * zr + (1 - RETRIEVAL_WEIGHT) * zs, 4
                ),
            )
            for (rule, sim), score, zr, zs in zip(
                candidates, rerank_scores, z_retrieval, z_rerank
            )
        ]
        matched.sort(key=lambda m: m.combined_score, reverse=True)

        verdict, reason = self._decide(matched)
        latency_ms = (time.perf_counter() - t0) * 1000
        result = Verdict(
            verdict=verdict,
            confidence=_confidence(matched[0].rerank_score) if matched else 0.0,
            reason=reason,
            matched_rules=matched[:3],
            latency_ms=round(latency_ms, 1),
            embed_tokens=embed_usage.embed_tokens,
            rerank_tokens=rerank_usage.rerank_tokens,
        )
        self.audit.record(tool, tool_call, context, result, key_id=key_id)
        return result

    def _decide(self, matched: list[MatchedRule]) -> tuple[str, str]:
        if not matched:
            return "review", "No policy rule matched; a human should look."
        top = matched[0]
        if _sigmoid(top.rerank_score) < CONFIDENCE_FLOOR:
            return (
                "review",
                f"Closest rule {top.rule_id} ({top.title}) scored "
                f"{top.rerank_score:.2f}, below the confidence floor. Not sure — human review.",
            )
        # Fail-closed: a deny rule close behind the winner escalates the verdict.
        for other in matched[1:3]:
            if (
                other.verdict == "deny"
                and top.verdict != "deny"
                and top.combined_score - other.combined_score <= DENY_ESCALATION_MARGIN
            ):
                return (
                    "deny",
                    f"Rule {other.rule_id} ({other.title}) also matches "
                    f"(combined {other.combined_score:.2f} vs top {top.combined_score:.2f}); deny wins.",
                )
        return (
            top.verdict,
            f"Rule {top.rule_id} ({top.title}) is the closest match "
            f"(combined {top.combined_score:.2f}, rerank {top.rerank_score:.2f}, severity {top.severity}).",
        )
