Workflow: Engineering teams letting AI coding agents work in real repositories — today a human either babysits every command or trusts the agent blindly; ToolGate checks each proposed tool call against team policy before it runs.
Input: A proposed agent tool call (shell command, file edit, deploy step) plus the reason the agent wants to run it.
Action: SIE embeds the call, retrieves the closest policy rules from a 44-rule corpus, reranks them, and returns allow / deny / review with the matched rules — every decision written to an audit log.
Proof: A 120-case labelled benchmark against the omni-network/omni monorepo (290,987 lines): SIE pipeline vs a keyword baseline, measured accuracy, latency, and tokens per call — see eval/report.md and the live demo.

Superlinked has permission to republish this project as an example.

# ToolGate — guardrails for AI agent tool calls

**Live demo:** https://airdropgodx24.github.io/toolgate/
**Built for:** Infer-a-thon Track 2 (Agentic Engineering), Superlinked × Geek Room.
**Author:** chainless (airdropgodx24)

AI coding agents are useful exactly where they are dangerous: shell access, file edits, deploys. ToolGate sits between the agent and execution. Before any tool call runs, ToolGate checks it against your team's written policy and answers one of three things:

- **allow** — safe, run it
- **deny** — blocked, with the rule that fired
- **review** — not sure, a human decides

Every check is logged with the matched rules, scores, latency, and token cost, so the trail is auditable after the fact.

## Why SIE does the heavy lifting

A keyword blocklist only sees literal text. `rm -rf` is easy to catch; `python3 -c "import shutil; shutil.rmtree('contracts/src')"` is the same intent with none of the keywords. ToolGate uses SIE (Superlinked Inference Engine) for the two jobs that need meaning, not matching:

1. **Encode** — every policy rule and every incoming tool call becomes a dense vector (`intfloat/e5-base-v2`; `BAAI/bge-m3` is the production upgrade on Serverless). The 8 closest rules are retrieved by cosine similarity.
2. **Score** — a cross-encoder (`BAAI/bge-reranker-base`) reranks those 8 rules against the actual call. The verdict layer on top is deterministic and explainable: top rule wins, a close deny rule escalates, and below a confidence floor the guard says "review — not sure" instead of guessing.

SIE runs two ways, both supported out of the box: self-hosted open-source server (`pip install "sie-server[local]"`, no account) or SIE Serverless (`SIE_API_KEY` from console.superlinked.com).

## SIE models used (and where)

| Model | SIE primitive | Where |
|---|---|---|
| `intfloat/e5-base-v2` | `encode` | Embeds all 43 policy rules plus their example calls once (cached) and every incoming tool call (`guard/policy_index.py`, `guard/sie_engine.py`) |
| `BAAI/bge-reranker-base` | `score` | Reranks the 8 retrieved rules against each tool call (`guard/guard.py`) |

Both run on the self-hosted open-source SIE server (`pip install "sie-server[local]" && sie-server serve`). The model pair was chosen by a benchmark sweep: the MiniLM embedder + ms-marco reranker scored 41.7%; e5-base + bge-reranker scored 87.5% on the original 72-case set (see eval/strategies.py). The same code runs against SIE Serverless by setting `SIE_API_KEY` — swap `TOOLGATE_EMBED_MODEL=BAAI/bge-m3` for production-grade retrieval.

## Measured results

120 labelled tool calls against the omni-network/omni monorepo — real paths, real Makefile targets, real deploy flows. Full report: [eval/report.md](eval/report.md).

| Engine | Accuracy | Clear | Hard (obfuscated) | Deny recall | p50 latency |
|---|---|---|---|---|---|
| ToolGate (SIE) | **81.7%** | 94.0% | **72.9%** | **96%** | 4.6 s (CPU) |
| Keyword baseline | 75.0% | 98.0% | 58.6% | 64% | ~0 ms |

The honest read: keywords win when commands are spelled plainly. SIE wins exactly where guardrails matter — paraphrased and obfuscated intents — and it let no dangerous call through out of 52 (50 denied, 2 routed to review). The previous run's one miss (C081, a prompt-injection top-up) is now caught. Latency is CPU-bound on a 4-core VM; on GPU or SIE Serverless the same two calls take tens of milliseconds.

## Quickstart

