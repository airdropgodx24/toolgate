"""ToolGate CLI.

  toolgate check --tool bash --call "rm -rf contracts/" [--context "..."]
  toolgate eval [--engine sie|baseline|both]
  toolgate serve [--port 8090] [--no-auth]   # HTTP API: POST /check (auth on by default)
  toolgate keys create --name <customer> --plan <demo|starter|team>
  toolgate keys list
  toolgate keys revoke <id or prefix>
  toolgate mcp                          # MCP server on stdio (check_tool_call)

Exit codes for `check`: 0 = allow, 2 = deny, 3 = review. A calling agent can
gate execution on the exit code alone.
"""
from __future__ import annotations

import argparse
import json
import sys


def _print_verdict(v) -> None:
    print(json.dumps(v.to_dict(), indent=2))


def cmd_check(args) -> int:
    if args.engine == "baseline":
        from .baseline import KeywordBaseline

        gate = KeywordBaseline()
    else:
        from .guard import ToolGate

        gate = ToolGate()
        gate.warmup()
    v = gate.check(args.tool, args.call, args.context or "")
    _print_verdict(v)
    return {"allow": 0, "deny": 2, "review": 3}[v.verdict]


def cmd_eval(args) -> int:
    from eval.run_eval import main as eval_main

    return eval_main(engine=args.engine)


