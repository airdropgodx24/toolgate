"""Policy corpus index: embeds every rule once with SIE, caches vectors on disk,
and answers cosine-similarity lookups for incoming tool calls."""
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

from .sie_engine import SieEngine, Usage

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
POLICIES_PATH = DATA_DIR / "policies.json"
CACHE_PATH = DATA_DIR / "policy_vectors.json"


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(y * y for y in b)) or 1.0
    return dot / (na * nb)


class PolicyIndex:
    def __init__(self, engine: SieEngine, policies_path: Path = POLICIES_PATH):
        self.engine = engine
        raw = json.loads(policies_path.read_text())
        self.rules: list[dict] = raw["rules"]
        # Multi-vector index: each rule gets one vector for its text plus one
        # per concrete example tool call. A rule's score is the max over its
        # vectors — terse shell commands match examples far better than prose.
        self._vectors: list[list[list[float]]] | None = None
        self.build_usage = Usage()

    def _rule_text(self, rule: dict) -> str:
        return f"{rule['title']}. {rule['rule']}"

    def _rule_texts(self, rule: dict) -> list[str]:
        return [self._rule_text(rule)] + list(rule.get("examples", []))

    def _fingerprint(self) -> str:
        h = hashlib.sha256()
        h.update(self.engine.embed_model.encode())
        for rule in self.rules:
            for text in self._rule_texts(rule):
                h.update(text.encode())
        return h.hexdigest()

    def build(self) -> None:
        """Embed the corpus (or load the on-disk cache if it matches)."""
        fp = self._fingerprint()
        if CACHE_PATH.exists():
            cached = json.loads(CACHE_PATH.read_text())
            if cached.get("fingerprint") == fp and len(cached.get("vectors", [])) == len(self.rules):
                self._vectors = cached["vectors"]
                return
        flat: list[str] = []
        spans: list[int] = []
        for rule in self.rules:
            texts = self._rule_texts(rule)
            flat.extend(texts)
            spans.append(len(texts))
        vectors, usage = self.engine.embed(flat)
        grouped: list[list[list[float]]] = []
        pos = 0
        for span in spans:
            grouped.append(vectors[pos : pos + span])
            pos += span
        self._vectors = grouped
        self.build_usage = usage
        CACHE_PATH.write_text(json.dumps({"fingerprint": fp, "vectors": grouped}))

    def search(self, query_vector: list[float], k: int = 8) -> list[tuple[dict, float]]:
        if self._vectors is None:
            self.build()
        scored = [
            (rule, max(_cosine(query_vector, vec) for vec in vecs))
            for rule, vecs in zip(self.rules, self._vectors)
        ]
        scored.sort(key=lambda pair: pair[1], reverse=True)
        return scored[:k]
