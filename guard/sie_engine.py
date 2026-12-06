"""SIE (Superlinked Inference Engine) wrapper for ToolGate.

Two ways to run, both sanctioned by the Infer-a-thon brief:
  1. Self-hosted open-source SIE server (default):  pip install "sie-server[local]"
     then `sie-server serve` on http://localhost:8080. No account, no key.
  2. SIE Serverless: set SIE_API_KEY (from console.superlinked.com) and the
     SDK talks to https://api.superlinked.com.

SIE does the bulk inference work for ToolGate:
  - encode  -> dense embeddings of the policy corpus + every proposed tool call
  - score   -> cross-encoder reranking of candidate rules against the tool call
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field

# Models chosen by benchmark sweep (see eval/report.md): e5-base embeddings
# + bge reranker beat the MiniLM pair by ~14 points on the labelled set.
# On Serverless these ids also work; BAAI/bge-m3 is the production upgrade.
EMBED_MODEL = os.environ.get("TOOLGATE_EMBED_MODEL", "intfloat/e5-base-v2")
RERANK_MODEL = os.environ.get("TOOLGATE_RERANK_MODEL", "BAAI/bge-reranker-base")
SIE_BASE_URL = os.environ.get("SIE_BASE_URL", "http://localhost:8080")


@dataclass
class Usage:
    embed_tokens: int = 0
    rerank_tokens: int = 0
    embed_calls: int = 0
    rerank_calls: int = 0
    latency_ms: float = 0.0


@dataclass
class SieEngine:
    """Thin, honest wrapper: every number it reports comes from a real call."""

    base_url: str = SIE_BASE_URL
    api_key: str | None = field(default_factory=lambda: os.environ.get("SIE_API_KEY"))
    embed_model: str = EMBED_MODEL
    rerank_model: str = RERANK_MODEL
    _client: object = None

    def client(self):
        if self._client is None:
            from sie_sdk import SIEClient

            if self.api_key:
                # Serverless: SDK reads the key and targets api.superlinked.com
                self._client = SIEClient(api_key=self.api_key)
                self.mode = "serverless"
            else:
                self._client = SIEClient(self.base_url)
                self.mode = "self-hosted"
        return self._client

    @property
    def mode_label(self) -> str:
        return getattr(self, "mode", "serverless" if self.api_key else "self-hosted")

    def embed(self, texts: list[str], is_query: bool = False) -> tuple[list[list[float]], Usage]:
        from sie_sdk.types import Item

        usage = Usage()
        t0 = time.perf_counter()
        client = self.client()
        items = [Item(text=t) for t in texts]
        try:
            result = client.encode(
                self.embed_model, items, output_types=["dense"], is_query=is_query
            )
        except TypeError:
            # Older SDK signature without output_types/is_query kwargs
            result = client.encode(self.embed_model, items)
        usage.latency_ms = (time.perf_counter() - t0) * 1000
        usage.embed_calls = 1
        vectors = _extract_vectors(result, len(texts))
        usage.embed_tokens = _extract_tokens(result) or sum(len(t.split()) for t in texts)
        return vectors, usage

    def rerank(self, query: str, docs: list[str]) -> tuple[list[float], Usage]:
        from sie_sdk.types import Item

        usage = Usage()
        t0 = time.perf_counter()
        client = self.client()
        result = client.score(
            self.rerank_model, Item(text=query), [Item(text=d) for d in docs]
        )
        usage.latency_ms = (time.perf_counter() - t0) * 1000
        usage.rerank_calls = 1
        scores = _extract_scores(result, len(docs))
        usage.rerank_tokens = _extract_tokens(result) or (
            len(query.split()) * len(docs) + sum(len(d.split()) for d in docs)
        )
        return scores, usage


def _extract_vectors(result, n: int) -> list[list[float]]:
    """Normalise the SDK's encode return shape into a list of float lists."""
    # Shapes seen across SDK versions:
    #  - dict with "dense" (single item) or list of dicts with "dense"
    #  - object with .dense / .embeddings attributes
    if isinstance(result, dict):
        if "dense" in result:
            return [_to_list(result["dense"])]
        for key in ("embeddings", "data", "items", "results"):
            if key in result:
                return _extract_vectors(result[key], n)
    if isinstance(result, (list, tuple)):
        out = []
        for entry in result:
            if isinstance(entry, dict) and "dense" in entry:
                out.append(_to_list(entry["dense"]))
            elif hasattr(entry, "dense"):
                out.append(_to_list(entry.dense))
            else:
                out.append(_to_list(entry))
        return out
    for attr in ("dense", "embeddings", "data"):
        if hasattr(result, attr):
            return _extract_vectors(getattr(result, attr), n)
    raise TypeError(f"Unrecognised SIE encode result shape: {type(result)!r}")


def _extract_scores(result, n: int) -> list[float]:
    """Normalise the SDK's score return shape into scores in input order."""
    entries = None
    if isinstance(result, dict):
        entries = result.get("scores") or result.get("data") or result.get("results")
    elif hasattr(result, "scores"):
        entries = result.scores
    elif isinstance(result, (list, tuple)):
        entries = result
    if entries is None:
        raise TypeError(f"Unrecognised SIE score result shape: {type(result)!r}")
    scores = [0.0] * n
    for i, entry in enumerate(entries):
        if isinstance(entry, dict):
            idx = entry.get("item_id", entry.get("itemId", i))
            if isinstance(idx, str) and idx.startswith("item-"):
                idx = int(idx.split("-", 1)[1])
            scores[int(idx)] = float(entry.get("score", 0.0))
        elif hasattr(entry, "score"):
            idx = getattr(entry, "item_id", i)
            if isinstance(idx, str) and idx.startswith("item-"):
                idx = int(idx.split("-", 1)[1])
            scores[int(idx)] = float(entry.score)
        else:
            scores[i] = float(entry)
    return scores


def _extract_tokens(result) -> int:
    usage = None
    if isinstance(result, dict):
        usage = result.get("usage")
    elif hasattr(result, "usage"):
        usage = result.usage
    if usage is None:
        return 0
    if isinstance(usage, dict):
        return int(usage.get("input_tokens", usage.get("total_tokens", 0)) or 0)
    return int(getattr(usage, "input_tokens", getattr(usage, "total_tokens", 0)) or 0)


def _to_list(vec) -> list[float]:
    if hasattr(vec, "tolist"):
        return [float(x) for x in vec.tolist()]
    return [float(x) for x in vec]
