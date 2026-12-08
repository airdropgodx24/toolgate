"""ToolGate API keys: server-side generation, hashed storage, per-key limits.

Design (zero new dependencies, stdlib only):
  - Keys are generated server-side with ``secrets`` and shown ONCE at creation.
    Only the SHA-256 hash is ever stored, in ``data/api_keys.json`` — that file
    is gitignored and must never be committed. The plaintext key never appears
    in logs, the audit trail, or the repo.
  - Verification is a constant-time comparison of hashes (``hmac.compare_digest``).
  - Every request to ``POST /check`` must carry a key (``Authorization: Bearer``
    or ``X-API-Key``). ``/health`` stays open for load-balancer checks.
  - Rate limiting is a per-key token bucket (refilled continuously); monthly
    quotas are counted per UTC calendar month and reset automatically.
  - Plans match docs/pricing.html. ``rpm``/``monthly_quota`` can be overridden
    per key at creation time.

Usage:
  toolgate keys create --name acme --plan starter   # prints the key once
  toolgate keys list
  toolgate keys revoke <key id or prefix>
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_KEYS_PATH = Path(__file__).resolve().parent.parent / "data" / "api_keys.json"

# plan -> (requests per minute, checks per UTC month)
PLANS: dict[str, tuple[int, int]] = {
    "demo": (10, 100),
    "starter": (60, 10_000),
    "team": (300, 100_000),
}

KEY_PREFIX = "tg_live_"
DEMO_KEY_PREFIX = "tg_demo_"


def _now_month() -> str:
    return time.strftime("%Y-%m", time.gmtime())


def _hash_key(plaintext: str) -> str:
    return hashlib.sha256(plaintext.encode()).hexdigest()


def _new_key_id() -> str:
    return "key_" + secrets.token_hex(6)


@dataclass
class ApiKey:
    id: str
    name: str
    prefix: str  # first 12 chars of the plaintext key, for identification only
    key_hash: str
    plan: str
    rpm: int
    monthly_quota: int
    created_at: str
    last_seen_at: str | None = None
    requests_total: int = 0
    used_this_month: int = 0
    quota_month: str = field(default_factory=_now_month)
    revoked: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "ApiKey":
        return cls(**{k: d[k] for k in cls.__dataclass_fields__ if k in d})


class KeyStore:
    """JSON-backed key store. Writes are atomic (temp file + rename)."""

    def __init__(self, path: Path = DEFAULT_KEYS_PATH):
        self.path = Path(path)
        self.keys: list[ApiKey] = []
        self.load()

    def load(self) -> None:
        if not self.path.exists():
            self.keys = []
            return
        raw = json.loads(self.path.read_text())
        self.keys = [ApiKey.from_dict(d) for d in raw.get("keys", [])]

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"version": 1, "keys": [k.to_dict() for k in self.keys]}, indent=2))
        os.replace(tmp, self.path)

    def create(self, name: str, plan: str, rpm: int | None = None,
               monthly_quota: int | None = None, demo: bool = False) -> tuple[ApiKey, str]:
        if plan not in PLANS:
            raise ValueError(f"unknown plan {plan!r}; choose one of {sorted(PLANS)}")
        default_rpm, default_quota = PLANS[plan]
        plaintext = (DEMO_KEY_PREFIX if demo else KEY_PREFIX) + secrets.token_urlsafe(24)
        record = ApiKey(
            id=_new_key_id(),
            name=name,
            prefix=plaintext[:12],
            key_hash=_hash_key(plaintext),
            plan=plan,
            rpm=rpm if rpm is not None else default_rpm,
            monthly_quota=monthly_quota if monthly_quota is not None else default_quota,
            created_at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        )
        self.keys.append(record)
        self.save()
        return record, plaintext

    def verify(self, presented: str) -> ApiKey | None:
        """Return the matching active key, or None. Constant-time hash compare."""
        if not presented:
            return None
        digest = _hash_key(presented)
        for key in self.keys:
            if key.revoked:
                continue
            if hmac.compare_digest(digest, key.key_hash):
                return key
        return None

    def find(self, ident: str) -> ApiKey | None:
        """Find by id or by stored prefix (for list/revoke)."""
        for key in self.keys:
            if key.id == ident or key.prefix == ident or key.prefix.startswith(ident):
                return key
        return None

    def revoke(self, ident: str) -> ApiKey | None:
        key = self.find(ident)
        if key is None:
            return None
        key.revoked = True
        self.save()
        return key

    def active_keys(self) -> list[ApiKey]:
        return [k for k in self.keys if not k.revoked]


class RateLimiter:
    """Per-key token bucket. Capacity = rpm, refilled continuously.

    ``allow`` returns (allowed, remaining_tokens, retry_after_seconds).
    Monthly quotas are enforced separately in ``check_quota``.
    """

    def __init__(self):
        # key id -> [tokens (float), last refill timestamp (monotonic)]
        self._buckets: dict[str, list[float]] = {}

    def allow(self, key: ApiKey) -> tuple[bool, int, float]:
        now = time.monotonic()
        tokens, last = self._buckets.get(key.id, [float(key.rpm), now])
        refill = (now - last) * (key.rpm / 60.0)
        tokens = min(float(key.rpm), tokens + refill)
        if tokens >= 1.0:
            tokens -= 1.0
            self._buckets[key.id] = [tokens, now]
            return True, int(tokens), 0.0
        retry_after = (1.0 - tokens) / (key.rpm / 60.0)
        self._buckets[key.id] = [tokens, now]
        return False, 0, round(retry_after, 1)

    def check_quota(self, key: ApiKey) -> bool:
        """True if the key still has monthly quota left (resets on month rollover)."""
        month = _now_month()
        if key.quota_month != month:
            key.quota_month = month
            key.used_this_month = 0
        return key.used_this_month < key.monthly_quota

    def record_use(self, store: KeyStore, key: ApiKey) -> None:
        key.requests_total += 1
        key.used_this_month += 1
        key.last_seen_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        store.save()
