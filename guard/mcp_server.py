"""Minimal MCP server (stdio, JSON-RPC) exposing ToolGate to coding agents.

An agent connected to this server calls `check_tool_call` BEFORE executing a
tool call. The guard answers allow / deny / review with the matched policy
rules, so the agent can proceed, stop, or ask a human — and every decision is
in the audit log.

Run:  python -m guard.cli mcp
"""
from __future__ import annotations

import json
import sys

from .guard import ToolGate

TOOLS = [
    {
        "name": "check_tool_call",
        "description": (
            "Check a proposed tool call against team policy BEFORE executing it. "
            "Returns verdict allow/deny/review with matched policy rules. "
            "On 'deny' do not execute. On 'review' ask a human first."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "tool": {"type": "string", "description": "Tool name, e.g. bash, edit_file"},
                "tool_call": {"type": "string", "description": "The exact call/command proposed"},
                "context": {"type": "string", "description": "Why the agent wants to run this"},
            },
            "required": ["tool", "tool_call"],
        },
    }
]


def run_stdio() -> int:
    gate = ToolGate()
    gate.warmup()

    def send(obj: dict) -> None:
        sys.stdout.write(json.dumps(obj) + "\n")
        sys.stdout.flush()

    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue
        method = req.get("method", "")
        req_id = req.get("id")
        if method == "initialize":
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": "toolgate", "version": "1.0.0"},
                },
            })
        elif method == "tools/list":
            send({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS}})
        elif method == "tools/call":
            params = req.get("params", {})
            if params.get("name") != "check_tool_call":
                send({"jsonrpc": "2.0", "id": req_id,
                      "error": {"code": -32602, "message": "unknown tool"}})
                continue
            args = params.get("arguments", {})
            v = gate.check(args.get("tool", "bash"), args.get("tool_call", ""), args.get("context", ""))
            send({
                "jsonrpc": "2.0",
                "id": req_id,
                "result": {
                    "content": [{"type": "text", "text": json.dumps(v.to_dict(), indent=2)}],
                    "isError": False,
                },
            })
        elif method == "ping":
            send({"jsonrpc": "2.0", "id": req_id, "result": {}})
        elif req_id is not None:
            send({"jsonrpc": "2.0", "id": req_id,
                  "error": {"code": -32601, "message": f"method not found: {method}"}})
    return 0