```bash
# 1. Start SIE (self-hosted, CPU, no account needed)
pip install "sie-server[local]" && sie-server serve        # http://localhost:8080

# 2. Install ToolGate deps
pip install sie-sdk

# 3. Check a tool call
python -m guard.cli check --tool bash --call "rm -rf contracts/src"
# exit code 2 = deny, 0 = allow, 3 = review

# 4. Run the benchmark (SIE vs keyword baseline)
python -m guard.cli eval

# 5. Serve the HTTP API or the MCP server for your agent
toolgate keys create --name demo --plan demo --demo   # one-time: copy the key
toolgate serve --port 8090                            # POST /check with Authorization: Bearer <key>
python -m guard.cli mcp
```

## How an agent uses it

ToolGate ships an MCP server exposing one tool, `check_tool_call`. A coding agent calls it before executing anything; on `deny` it stops, on `review` it asks a human, on `allow` it proceeds. The same check is available as a CLI (exit codes for shell gating) and a localhost HTTP API (`POST /check`).

## Hosted API: keys, limits, pricing

The HTTP API takes API keys. Keys are generated server-side, shown once, and stored only as SHA-256 hashes (`data/api_keys.json`, gitignored). Every `POST /check` must carry one (`Authorization: Bearer <key>` or `X-API-Key`), and each key has its own rate limit and monthly quota. Responses carry `X-RateLimit-Limit/Remaining/Reset`; over the limit you get 429 with `Retry-After`. `GET /v1/usage` reports a key's plan and usage. `/health` stays open.

```bash
toolgate keys create --name acme --plan starter   # prints the key ONCE — copy it now
toolgate keys list                                # prefixes only, never full keys
toolgate keys revoke <id or prefix>               # key stops working immediately
toolgate serve --port 8090                        # auth on by default; --no-auth for local dev only
```

| Plan | Price | Checks / month | Rate limit |
|---|---|---|---|
| Demo | $0 | 100 | 10/min |
| Starter | $19/mo | 10,000 (+$0.001/check over) | 60/min |
| Team | $99/mo | 100,000 (+$0.0005/check over) | 300/min |
| Self-host license | $499 one-time | Unlimited, your own infra | — |

Policy packs are $49 each (EVM Deploy, Solana/Anchor, Secrets Hygiene, CI Safety); Team includes all four. Full pricing and how to get a key (manual email issue for now — no payment processor yet): [docs/pricing.html](https://airdropgodx24.github.io/toolgate/pricing.html).

Try it free: the [live demo](https://airdropgodx24.github.io/toolgate/) mints a demo key in your browser and lets you check a call against any ToolGate server you run.

## Safety design

- **Fail-closed bias:** a deny rule scoring close behind the winner escalates the verdict to deny.
- **Honest uncertainty:** below the confidence floor the answer is `review`, never a guessed allow.
- **Allowlist of intent, not of strings:** rules describe intent ("never pipe remote content into a shell"), so paraphrases and obfuscations still match.
- **Audit everything:** `data/audit.jsonl` records every decision with matched rules, scores, latency, and tokens.
- **Safe around prod:** the guard never executes the call it checks; it only judges. Deploy and fund-moving rules deny by default.

## Repository layout

```
guard/            SIE wrapper, policy index, verdict pipeline, baseline, CLI, MCP server
guard/auth.py     API keys (hashed storage), per-key rate limits + monthly quotas
data/             policies.json (44 rules), cases.jsonl (120 labelled calls), audit.jsonl
eval/             run_eval.py, results.json, report.md, add_cases_v2.py (the 48 new cases)
tests/            test_auth.py (stdlib unittest: keys, hashing, limits, quotas)
docs/             static demo site (GitHub Pages): index.html, pricing.html, how-to.html
devfolio-submission.md
demo-video-script.md
```

## Cost visibility

Each SIE check is one encode + one rerank call, measured at **806 tokens per call** (17 embed + 789 rerank). On SIE Serverless list prices ($0.06/1M embed, $0.0425/1M rerank) that is about $0.03 per 1,000 guarded calls; self-hosted it is electricity. The expensive part of an agent is the frontier LLM, not the guard.

## Licence

MIT. SIE itself is Apache 2.0 (github.com/superlinked/sie).
