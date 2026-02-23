# Multi-SWE-Bench Rust Evaluation — Kimi K2.5

> Evaluating frontier LLM reasoning, planning, and tool-use capabilities on long-horizon
> Rust bug-fixing tasks using the OpenHands agent framework.

## Project Summary

This project extends the [OpenHands/benchmarks](https://github.com/OpenHands/benchmarks)
evaluation infrastructure to assess **Kimi K2.5** (via AWS Bedrock) on the
**Multi-SWE-bench Rust** dataset — 239 real-world GitHub issues across 10 popular Rust
repositories (ripgrep, clap, nushell, tokio, serde, etc.).

### What Was Built

| Component | Description |
|-|-|
| **LLM Configs** | 4 temperature variants (0.0, 0.2, 0.5, 0.8) for Pass@K analysis |
| **Pass@K Calculator** | Unbiased estimator (Chen et al. 2021) with per-instance breakdown |
| **Aggregate Results** | Cross-configuration summary with tokens, cost, resolve rates |
| **Failure Analysis** | Automated categorization of failure modes (no_patch, timeout, etc.) |
| **Run Orchestrator** | End-to-end bash pipeline covering all 4 stages |
| **24 Unit Tests** | Full coverage of analysis logic with all pre-commit checks passing |

### Architecture (4-Stage Pipeline)

```
Stage 0: Data         → Download Rust subset from HuggingFace (239 instances, 10 repos)
Stage 1: Docker Build → Build per-repo agent-server images (mswebench/{org}_m_{repo}:base)
Stage 2: Inference    → Run Kimi K2.5 at each temperature × all instances → output.jsonl
Stage 3: Evaluation   → Multi-SWE-Bench harness → final_report.json → analysis
```

## File Inventory

```
.llm_config/
  kimi-k2.5-t0.0.json      # Temperature 0.0 (deterministic)
  kimi-k2.5-t0.2.json      # Temperature 0.2 (low creativity)
  kimi-k2.5-t0.5.json      # Temperature 0.5 (balanced)
  kimi-k2.5-t0.8.json      # Temperature 0.8 (high creativity)

analysis/
  pass_at_k.py              # Pass@K computation (k=1,3,5)
  aggregate_results.py      # Cross-run summary table
  failure_analysis.py       # Failure mode categorization
  validate_dataset.py       # Dataset download validation (standalone)
  validate_formatting.py    # Data formatting pipeline validation

scripts/
  run_evaluation.sh         # Full pipeline orchestrator

tests/
  test_pass_at_k.py         # 12 tests for Pass@K logic
  test_failure_analysis.py  # 12 tests for failure classification
```

## Quick Start

### Prerequisites
- Linux/WSL (the agent SDK requires `fcntl`)
- Docker installed and running
- `uv` package manager

### Setup
```bash
make build
# If multi-swe-bench fails with corrupt wheel:
.venv/bin/pip install multi-swe-bench==1.1.2
```

### Pilot Run (5 instances, T=0.0)
```bash
./scripts/run_evaluation.sh --pilot
```

### Full Run
```bash
./scripts/run_evaluation.sh
```

### Analysis Only (after inference)
```bash
uv run python analysis/aggregate_results.py eval_outputs/
uv run python analysis/pass_at_k.py eval_outputs/ --k 1 3 5 -v
uv run python analysis/failure_analysis.py eval_outputs/run1/
```

### Run Tests
```bash
uv run pytest tests/test_pass_at_k.py tests/test_failure_analysis.py -v
```

## Dataset Profile

| Metric | Value |
|-|-|
| Language | Rust |
| Instances | 239 |
| Repositories | 10 |
| Source | ByteDance-Seed/Multi-SWE-bench |

**Repositories:** ripgrep, clap, nushell, rayon, serde, bat, fd, bytes, tokio, tracing

## Model Configuration

| Parameter | Value |
|-|-|
| Model | `bedrock/moonshotai.kimi-k2.5` |
| Provider | AWS Bedrock (us-east-1) |
| Max Output Tokens | 32,768 |
| Max Agent Iterations | 500 (pilot: 100) |
| Temperatures | 0.0, 0.2, 0.5, 0.8 |

## Metrics Computed

- **Pass@K** (k=1,3,5): Unbiased estimator across temperature runs
- **Resolve Rate**: Fraction of instances where generated patch passes all tests
- **Patch Rate**: Fraction of instances where agent produced any git diff
- **Token Efficiency**: Input/output tokens per instance, total cost
- **Failure Taxonomy**: no_patch, empty_patch, timeout, agent_error, test_failure, api_error

## Known Issues

1. **`multi-swe-bench` wheel corrupt on PyPI** — v1.1.1 and v1.1.2 both have duplicate
   ZIP entries. Workaround: install via `pip` (which is lenient about duplicates) rather
   than `uv`.

2. **Windows incompatible** — The agent SDK uses `fcntl` (Linux-only). Inference and
   evaluation must run on Linux/WSL. Analysis scripts work on Windows.
