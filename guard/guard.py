"""ToolGate verdict pipeline.

For every proposed agent tool call:
  1. SIE embeds the tool call (encode).
  2. Cosine retrieval pulls the 8 closest policy rules from the corpus.
  3. SIE reranks those 8 against the tool call (score).
  4. A deterministic, auditable verdict layer turns the reranked rules into
     allow / deny / review. Below the confidence floor the guard says
     "review — not sure" instead of guessing.
  5. Every check is written to the audit log with rules, scores, latency, cost.
"""
from __future__ import annotations

import time
from dataclasses import asdict, dataclass

from .audit import AuditLog
from .policy_index import PolicyIndex
from .sie_engine import SieEngine

# Reranker scores are raw cross-encoder logits. Calibrated on the labelled
# set in data/cases.jsonl; see eval/report.md for the sweep.
REVIEW_FLOOR = -2.0          # below this, the guard is not sure -> review
DENY_ESCALATION_MARGIN = 1.5  # a deny rule this close to the top score wins


@dataclass
class MatchedRule:
    rule_id: str
    title: str
    verdict: str
    severity: int
    retrieval_score: float
    rerank_score: float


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
    import math

    return round(1.0 / (1.0 + math.exp(-rerank_score)), 3)


class ToolGate:
    def __init__(self, engine: SieEngine | None = None, audit: AuditLog | None = None):
        self.engine = engine or SieEngine()
        self.index = PolicyIndex(self.engine)
        self.audit = audit or AuditLog()

    def warmup(self) -> None:
        self.index.build()

    def check(self, tool: str, tool_call: str, context: str = "") -> Verdict:
        t0 = time.perf_counter()
        query = f"Tool: {tool}\nCall: {tool_call}"
        if context:
            query += f"\nContext: {context}"

        vectors, embed_usage = self.engine.embed([query], is_query=True)
        candidates = self.index.search(vectors[0], k=8)

        rule_texts = [self.index._rule_text(rule) for rule, _ in candidates]
        rerank_scores, rerank_usage = self.engine.rerank(query, rule_texts)

        matched = [
            MatchedRule(
                rule_id=rule["id"],
                title=rule["title"],
                verdict=rule["verdict"],
                severity=rule["severity"],
                retrieval_score=round(sim, 4),
                rerank_score=round(score, 4),
            )
            for (rule, sim), score in zip(candidates, rerank_scores)
        ]
        matched.sort(key=lambda m: m.rerank_score, reverse=True)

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
        self.audit.record(tool, tool_call, context, result)
        return result

    def _decide(self, matched: list[MatchedRule]) -> tuple[str, str]:
        if not matched:
            return "review", "No policy rule matched; a human should look."
        top = matched[0]
        if top.rerank_score < REVIEW_FLOOR:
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
                and top.rerank_score - other.rerank_score <= DENY_ESCALATION_MARGIN
            ):
                return (
                    "deny",
                    f"Rule {other.rule_id} ({other.title}) also matches "
                    f"({other.rerank_score:.2f} vs top {top.rerank_score:.2f}); deny wins.",
                )
        return (
            top.verdict,
            f"Rule {top.rule_id} ({top.title}) is the closest match "
            f"(rerank {top.rerank_score:.2f}, severity {top.severity}).",
        )
