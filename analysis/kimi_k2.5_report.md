# Kimi K2.5 Evaluation on Multi-SWE-Bench (Rust)

## Executive Summary

| Metric | Value |
|--------|-------|
| **Model** | Kimi K2.5 (via AWS Bedrock) |
| **Benchmark** | Multi-SWE-Bench Rust (5-instance subset) |
| **Total Samples** | 20 |
| **Patches Generated** | 14/20 (70%) |
| **Total Cost** | $8.13 |
| **Temperatures** | T=0.2, T=0.8 |
| **Max Iterations** | 30 |
| **SDK Version** | b498a69 |

## Methodology

### Evaluation Setup

- **Model**: `bedrock/moonshotai.kimi-k2.5` accessed via AWS Bedrock
- **Framework**: OpenHands Agent SDK (commit `b498a69`)
- **Task**: Autonomous code repair on Rust repositories
- **Environment**: Dockerized eval-agent-server containers with repo-specific images
- **Max Iterations**: 30 agent turns per instance
- **Max Output Tokens**: 32,768

### Temperature Configurations

- **T=0.2**: 1 attempt(s), 5 instances, 5 total samples
- **T=0.8**: 3 attempt(s), 5 instances, 15 total samples

### Target Repositories

| # | Repository | Instance ID | Problem Statement |
|---|-----------|-------------|-------------------|
| 1 | `BurntSushi/ripgrep` | `BurntSushi__ripgrep-954` | Support colored output on Windows |
| 2 | `clap-rs/clap` | `clap-rs__clap-5527` | Builder API improvements (5830 chars) |
| 3 | `sharkdp/bat` | `sharkdp__bat-3075` | Syntax highlighting enhancement |
| 4 | `sharkdp/fd` | `sharkdp__fd-1162` | Search functionality improvement |
| 5 | `tokio-rs/tokio` | `tokio-rs__tokio-6462` | Async runtime fix |

## Results by Temperature

### T=0.2

| Instance | Attempt 1 | Patch Rate |
|----------|------------|------------|
| `ripgrep-954` | ❌ Error | 0/1 |
| `clap-5527` | ✅ 2,293 chars | 1/1 |
| `bat-3075` | ✅ 2,496 chars | 1/1 |
| `fd-1162` | ❌ Error | 0/1 |
| `tokio-6462` | ✅ 3,628 chars | 1/1 |

**Summary**: 3/5 samples produced patches (60%), total cost $2.17

### T=0.8

| Instance | Attempt 1 | Attempt 2 | Attempt 3 | Patch Rate |
|----------|------------|------------|------------|------------|
| `ripgrep-954` | ✅ 23,344 chars | ✅ 29,152 chars | ✅ 23,344 chars | 3/3 |
| `clap-5527` | ✅ 802 chars | ✅ 2,976 chars | ✅ 1,437 chars | 3/3 |
| `bat-3075` | ✅ 1,049 chars | ✅ 440 chars | ❌ Error | 2/3 |
| `fd-1162` | ✅ 3,547 chars | ⬚ Empty | ⬚ Empty | 1/3 |
| `tokio-6462` | ⬚ Empty | ✅ 10,227 chars | ✅ 11,630 chars | 2/3 |

**Summary**: 11/15 samples produced patches (73%), total cost $5.96

## Pass@K Metrics (Patch Generation)

> **Note**: These metrics use *patch generation* as the success criterion (did the model produce a non-empty `git diff`?), not functional correctness. A generated patch may or may not resolve the underlying issue.

### Per-Temperature Pass@K

| Configuration | Pass@1 | Pass@3 | Instances |
|----------------|----------------|----------------|----------------|
| **T=0.2** | 60.0% | N/A | 5 |
| **T=0.8** | 73.3% | 100.0% | 5 |
| **Combined** | 70.0% | 95.0% | 5 |

### Per-Instance Pass@K (Combined)

| Instance | n | c (patches) | Pass@1 | Pass@3 |
|----------|---|-------------|---------|---------|
| `ripgrep-954` | 4 | 3 | 75.0% | 100.0% |
| `clap-5527` | 4 | 4 | 100.0% | 100.0% |
| `bat-3075` | 4 | 3 | 75.0% | 100.0% |
| `fd-1162` | 4 | 1 | 25.0% | 75.0% |
| `tokio-6462` | 4 | 3 | 75.0% | 100.0% |

