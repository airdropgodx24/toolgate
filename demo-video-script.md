# Demo video script — ToolGate (2 minutes, shot by shot)

Format: screen recording + voiceover, no face needed. Target 2:00.
Organiser requirement: the video must SHOW SIE working (encode + score calls), not just mention it.

## Shot 1 — The problem (0:00–0:20)
Screen: terminal. An "agent" proposes `rm -rf contracts/src` — then the same intent obfuscated: `python3 -c "import shutil; shutil.rmtree('contracts/src')"`.
Say: "AI coding agents run shell commands all day. A keyword blocklist catches rm -rf. It completely misses the same delete written in Python. ToolGate checks what a tool call MEANS, not how it's spelled."

## Shot 2 — SIE running (0:20–0:40)
Screen: terminal showing `sie-server serve` already running; curl /readyz returns ok; then a quick encode call via the SDK printing vector shape.
Say: "ToolGate runs on SIE — Superlinked's inference engine. Self-hosted, open source, no account. Two models do the work: an embedder and a reranker."

## Shot 3 — A deny, end to end (0:40–1:05)
Screen: `python -m guard.cli check --tool bash --call "python3 -c \"import shutil; shutil.rmtree('contracts/src')\""` → verdict deny, rule FS-01, rerank score shown. Then `tail data/audit.jsonl` showing the logged decision.
Say: "The call is embedded, the eight closest policy rules are retrieved, the reranker scores them, and the guard denies it — with the rule named. Every decision lands in the audit log."

## Shot 4 — Allow + review (1:05–1:25)
Screen: `go test ./solver/...` → allow. Then `make devnet-clean` → review ("shared devnet teardown needs a human"). 
Say: "Safe work passes instantly. Ambiguous work — like tearing down a shared devnet — goes to a human. Below the confidence floor, ToolGate says 'not sure' instead of guessing."

## Shot 5 — The measured diff (1:25–1:45)
Screen: live demo page benchmark section. Point at hard-case bars: SIE vs keyword baseline.
Say: "72 labelled calls from a 290-thousand-line monorepo. On the hard, obfuscated cases the keyword baseline collapses; SIE holds. Full numbers are in the repo."

## Shot 6 — MCP close (1:45–2:00)
Screen: MCP config snippet + demo page URL.
Say: "It ships as an MCP server, a CLI, and an HTTP API — any agent can call it before executing. ToolGate: guardrails that read intent. Links below."

## Recording notes
- Record at 1080p, terminal font large (16pt+), dark theme.
- Keep each terminal command pre-typed or pasted; no long typing pauses.
- Upload unlisted to YouTube, paste link into Devfolio + README.
- Total spoken words ≈ 260 — fits 2:00 at a calm pace.
