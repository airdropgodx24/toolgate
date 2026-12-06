"""ToolGate CLI.

  toolgate check --tool bash --call "rm -rf contracts/" [--context "..."]
  toolgate eval [--engine sie|baseline|both]
  toolgate serve [--port 8090]          # tiny HTTP API: POST /check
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
    from http.server import BaseHTTPRequestHandler, HTTPServer

    from .guard import ToolGate

    gate = ToolGate()
    gate.warmup()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path != "/check":
                self.send_response(404)
                self.end_headers()
                return
            length = int(self.headers.get("Content-Length", 0))
            body = json.loads(self.rfile.read(length) or b"{}")
            v = gate.check(
                body.get("tool", "bash"), body.get("tool_call", ""), body.get("context", "")
            )
            payload = json.dumps(v.to_dict()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def do_GET(self):
            if self.path == "/health":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b"ok")
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *a):
            pass

    print(f"ToolGate serving on http://127.0.0.1:{args.port}  (POST /check)")
    HTTPServer(("127.0.0.1", args.port), Handler).serve_forever()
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

    p = sub.add_parser("serve", help="HTTP API on localhost")
    p.add_argument("--port", type=int, default=8090)
    p.set_defaults(fn=cmd_serve)

    p = sub.add_parser("mcp", help="MCP server on stdio")
    p.set_defaults(fn=cmd_mcp)

    args = parser.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
