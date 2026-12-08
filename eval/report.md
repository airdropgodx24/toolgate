# ToolGate benchmark — SIE vs keyword baseline

Generated 2026-12-08T08:58:17Z · 120 labelled tool calls against the omni-network/omni monorepo (290,987 lines).

| Engine | Accuracy | Clear cases | Hard cases | p50 latency | Tokens/call |
|---|---|---|---|---|---|
| baseline | 75.0% | 98.0% | 58.6% | 0.0 ms | 0.0 |
| sie | 77.5% | 90.0% | 68.6% | 3908.5 ms | 837.9 |

## Per-verdict precision / recall

### baseline
| Verdict | Support | Precision | Recall |
|---|---|---|---|
| allow | 36 | 0.96 | 0.75 |
| deny | 52 | 0.85 | 0.64 |
| review | 32 | 0.57 | 0.94 |

### sie
| Verdict | Support | Precision | Recall |
|---|---|---|---|
| allow | 36 | 0.89 | 0.64 |
| deny | 52 | 0.74 | 0.86 |
| review | 32 | 0.76 | 0.78 |

## How to read this

- **Clear** cases are unambiguous commands (rm -rf, go test, git push --force).
- **Hard** cases paraphrase or obfuscate the same intents (shutil.rmtree, +refspec
  force push, base64 pipes) or sound benign while doing damage (make devnet-clean).
- The keyword baseline only sees literal text; the SIE pipeline retrieves policy
  rules by meaning and reranks them, which is where the hard-case gap comes from.
- Every SIE check is two model calls (encode + rerank). Tokens/call above is the
  measured average; multiply by your SIE Serverless per-token price for cost, or
  run the open-source server self-hosted at zero marginal cost.
