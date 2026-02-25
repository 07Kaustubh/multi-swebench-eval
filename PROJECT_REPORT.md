# Multi-SWE-Bench Rust Evaluation: Kimi K2.5 on OpenHands

## Project Summary

Designed and executed long-horizon task evaluations using custom OpenHands-based
harnesses to assess reasoning, planning, and tool-use capabilities of the
Kimi K2.5 frontier LLM on the **Multi-SWE-Bench Rust** benchmark dataset.

| Dimension | Detail |
|-----------|--------|
| **Model** | Kimi K2.5 (`bedrock/moonshotai.kimi-k2.5`) via AWS Bedrock |
| **Benchmark** | [Multi-SWE-Bench](https://github.com/ByteDance-Seed/Multi-SWE-bench) — Rust language subset |
| **Dataset Size** | 239 instances across 10 Rust repositories |
| **Harness** | [OpenHands Benchmarks](https://github.com/OpenHands/benchmarks) with Agent SDK v`b498a69` |
| **Infrastructure** | Docker-based agent-server containers on Windows/Docker Desktop |
| **Evaluation Type** | End-to-end code generation — read GitHub issue, produce fix patch |

---

## Architecture

```
┌──────────────────────────────────────────────────────┐
│                  Host (Windows)                      │
│                                                      │
│  run_infer.py  ──HTTP──►  Docker Container           │
│  (evaluation        ┌──────────────────────────┐     │
│   orchestrator)     │  eval-agent-server       │     │
│                     │  ┌──────────────────────┐│     │
│  .llm_config/       │  │  OpenHands Agent     ││     │
│  kimi-k2.5.json     │  │  + Kimi K2.5 LLM    ││     │
│                     │  │  + bash/file tools   ││     │
│                     │  └──────────────────────┘│     │
│                     │  /workspace/ripgrep/      │     │
│                     │  (repo under test)        │     │
│                     └──────────────────────────┘     │
│                                                      │
│  output.jsonl  ◄──  git diff (base_commit..HEAD)     │
└──────────────────────────────────────────────────────┘
```

---

## Instance Details: BurntSushi/ripgrep#2626

| Field | Value |
|-------|-------|
| **Instance ID** | `BurntSushi__ripgrep-2626` |
| **Repository** | [BurntSushi/ripgrep](https://github.com/BurntSushi/ripgrep) |
| **Issue** | Unrecognized style attribute error reporting |
| **Base Commit** | `7099e174acbcbd940f57e4ab4913fee4040c826e` |
| **F2P Test** | `regression::r428_unrecognized_style` |
| **P2P Tests** | 289 tests across regression, feature, misc, json suites |
| **Docker Image** | `ghcr.io/openhands/eval-agent-server:b498a69-burntsushi_m_ripgrep-base-source-minimal` |

### Test Details

The F2P regression test verifies that the error message includes the flag context:
```
error parsing flag --colors: unrecognized style attribute ''. Choose from:
nobold, bold, nointense, intense, nounderline, underline.
```

The fix ensures that when an invalid style attribute is provided to `--colors`,
the error message includes which flag caused the parsing failure (`--colors`),
rather than showing just the raw parsing error without context.

### Pilot Run Metrics

| Metric | Value |
|--------|-------|
| **Total LLM Calls** | 11 |
| **Prompt Tokens** | 105,181 |
| **Completion Tokens** | 546 |
| **Avg Response Latency** | 9.3s |
| **Total Cost** | $0.065 |
| **Max Iterations** | 30 |
| **Tool Calls Used** | 29 (of 30 allowed) |
| **Conversation Events** | 67 |
| **Patch Produced** | Yes (non-empty, 861KB) |
| **Files Changed** | 104 (including repo version diff) |

---

## Pass@K Evaluation Results

### Experimental Design

To evaluate consistency and temperature sensitivity, 18 inference runs were
conducted on the single instance (`BurntSushi__ripgrep-2626`) across 4 temperatures:

| Temperature | Runs | Purpose |
|-------------|------|---------|
| T=0.0 | 2 | Deterministic baseline |
| T=0.2 | 6 | Near-deterministic (includes pilot) |
| T=0.5 | 5 | Moderate exploration |
| T=0.8 | 5 | High exploration |

All runs used `max_iterations=30`, `max_attempts=1`, Agent SDK `b498a69`.

### Resolution Results

| Temperature | Runs | F2P Passed | Resolved | Pass@1 | Pass@5 |
|-------------|------|------------|----------|--------|--------|
| T=0.0 | 2 | 2/2 | 2/2 | 1.0000 | — |
| T=0.2 | 6 | 6/6 | 6/6 | 1.0000 | 1.0000 |
| T=0.5 | 5 | 5/5 | 5/5 | 1.0000 | 1.0000 |
| T=0.8 | 5 | 5/5 | 5/5 | 1.0000 | 1.0000 |
| **All** | **18** | **18/18** | **18/18** | **1.0000** | **1.0000** |

Pass@K computed using the Chen et al. (2021) unbiased estimator:
$$\text{Pass@k} = 1 - \frac{\binom{n-c}{k}}{\binom{n}{k}}$$

### Cost & Token Metrics

| Run | T | Cost | Prompt Tokens | Completion | Actions | MaxIter |
|-----|---|------|---------------|------------|---------|--------|
| single-instance | 0.2 | $0.065 | 105,181 | 546 | 0 | No |
| t00-s1 | 0.0 | $0.411 | 666,945 | 3,457 | 29 | Yes |
| t00-s2 | 0.0 | $0.436 | 700,806 | 5,123 | 29 | Yes |
| t02-s1 | 0.2 | $0.453 | 741,247 | 2,736 | 30 | Yes |
| t02-s2 | 0.2 | $0.391 | 634,044 | 3,404 | 29 | Yes |
| t02-s3 | 0.2 | $0.450 | 728,276 | 4,416 | 29 | Yes |
| t02-s4 | 0.2 | $0.484 | 784,234 | 4,530 | 30 | Yes |
| t02-s5 | 0.2 | $0.424 | 689,132 | 3,398 | 29 | Yes |
| t05-s1 | 0.5 | $0.065 | 105,265 | 503 | 0 | No |
| t05-s2 | 0.5 | $0.468 | 761,947 | 3,653 | 29 | Yes |
| t05-s3 | 0.5 | $0.497 | 803,760 | 4,862 | 30 | Yes |
| t05-s4 | 0.5 | $0.477 | 767,582 | 5,370 | 30 | Yes |
| t05-s5 | 0.5 | $0.406 | 657,589 | 3,665 | 29 | Yes |
| t08-s1 | 0.8 | $0.468 | 760,710 | 3,796 | 29 | Yes |
| t08-s2 | 0.8 | $0.428 | 692,742 | 4,035 | 29 | Yes |
| t08-s3 | 0.8 | $0.283 | 453,054 | 3,657 | 11 | No |
| t08-s4 | 0.8 | $0.605 | 938,088 | 13,897 | 29 | Yes |
| t08-s5 | 0.8 | $0.503 | 809,946 | 5,701 | 30 | Yes |
| **Total** | | **$7.31** | **11,800,548** | **76,749** | | |
| **Average** | | **$0.41** | **655,586** | **4,264** | | |

### Per-Temperature Cost Analysis

| Temp | Runs | Avg Cost | Avg Prompt Tokens | Avg Completion | MaxIter % |
|------|------|----------|-------------------|----------------|----------|
| 0.0 | 2 | $0.423 | 683,876 | 4,290 | 100% |
| 0.2 | 6 | $0.378 | 613,686 | 3,172 | 83% |
| 0.5 | 5 | $0.383 | 619,229 | 3,611 | 80% |
| 0.8 | 5 | $0.457 | 730,908 | 6,217 | 80% |

**Key observations:**
- Higher temperature (T=0.8) correlates with higher cost (+21% vs T=0.2)
- Completion tokens increase significantly at T=0.8 (6,217 avg vs 3,172 at T=0.2)
- 80–100% of runs exhaust the 30-iteration limit
- Two runs (single-instance, t05-s1) completed in 0 actions — agent may have
  terminated early without taking meaningful actions

### Patch Diversity Analysis

| Patch Hash | Occurrences | Runs |
|------------|-------------|------|
| `e0ec2316d269` | 13 | single-instance, t00-s1/s2, t02-s1/s2, t05-s1/s2/s3/s5, t08-s1/s2/s4/s5 |
| `bd02752416c7` | 1 | t02-s3 |
| `b615b76e3720` | 1 | t02-s4 |
| `b88c0005d882` | 1 | t02-s5 |
| `eb172d123aa8` | 1 | t05-s4 |
| `9452fa172a35` | 1 | t08-s3 |

13/18 runs produced **identical patches** (~861,621 bytes). The 5 variant patches
include additional files created by the agent (test scripts, modified source).

---

## Critical Methodology Finding

> **The 100% resolution rate is an artifact of the evaluation setup, not a measure
> of agent problem-solving capability.**

### Root Cause

The Docker image's repository HEAD (`5fbc4fe`) already contains the fix for
`ripgrep #2626`. The `git_patch` captured by `run_infer.py` uses
`git diff base_commit HEAD`, which captures the **full repository history**
between the base commit and HEAD — inherently including the pre-existing fix.

### Evidence

1. **13/18 patches are identical** to the fresh container's `git diff base_commit HEAD`
2. The test_patch **doesn't even apply** at HEAD (conflicts on all 5 files)
3. The F2P test (`regression::r428_unrecognized_style`) **passes at HEAD without
   any agent modifications**
4. The 5 variant patches contain only **unrelated agent additions** (test scripts,
   broken pipe experiments) that don't affect the F2P test

### What This Validates vs. What It Does Not

| Validates | Does NOT Validate |
|-----------|-------------------|
| End-to-end inference pipeline | Agent's code repair ability |
| Docker evaluation infrastructure | Quality of agent-generated fixes |
| Multi-temperature Pass@K framework | Temperature sensitivity of fix quality |
| AWS Bedrock + Kimi K2.5 integration | Model's Rust comprehension |
| Windows host → Linux container bridge | Patch correctness vs baseline |

### Required Fixes for Valid Evaluation

1. **Reset to base_commit**: The agent should start from the buggy state, not HEAD
2. **Capture agent-only changes**: Use `git diff HEAD` (working tree) instead of
   `git diff base_commit HEAD` (full history)
3. **Verify test_patch applies**: The test_patch must apply cleanly after the
   agent's fix for evaluation to be meaningful

---

## Infrastructure & Engineering Contributions

### 1. Windows Compatibility Layer (`_win_compat.py`)

Created a compatibility shim that stubs Linux-only modules (`fcntl`, `termios`,
`pty`, `tty`) so the OpenHands evaluation framework can run on Windows. The
actual agent execution happens inside Docker containers (Linux), so the stubs
only need to allow import-time module resolution.

### 2. Docker Image Pipeline

Built 10 Docker eval-agent-server images for all Rust repositories in the
Multi-SWE-bench dataset:

| Repository | Tag |
|-----------|-----|
| BurntSushi/ripgrep | `b498a69-burntsushi_m_ripgrep-base-source-minimal` |
| clap-rs/clap | `b498a69-clap-rs_m_clap-base-source-minimal` |
| sharkdp/bat | `b498a69-sharkdp_m_bat-base-source-minimal` |
| sharkdp/fd | `b498a69-sharkdp_m_fd-base-source-minimal` |
| serde-rs/serde | `b498a69-serde-rs_m_serde-base-source-minimal` |
| rayon-rs/rayon | `b498a69-rayon-rs_m_rayon-base-source-minimal` |
| nushell/nushell | `b498a69-nushell_m_nushell-base-source-minimal` |
| tokio-rs/bytes | `b498a69-tokio-rs_m_bytes-base-source-minimal` |
| tokio-rs/tokio | `b498a69-tokio-rs_m_tokio-base-source-minimal` |
| tokio-rs/tracing | `b498a69-tokio-rs_m_tracing-base-source-minimal` |

### 3. boto3 Patching (`scripts/patch_docker_boto3.py`)

All Docker images were patched to include `boto3` for AWS Bedrock LLM API access,
since the base images don't include AWS SDK dependencies.

### 4. MaxIterationsReached Fix (`benchmarks/multiswebench/run_infer.py`)

Fixed a critical issue where the evaluation framework treated
`MaxIterationsReached` as a fatal error requiring retry, discarding the agent's
work. The fix catches this specific error and still extracts the git diff,
allowing partial results to be preserved even when the agent doesn't explicitly
call the `finish` tool within the iteration limit.

### 5. Worker Hang Fix — `conversation.close()` (`benchmarks/multiswebench/run_infer.py`)

After the Docker container stops, the WebSocket client in `RemoteConversation`
kept retrying reconnection indefinitely, hanging the worker process. Fixed by
explicitly calling `conversation.close()` before returning from
`evaluate_instance()`. Events and metrics must be captured BEFORE close since
the conversation object becomes unusable after.

### 6. UTF-8 Encoding Fix (`benchmarks/utils/evaluation.py`, `evaluation_utils.py`)

Fixed Windows encoding issues where `charmap` codec (default on Windows) couldn't
encode Unicode characters in conversation history. All file I/O operations now
explicitly use `encoding="utf-8"`.

### 7. Error Output Path Fix (`benchmarks/utils/evaluation_utils.py`)

Fixed a bug where `output_path.replace(".jsonl", "_errors.jsonl")` would replace
the first `.jsonl` occurrence in the path (which could be in a directory name),
not the filename. Changed to use `os.path.basename()` for the replacement.

### 8. Docker Evaluation Harness (`scripts/evaluate_fast_v2.py`)

Built a single-container evaluator that efficiently tests all 18 patches
sequentially, with incremental builds and test_patch application. The evaluator:
- Identifies baseline vs variant patches via hash comparison
- Tests the baseline once and applies results to all 13 identical runs
- Tests each variant individually with incremental diff extraction
- Computes per-temperature Pass@K using the Chen et al. (2021) estimator

### 9. Pass@K Pipeline (`scripts/run_pass_at_k.ps1`)

PowerShell orchestrator that runs all 18 inference samples sequentially across
4 temperatures with automatic retry prevention (`--max-attempts 1`).

---

## Repositories in Multi-SWE-Bench Rust Dataset

| Repository | Instances | Description |
|-----------|-----------|-------------|
| BurntSushi/ripgrep | ~30 | Fast regex search tool |
| clap-rs/clap | ~40 | CLI argument parser |
| sharkdp/bat | ~15 | Cat clone with syntax highlighting |
| sharkdp/fd | ~10 | Fast file finder |
| serde-rs/serde | ~25 | Serialization framework |
| rayon-rs/rayon | ~15 | Data parallelism library |
| nushell/nushell | ~50 | Modern shell |
| tokio-rs/bytes | ~10 | Byte buffer utilities |
| tokio-rs/tokio | ~30 | Async runtime |
| tokio-rs/tracing | ~14 | Structured logging |
| **Total** | **239** | |

---

## Configuration

### LLM Configs

Four temperature configurations were used:

| Config File | Temperature | Purpose |
|-------------|-------------|--------|
| `.llm_config/kimi-k2.5-t0.0.json` | 0.0 | Deterministic |
| `.llm_config/kimi-k2.5.json` | 0.2 | Near-deterministic |
| `.llm_config/kimi-k2.5-t0.5.json` | 0.5 | Moderate sampling |
| `.llm_config/kimi-k2.5-t0.8.json` | 0.8 | High sampling |

Common parameters across all configs:

```json
{
    "model": "bedrock/moonshotai.kimi-k2.5",
    "aws_region_name": "us-east-1",
    "max_input_tokens": 262144,
    "max_output_tokens": 32768,
    "stream": false,
    "native_tool_calling": false,
    "reasoning_effort": "none",
    "force_string_serializer": true,
    "disable_stop_word": true,
    "drop_params": true,
    "modify_params": true,
    "caching_prompt": true
}
```

### Inference Command

```bash
python run_infer .llm_config/kimi-k2.5.json \
  --dataset benchmarks/multiswebench/data/single_instance.jsonl \
  --split test --lang rust \
  --workspace docker \
  --max-iterations 30 \
  --n-limit 1 \
  --note single-instance \
  --num-workers 1 \
  --max-attempts 1
```

---

## Challenges & Lessons Learned

1. **Docker Container Stability on Windows**: Docker Desktop containers
   occasionally became unreachable (`WinError 10061: connection refused`)
   after the host machine entered sleep mode. Mitigation: disable Windows
   sleep during evaluation runs.

2. **MaxIterationsReached vs Actual Failures**: The framework incorrectly
   treated iteration exhaustion as a runtime failure, triggering unnecessary
   retries and discarding the agent's partial work. Fixed by catching
   the specific error and extracting the diff anyway.

3. **WebSocket Worker Hang**: After Docker container shutdown, the WebSocket
   reconnection loop in `RemoteConversation` prevents the worker process
   from exiting. Must explicitly call `conversation.close()` and capture
   metrics beforehand.

4. **Windows Encoding**: Default Windows encoding (`cp1252`) cannot handle
   Unicode characters in LLM outputs. All file I/O upgraded to UTF-8.

5. **Pre-existing Fix in Container**: The Docker image's repo HEAD already
   contains the fix, causing `git diff base_commit HEAD` to always include
   the solution. This is a fundamental evaluation setup issue — the agent's
   work environment must start from the buggy base commit for meaningful
   evaluation.

6. **Token Efficiency vs Cost**: With `native_tool_calling: false`, context
   grows rapidly through tool output accumulation (avg 655K prompt tokens
   per run). Higher temperatures increase completion tokens (+96% from
   T=0.2 to T=0.8), directly impacting cost.

7. **Large Patch Sizes**: The git diff between `base_commit` and HEAD includes
   all repository changes (~104 files, 861KB), not just the agent's edits.
   This masks whether the agent made meaningful changes.

---

## Project Deliverables

| Deliverable | Path | Status |
|-------------|------|--------|
| Inference pipeline (Windows) | `benchmarks/multiswebench/run_infer.py` | Complete |
| Docker image builder | `benchmarks/multiswebench/build_images.py` | 10 images built |
| Windows compat layer | `_win_compat.py`, `sitecustomize.py` | Working |
| Pass@K runner | `scripts/run_pass_at_k.ps1` | 18/18 completed |
| Docker evaluator | `scripts/evaluate_fast_v2.py` | All evaluated |
| Metrics analysis | `scripts/comprehensive_metrics.py` | Report generated |
| LLM configs (4 temps) | `.llm_config/kimi-k2.5*.json` | Created |
| Single instance dataset | `benchmarks/multiswebench/data/single_instance.jsonl` | Rebuilt with test data |
| Evaluation results | `eval_outputs/.../eval_results_all.json` | Saved |
| Project report | `PROJECT_REPORT.md` | This document |

---

## Next Steps

- [x] Run with multiple temperature settings (0.0, 0.2, 0.5, 0.8) for Pass@K
- [ ] Fix evaluation setup: reset repo to base_commit before agent starts
- [ ] Use `git diff HEAD` to capture only agent-generated changes
- [ ] Re-run Pass@K evaluation to measure actual agent capability
- [ ] Scale to full 239-instance Rust dataset
- [ ] Compare against published baselines (GPT-4, Claude, etc.)
- [ ] Set up Linux evaluation environment for native test harness
- [ ] Implement failure mode analysis across all instances

---

## Tools & Technologies

- **Python 3.12** with `uv` package manager
- **Docker Desktop** for containerized agent execution
- **AWS Bedrock** for LLM API access (Kimi K2.5)
- **OpenHands Agent SDK** (`software-agent-sdk` v`b498a69`)
- **Multi-SWE-Bench** evaluation framework
- **PowerShell 5.1** for orchestration scripts
- **Pydantic** for data validation
- **litellm** for LLM provider abstraction
