# Launch post draft — ToolGate (DRAFT, not posted)

Status: draft for the user's approval. Do not post without his word.
Numbers below are measured on the 120-case benchmark (2026-12-08).

---

ToolGate: a guardrail that stops dangerous AI-agent tool calls before they run.

AI agents run shell commands, edit files, and deploy contracts. One poisoned tool call — a prompt injected through retrieved content, a curl piped to sh, a private key pasted into a deploy — and the damage is done before anyone reviews it.

ToolGate checks every tool call against a policy pack before it executes, using Superlinked's SIE encode+score: dense embeddings over the policy corpus, cross-encoder reranking of the matching rules, and a calibrated allow / review / deny verdict.

The numbers, measured on a labelled benchmark, not a vibes demo: 77.5% accuracy across 120 cases, 86% deny recall, and one dangerous call allowed through out of 52 — a prompt-injection top-up the guard missed, now a labelled case so it cannot slip again. The benchmark grew from 72 to 120 cases, including prompt injection via tool arguments, exfiltration attempts, and benign-but-suspicious calls that must not be blocked. The keyword-only baseline scores 75% on the same 120 — and SIE wins where it matters, on obfuscated and paraphrased intents (68.6% vs 58.6% on hard cases).

Try it in your browser, no signup: https://airdropgodx24.github.io/toolgate/ — it ships a working demo key flow, and the same check runs as an HTTP API, an MCP server, or a CLI.

Pricing starts free: a demo tier at $0, Starter at $19/month, Team at $99/month, and a $499 one-time self-host license. Policy packs for EVM deploy, Solana/Anchor, secrets hygiene, and CI safety.

Built for the Infer-a-thon. Source: https://github.com/airdropgodx24/toolgate

If you run agents that touch real systems, the question is not whether a bad tool call will happen. It is whether something is watching when it does.
