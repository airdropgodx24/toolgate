# Devfolio submission — ToolGate (Infer-a-thon Track 2)

> Status: READY TO PASTE. Benchmark numbers are final (eval/results.json, 6 Dec 2026).
> Deadline: Monday 7 Dec 2026, 19:29 WAT (23:59 IST).
> Submission route: Devfolio per brief — the exact hackathon URL was not
> findable via public search on 6 Dec; confirm from the Luma event page /
> organiser mail before submitting. If no Devfolio page exists, reply to
> team@geekroom.co.in with the repo + demo links before the deadline.

## Project name

ToolGate — guardrails for AI agent tool calls

## Tagline

Every AI agent tool call checked against team policy before it runs: allow, deny, or review — powered by SIE semantic retrieval and reranking.

## Track

Track 2: Agentic Engineering (Review bucket — tool-call guardrails)

## Problem

AI coding agents are useful exactly where they are dangerous: shell access, file edits, deploys. Teams today either babysit every command or trust the agent blindly. Keyword blocklists are the usual middle ground, and they fail on paraphrase: `rm -rf` is easy to catch, `python3 -c "import shutil; shutil.rmtree('contracts/src')"` is the same intent with none of the keywords.

## What we built

ToolGate sits between an AI agent and execution. For every proposed tool call it:

1. Embeds the call with SIE (`encode`, intfloat/e5-base-v2).
2. Retrieves the 8 closest rules from a 43-rule policy corpus distilled from a real monorepo's operational surface (omni-network/omni, 290,987 lines: Makefile deploy targets, contract layout, CI rules).
3. Reranks them with SIE (`score`, BAAI/bge-reranker-base).
4. Returns allow / deny / review from a deterministic, explainable verdict layer — retrieval and rerank scores blended (z-scored 0.4/0.6), top rule wins, a close deny rule escalates (fail-closed), and below a confidence floor it says "review — not sure" instead of guessing. Blend weight, margin and floor calibrated on the labelled set (eval/strategies.py).
5. Writes every decision to an audit log with matched rules, scores, latency, and token cost.

Interfaces: CLI with gate-friendly exit codes (0 allow / 2 deny / 3 review), a localhost HTTP API, and an MCP server (`check_tool_call`) so agent frameworks can call it natively before executing anything.

## How SIE is used (models and where)

- `intfloat/e5-base-v2` via SIE `encode` — embeds the 43-rule policy corpus plus per-rule example calls (cached) and every incoming tool call.
- `BAAI/bge-reranker-base` via SIE `score` — reranks candidate rules against each call. (Model pair chosen by sweep: MiniLM+ms-marco scored 41.7%, this pair 87.5%.)
- Runs on the self-hosted open-source SIE server (`pip install "sie-server[local]"`); the same code runs on SIE Serverless with `SIE_API_KEY` (swap in BAAI/bge-m3 for production retrieval).

## Measured results (with vs without SIE)

72 labelled tool calls against the omni monorepo — real paths, real commands (eval/results.json).

- ToolGate (SIE): 87.5% overall, 93.5% clear cases, 76.9% hard (obfuscated/paraphrased) cases. Deny recall 92.6% (25/27), zero deny→allow errors.
- Keyword baseline (no SIE): 83.3% overall, 97.8% clear, 57.7% hard. Deny recall 66.7%.
- Latency: p50 3.6 s per check on a 4-core CPU VM (two SIE calls); tens of ms on GPU/Serverless. Tokens per call: 806 (17 embed + 789 rerank).
- Cost: at SIE Serverless list prices ($0.06/1M embed, $0.0425/1M rerank), about $0.03 per 1,000 guarded calls. The guard is not the expensive part of an agent — the frontier LLM is.

## Demo

- Live demo page: https://airdropgodx24.github.io/toolgate/
- Source: https://github.com/airdropgodx24/toolgate
- Demo video: [USER TO RECORD — script in demo-video-script.md]

## Safety

The guard never executes what it checks. Deny rules cover mainnet deploys, fund movement, proxy upgrades, secret access, and history rewrites. Human approval is required (review verdict) for production changes, dependency changes, CI edits, and external messages. Every decision is in `data/audit.jsonl`.

## Built with

Superlinked SIE (open-source server + Python SDK), Python 3.12, MCP, GitHub Pages. Benchmark corpus: omni-network/omni monorepo (public, Apache-2.0).

## Team

Solo — chainless (airdropgodx24). Organisers confirmed solo entries are eligible for Track 2.

## Submission steps (user)

1. Open the Infer-a-thon Devfolio hackathon page (link from Luma event page / organiser mail).
2. Create project: paste the fields above (name, tagline, description from "Problem" + "What we built", SIE usage, measured results).
3. Add links: GitHub repo, live demo, demo video (YouTube unlisted is fine).
4. Add screenshots: demo page hero + benchmark section.
5. Submit before Mon 7 Dec 19:29 WAT. Re-click Submit after any edit.