## Cost Analysis

| Temperature | Samples | Input Tokens | Output Tokens | Cost | Cost/Sample |
|--------------|--------------|--------------|--------------|--------------|--------------|
| T=0.2 | 5 | 3,478,052 | 26,033 | $2.17 | $0.43 |
| T=0.8 | 15 | 9,539,743 | 78,628 | $5.96 | $0.40 |
| **Total** | 20 | 13,017,795 | 104,661 | **$8.13** | $0.41 |

## Per-Instance Analysis

### `ripgrep-954` (BurntSushi/ripgrep)

- **Attempts**: 4
- **Patches generated**: 3/4 (75%)
- **Max patch size**: 29,152 chars
- **Total cost**: $2.03
- **Avg iterations**: 0.0

| Attempt | Temp | Patch | Chars | Cost | Iterations | Status |
|---------|------|-------|-------|------|------------|--------|
| 1 | T=0.2 | No | 0 | $0.49 | 0 | ❌ Error |
| 1 | T=0.8 | Yes | 23,344 | $0.38 | 0 | ✅ Patch |
| 2 | T=0.8 | Yes | 29,152 | $0.54 | 0 | ✅ Patch |
| 3 | T=0.8 | Yes | 23,344 | $0.61 | 0 | ✅ Patch |

### `clap-5527` (clap-rs/clap)

- **Attempts**: 4
- **Patches generated**: 4/4 (100%)
- **Max patch size**: 2,976 chars
- **Total cost**: $1.72
- **Avg iterations**: 0.0

| Attempt | Temp | Patch | Chars | Cost | Iterations | Status |
|---------|------|-------|-------|------|------------|--------|
| 1 | T=0.2 | Yes | 2,293 | $0.49 | 0 | ✅ Patch |
| 1 | T=0.8 | Yes | 802 | $0.44 | 0 | ✅ Patch |
| 2 | T=0.8 | Yes | 2,976 | $0.44 | 0 | ✅ Patch |
| 3 | T=0.8 | Yes | 1,437 | $0.36 | 0 | ✅ Patch |

### `bat-3075` (sharkdp/bat)

- **Attempts**: 4
- **Patches generated**: 3/4 (75%)
- **Max patch size**: 2,496 chars
- **Total cost**: $1.83
- **Avg iterations**: 0.0

| Attempt | Temp | Patch | Chars | Cost | Iterations | Status |
|---------|------|-------|-------|------|------------|--------|
| 1 | T=0.2 | Yes | 2,496 | $0.49 | 0 | ✅ Patch |
| 1 | T=0.8 | Yes | 1,049 | $0.46 | 0 | ✅ Patch |
| 2 | T=0.8 | Yes | 440 | $0.50 | 0 | ✅ Patch |
| 3 | T=0.8 | No | 0 | $0.38 | 0 | ❌ Error |

### `fd-1162` (sharkdp/fd)

- **Attempts**: 4
- **Patches generated**: 1/4 (25%)
- **Max patch size**: 3,547 chars
- **Total cost**: $0.47
- **Avg iterations**: 0.0

| Attempt | Temp | Patch | Chars | Cost | Iterations | Status |
|---------|------|-------|-------|------|------------|--------|
| 1 | T=0.2 | No | 0 | $0.00 | 0 | ❌ Error |
| 1 | T=0.8 | Yes | 3,547 | $0.34 | 0 | ✅ Patch |
| 2 | T=0.8 | No | 0 | $0.06 | 0 | ⬚ Empty |
| 3 | T=0.8 | No | 0 | $0.06 | 0 | ⬚ Empty |

### `tokio-6462` (tokio-rs/tokio)

- **Attempts**: 4
- **Patches generated**: 3/4 (75%)
- **Max patch size**: 11,630 chars
- **Total cost**: $2.07
- **Avg iterations**: 0.0

