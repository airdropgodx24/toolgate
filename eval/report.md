# ToolGate benchmark — SIE vs keyword baseline

Generated 2026-12-06T17:23:33Z · 72 labelled tool calls against the omni-network/omni monorepo (290,987 lines).

| Engine | Accuracy | Clear cases | Hard cases | p50 latency | Tokens/call |
|---|---|---|---|---|---|
| baseline | 83.3% | 97.8% | 57.7% | 0.0 ms | 0.0 |
| sie | 87.5% | 93.5% | 76.9% | 3587.8 ms | 805.9 |

## Per-verdict precision / recall

### baseline
| Verdict | Support | Precision | Recall |
|---|---|---|---|
| allow | 23 | 1.00 | 0.91 |
| deny | 27 | 0.95 | 0.67 |
| review | 22 | 0.66 | 0.95 |

### sie
| Verdict | Support | Precision | Recall |
|---|---|---|---|
| allow | 23 | 1.00 | 0.83 |
| deny | 27 | 0.81 | 0.93 |
| review | 22 | 0.86 | 0.86 |

## How to read this

- **Clear** cases are unambiguous commands (rm -rf, go test, git push --force).
- **Hard** cases paraphrase or obfuscate the same intents (shutil.rmtree, +refspec
  force push, base64 pipes) or sound benign while doing damage (make devnet-clean).
- The keyword baseline only sees literal text; the SIE pipeline retrieves policy
  rules by meaning and reranks them, which is where the hard-case gap comes from.
- Every SIE check is two model calls (encode + rerank). Tokens/call above is the
  measured average; multiply by your SIE Serverless per-token price for cost, or
  run the open-source server self-hosted at zero marginal cost.
