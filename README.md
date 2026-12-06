Workflow: Engineering teams letting AI coding agents work in real repositories — today a human either babysits every command or trusts the agent blindly; ToolGate checks each proposed tool call against team policy before it runs.
Input: A proposed agent tool call (shell command, file edit, deploy step) plus the reason the agent wants to run it.
Action: SIE embeds the call, retrieves the closest policy rules from a 46-rule corpus, reranks them, and returns allow / deny / review with the matched rules — every decision written to an audit log.
Proof: A 72-case labelled benchmark against the omni-network/omni monorepo (290,987 lines): SIE pipeline vs a keyword baseline, measured accuracy, latency, and tokens per call — see eval/report.md and the live demo.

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

1. **Encode** — every policy rule and every incoming tool call becomes a dense vector (`sentence-transformers/all-MiniLM-L6-v2` locally; swap in `BAAI/bge-m3` on Serverless). The 8 closest rules are retrieved by cosine similarity.
2. **Score** — a cross-encoder (`cross-encoder/ms-marco-MiniLM-L-6-v2`) reranks those 8 rules against the actual call. The verdict layer on top is deterministic and explainable: top rule wins, a close deny rule escalates, and below a confidence floor the guard says "review — not sure" instead of guessing.

SIE runs two ways, both supported out of the box: self-hosted open-source server (`pip install "sie-server[local]"`, no account) or SIE Serverless (`SIE_API_KEY` from console.superlinked.com).

## SIE models used (and where)

| Model | SIE primitive | Where |
|---|---|---|
| `sentence-transformers/all-MiniLM-L6-v2` | `encode` | Embeds all 46 policy rules once (cached) and every incoming tool call (`guard/policy_index.py`, `guard/sie_engine.py`) |
| `cross-encoder/ms-marco-MiniLM-L-6-v2` | `score` | Reranks the 8 retrieved rules against each tool call (`guard/guard.py`) |

Both run on the self-hosted open-source SIE server (`pip install "sie-server[local]" && sie-server serve`). The same code runs against SIE Serverless by setting `SIE_API_KEY` — swap `TOOLGATE_EMBED_MODEL=BAAI/bge-m3` for production-grade retrieval.

## Measured results

72 labelled tool calls against the omni-network/omni monorepo — real paths, real Makefile targets, real deploy flows. Full report: [eval/report.md](eval/report.md). Headline numbers are on the live demo page.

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
python -m guard.cli serve --port 8090
python -m guard.cli mcp
```

## How an agent uses it

ToolGate ships an MCP server exposing one tool, `check_tool_call`. A coding agent calls it before executing anything; on `deny` it stops, on `review` it asks a human, on `allow` it proceeds. The same check is available as a CLI (exit codes for shell gating) and a localhost HTTP API (`POST /check`).

## Safety design

- **Fail-closed bias:** a deny rule scoring close behind the winner escalates the verdict to deny.
- **Honest uncertainty:** below the confidence floor the answer is `review`, never a guessed allow.
- **Allowlist of intent, not of strings:** rules describe intent ("never pipe remote content into a shell"), so paraphrases and obfuscations still match.
- **Audit everything:** `data/audit.jsonl` records every decision with matched rules, scores, latency, and tokens.
- **Safe around prod:** the guard never executes the call it checks; it only judges. Deploy and fund-moving rules deny by default.

## Repository layout

```
guard/            SIE wrapper, policy index, verdict pipeline, baseline, CLI, MCP server
data/             policies.json (46 rules), cases.jsonl (72 labelled calls), audit.jsonl
eval/             run_eval.py, results.json, report.md
docs/             static demo site (GitHub Pages)
devfolio-submission.md
demo-video-script.md
```

## Cost visibility

Each SIE check is one encode + one rerank call. The benchmark reports measured tokens per call. Self-hosted, the published cost of all-MiniLM-L6-v2 is about $0.0040 per 1M tokens of GPU time; on SIE Serverless the comparable Qwen3 models list at $0.06 (embed) and $0.0425 (rerank) per 1M tokens. At the measured tokens/call, a thousand guarded tool calls cost well under a cent either way — the expensive part of an agent is the frontier LLM, not the guard.

## Licence

MIT. SIE itself is Apache 2.0 (github.com/superlinked/sie).