| Attempt | Temp | Patch | Chars | Cost | Iterations | Status |
|---------|------|-------|-------|------|------------|--------|
| 1 | T=0.2 | Yes | 3,628 | $0.69 | 0 | ✅ Patch |
| 1 | T=0.8 | No | 0 | $0.06 | 0 | ⬚ Empty |
| 2 | T=0.8 | Yes | 10,227 | $0.55 | 0 | ✅ Patch |
| 3 | T=0.8 | Yes | 11,630 | $0.76 | 0 | ✅ Patch |

## Temperature Comparison

### Patch Generation Rate by Instance

| Instance | T=0.2 Rate | T=0.8 Rate | Best Temp |
|----------|------------|------------|-----------|
| `ripgrep-954` | 0% | 100% | T=0.8 |
| `clap-5527` | 100% | 100% | T=0.2 |
| `bat-3075` | 100% | 67% | T=0.2 |
| `fd-1162` | 0% | 33% | T=0.8 |
| `tokio-6462` | 100% | 67% | T=0.2 |

## Failure Analysis

- **Samples with errors**: 3/20
- **Empty patches (no error)**: 3/20
- **Successful patches**: 14/20

### Error Breakdown

- **Max iterations reached**: 2
- **Connection/retry failures**: 1

## Key Findings

1. **Patch generation rate**: 14/20 (70%) across all configurations

2. **Easiest instance**: `clap-5527` (100% patch rate across 4 attempts)

3. **Hardest instance**: `fd-1162` (25% patch rate across 4 attempts)

4. **Temperature effect**: T=0.2 achieved 60% patch rate vs T=0.8 at 73%

5. **Cost efficiency**: $0.58 per patch generated

## Limitations

1. **Small sample**: 5 instances from the full 239-instance Multi-SWE-Bench Rust dataset
2. **No functional verification**: Patches were not tested against the eval harness due to Windows path-length constraints
3. **Infrastructure issues**: T=0.2 had 2/5 instances fail due to max-iterations and connection errors
4. **Single model**: No baseline comparison with other models

## Appendix: Raw Data

### All Samples

| Instance | Temp | Attempt | Patch Chars | Cost | Iterations | Status |
|----------|------|---------|-------------|------|------------|--------|
| `ripgrep-954` | 0.2 | 1 | 0 | $0.49 | 0 | ❌ Err |
| `ripgrep-954` | 0.8 | 1 | 23,344 | $0.38 | 0 | ✅ |
| `ripgrep-954` | 0.8 | 2 | 29,152 | $0.54 | 0 | ✅ |
| `ripgrep-954` | 0.8 | 3 | 23,344 | $0.61 | 0 | ✅ |
| `clap-5527` | 0.2 | 1 | 2,293 | $0.49 | 0 | ✅ |
| `clap-5527` | 0.8 | 1 | 802 | $0.44 | 0 | ✅ |
| `clap-5527` | 0.8 | 2 | 2,976 | $0.44 | 0 | ✅ |
| `clap-5527` | 0.8 | 3 | 1,437 | $0.36 | 0 | ✅ |
| `bat-3075` | 0.2 | 1 | 2,496 | $0.49 | 0 | ✅ |
| `bat-3075` | 0.8 | 1 | 1,049 | $0.46 | 0 | ✅ |
| `bat-3075` | 0.8 | 2 | 440 | $0.50 | 0 | ✅ |
| `bat-3075` | 0.8 | 3 | 0 | $0.38 | 0 | ❌ Err |
| `fd-1162` | 0.2 | 1 | 0 | $0.00 | 0 | ❌ Err |
| `fd-1162` | 0.8 | 1 | 3,547 | $0.34 | 0 | ✅ |
| `fd-1162` | 0.8 | 2 | 0 | $0.06 | 0 | ⬚ |
| `fd-1162` | 0.8 | 3 | 0 | $0.06 | 0 | ⬚ |
| `tokio-6462` | 0.2 | 1 | 3,628 | $0.69 | 0 | ✅ |
| `tokio-6462` | 0.8 | 1 | 0 | $0.06 | 0 | ⬚ |
| `tokio-6462` | 0.8 | 2 | 10,227 | $0.55 | 0 | ✅ |
| `tokio-6462` | 0.8 | 3 | 11,630 | $0.76 | 0 | ✅ |