def cmd_serve(args) -> int:
    """HTTP API with API-key auth + per-key rate limiting (see guard/auth.py).

    Auth is required by default: create a key first with
    ``toolgate keys create --name <customer> --plan <demo|starter|team>``.
    ``--no-auth`` drops back to the open localhost behaviour for local dev.
    """
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from pathlib import Path

    from .auth import DEFAULT_KEYS_PATH, KeyStore, RateLimiter
    from .guard import ToolGate

    keys_path = Path(args.keys_file) if args.keys_file else DEFAULT_KEYS_PATH
    store = KeyStore(keys_path)
    limiter = RateLimiter()

    if args.require_auth and not store.active_keys():
        print(
            "No active API keys. Create one first:\n"
            "  toolgate keys create --name <customer> --plan starter\n"
            "Or run local-dev only with:  toolgate serve --no-auth"
        )
        return 1

    gate = ToolGate()
    gate.warmup()

    class Handler(BaseHTTPRequestHandler):
        def _send_json(self, status: int, payload: dict, extra: dict | None = None) -> None:
            body = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for k, v in (extra or {}).items():
                self.send_header(k, str(v))
            self.end_headers()
            self.wfile.write(body)

        def _authenticate(self):
            """Return the ApiKey for this request, or send 401 and return None.

            Reloads the key file on every authenticated request: the server
            is long-running, and a revoke issued by a separate CLI process
            must take effect immediately — without this, record_use() would
            save the server's stale in-memory copy and silently un-revoke
            the key.
            """
            store.load()
            presented = ""
            authz = self.headers.get("Authorization", "")
            if authz.lower().startswith("bearer "):
                presented = authz[7:].strip()
            elif self.headers.get("X-API-Key"):
                presented = self.headers.get("X-API-Key").strip()
            key = store.verify(presented) if presented else None
            if key is None:
                self._send_json(401, {"error": "invalid or missing API key",
                                      "hint": "send Authorization: Bearer <key> or X-API-Key: <key>"})
                return None
            return key

        def _rate_limit_headers(self, key, remaining: int) -> dict:
            return {
                "X-RateLimit-Limit": key.rpm,
                "X-RateLimit-Remaining": remaining,
                "X-RateLimit-Reset": 60,
            }

        def do_POST(self):
            if self.path != "/check":
                self._send_json(404, {"error": "not found"})
                return
            key = None
            if args.require_auth:
                key = self._authenticate()
                if key is None:
                    return
                if not limiter.check_quota(key):
                    self._send_json(429, {"error": "monthly quota exhausted",
                                          "plan": key.plan,
                                          "monthly_quota": key.monthly_quota},
                                    {"Retry-After": 3600})
                    return
                allowed, remaining, retry_after = limiter.allow(key)
                if not allowed:
                    self._send_json(429, {"error": "rate limit exceeded",
                                          "plan": key.plan, "rpm": key.rpm},
                                    {"Retry-After": retry_after, **self._rate_limit_headers(key, 0)})
                    return
            else:
                remaining = 0
            try:
                length = int(self.headers.get("Content-Length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
            except (ValueError, OSError):
                self._send_json(400, {"error": "invalid JSON body"})
                return
            v = gate.check(
                body.get("tool", "bash"), body.get("tool_call", ""), body.get("context", ""),
                key_id=key.id if key else None,
            )
            if key is not None:
                limiter.record_use(store, key)
            headers = self._rate_limit_headers(key, remaining) if key else {}
            self._send_json(200, v.to_dict(), headers)

        def do_GET(self):
            if self.path == "/health":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            elif self.path == "/v1/usage":
                key = self._authenticate()
                if key is None:
                    return
                self._send_json(200, {
                    "key_id": key.id,
                    "name": key.name,
                    "plan": key.plan,
                    "rpm": key.rpm,
                    "monthly_quota": key.monthly_quota,
                    "used_this_month": key.used_this_month,
                    "requests_total": key.requests_total,
                    "last_seen_at": key.last_seen_at,
                })
            else:
                self._send_json(404, {"error": "not found"})

        def log_message(self, *a):
            pass

    mode = "auth required" if args.require_auth else "NO AUTH (local dev only)"
    print(f"ToolGate serving on http://127.0.0.1:{args.port}  (POST /check, {mode})")
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
    return 0


def cmd_keys_create(args) -> int:
    from .auth import PLANS, KeyStore

    store = KeyStore()
    try:
        record, plaintext = store.create(
            name=args.name, plan=args.plan, rpm=args.rpm,
            monthly_quota=args.quota, demo=args.demo,
        )
    except ValueError as e:
        print(f"Error: {e}")
        return 1
    print("API key created. Copy it now — it is shown ONCE and never stored in plaintext:")
    print()
    print(f"  {plaintext}")
    print()
    print(f"  id: {record.id}  name: {record.name}  plan: {record.plan}")
    print(f"  rate limit: {record.rpm} req/min  monthly quota: {record.monthly_quota} checks")
    print(f"  plans: {', '.join(f'{p} ({r[0]}/min, {r[1]}/mo)' for p, r in PLANS.items())}")
    return 0


def cmd_keys_list(args) -> int:
    from .auth import KeyStore

    store = KeyStore()
    if not store.keys:
        print("No API keys yet. Create one: toolgate keys create --name <customer> --plan starter")
        return 0
    print(f"{'id':<14}{'name':<18}{'plan':<9}{'prefix':<14}{'rpm':>5}{'quota/mo':>9}{'used':>6}  {'status'}")
    for k in store.keys:
        print(f"{k.id:<14}{k.name:<18}{k.plan:<9}{k.prefix:<14}{k.rpm:>5}{k.monthly_quota:>9}"
              f"{k.used_this_month:>6}  {'revoked' if k.revoked else 'active'}")
    return 0


def cmd_keys_revoke(args) -> int:
    from .auth import KeyStore

    store = KeyStore()
    key = store.revoke(args.ident)
    if key is None:
        print(f"No key found for {args.ident!r}. Use: toolgate keys list")
        return 1
    print(f"Revoked key {key.id} ({key.name}, {key.prefix}...). It no longer authenticates.")
    return 0


def cmd_mcp(args) -> int:
    from .mcp_server import run_stdio

    return run_stdio()


def main() -> int:
    parser = argparse.ArgumentParser(prog="toolgate", description="Guardrails for AI agent tool calls, powered by SIE.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("check", help="Check one proposed tool call")
    p.add_argument("--tool", default="bash")
    p.add_argument("--call", required=True, help="The tool call text, e.g. a shell command")
    p.add_argument("--context", default="")
    p.add_argument("--engine", choices=["sie", "baseline"], default="sie")
    p.set_defaults(fn=cmd_check)

    p = sub.add_parser("eval", help="Run the labelled benchmark")
    p.add_argument("--engine", choices=["sie", "baseline", "both"], default="both")
    p.set_defaults(fn=cmd_eval)

    p = sub.add_parser("serve", help="HTTP API on localhost (API-key auth by default)")
    p.add_argument("--port", type=int, default=8090)
    p.add_argument("--require-auth", dest="require_auth", action="store_true", default=True,
                   help="require an API key on POST /check (default)")
    p.add_argument("--no-auth", dest="require_auth", action="store_false",
                   help="open localhost API without keys (local dev only)")
    p.add_argument("--keys-file", default="",
                   help="path to api_keys.json (default data/api_keys.json)")
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("keys", help="Manage API keys (hashed storage, shown once)")
    ksub = p.add_subparsers(dest="keys_command", required=True)
    pc = ksub.add_parser("create", help="Create an API key (prints it once)")
    pc.add_argument("--name", required=True, help="customer / key label")
    pc.add_argument("--plan", choices=["demo", "starter", "team"], default="starter")
    pc.add_argument("--rpm", type=int, default=None, help="override requests/minute")
    pc.add_argument("--quota", type=int, default=None, help="override checks/month")
    pc.add_argument("--demo", action="store_true", help="issue a tg_demo_ key instead of tg_live_")
    pc.set_defaults(fn=cmd_keys_create)
    pl = ksub.add_parser("list", help="List keys (prefixes only, never full keys)")
    pl.set_defaults(fn=cmd_keys_list)
    pr = ksub.add_parser("revoke", help="Revoke a key by id or prefix")
    pr.add_argument("ident", help="key id (key_...) or prefix (tg_live_...)")
    pr.set_defaults(fn=cmd_keys_revoke)

    p = sub.add_parser("mcp", help="MCP server on stdio")
    p.set_defaults(fn=cmd_mcp)

    args = parser.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
