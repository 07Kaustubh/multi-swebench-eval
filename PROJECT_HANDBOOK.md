# Multi-SWE-Bench Rust Evaluation — Project Handbook

> **Substantive-only reference.** Covers what you built, what you found, and what matters. No setup logs or debugging history. Read this before any interview or discussion.

---

## What This Project Is

An end-to-end evaluation of **Kimi K2.5** (a frontier LLM) on **real-world Rust bug-fixing tasks** from the Multi-SWE-Bench dataset, using the OpenHands Agent SDK as the evaluation harness.

The agent reads a GitHub issue, navigates the codebase, and produces a patch — all autonomously inside a Docker container. The evaluation then runs the test suite to check if the patch actually fixes the bug.

---

## The Stack

| Layer | Technology |
|-------|-----------|
| **Model** | Kimi K2.5 via AWS Bedrock (`bedrock/moonshotai.kimi-k2.5`) |
| **Agent Framework** | OpenHands Agent SDK (CodeAct agent with file_editor + terminal tools) |
| **Benchmark** | Multi-SWE-Bench Rust — 239 instances across 10 repos (ByteDance-Seed) |
| **Evaluation** | Docker-based functional correctness harness (baseline → test patch → fix patch) |
| **Metrics** | Pass@K (Chen et al. 2021 unbiased estimator), patch generation rate, resolve rate |
| **Infrastructure** | Docker Desktop on Windows, Python 3.12, uv, PowerShell orchestration |

---

## What You Built

### 1. Evaluation Pipeline

A 4-stage pipeline following the Multi-SWE-Bench architecture:

**Stage 0 — Data**: Download from HuggingFace, filter to Rust, reformat into OpenHands-expected JSONL.

**Stage 1 — Docker**: Build 10 repo-specific Docker images (~3.7GB each) containing the repo source, Rust toolchain, and agent-server. Patched all 20 images with boto3 for Bedrock auth.

**Stage 2 — Inference**: Orchestrator spawns Docker containers, creates agents, runs conversations (up to 30 iterations), extracts `git diff` patches, saves structured output.

**Stage 3 — Evaluation**: Harness applies test patch (exposing the bug), then applies agent's fix patch, runs the full test suite, reports pass/fail/skip counts.

### 2. Pass@K Framework

- 4 temperature configs (T=0.0, 0.2, 0.5, 0.8)
- 18 single-instance samples + 20 multi-instance samples
- Unbiased Pass@K estimator implementation (327-line `pass_at_k.py`)
- PowerShell orchestrator for reproducible batch runs

### 3. Analysis Suite

11 Python analysis scripts generating 4 structured reports:
- **Trajectory analysis**: Tool usage patterns, reasoning progression, file access heatmaps
- **Failure taxonomy**: 6 failure mode categories with per-run classification
- **Temperature sensitivity**: Cost, edit willingness, token usage by temperature
- **Functional correctness**: Patch generation vs. resolve rate gap analysis

### 4. Infrastructure (9 Bug Fixes)

| Fix | What | Why It Matters |
|-----|------|----------------|
| MaxIterationsReached handler | Catch iteration exhaustion, preserve results | Without this, 80%+ of runs lost all data |
| UTF-8 encoding | Explicit encoding on all file I/O | Windows default codec can't handle LLM Unicode |
| Error output path | Use basename before .jsonl replacement | Directory names contain .jsonl, causing corruption |
| Worker hang (WebSocket) | Close conversation before returning | Workers blocked indefinitely on reconnect loop |
| base_commit checkout | Reset to buggy commit in container | Agent was starting from already-fixed HEAD |
| Docker ENTRYPOINT | Proper Dockerfile instead of docker commit | Commit overwrites entrypoint, containers won't start |
| Tag case sensitivity | Lowercase Docker tags | Dataset has mixed-case repo names, Docker is case-sensitive |
| version field crash | Defer Python-only field lookup | Rust instances don't have Python version metadata |
| git apply strictness | Replace with `patch --fuzz=5 -p1` | Valid patches rejected by strict git apply |

### 5. Windows Compatibility Layer

Stubbed `fcntl`, `termios`, `pty`, `tty` modules so the Linux-targeted OpenHands framework imports cleanly on Windows. Actual agent execution runs inside Linux Docker containers — stubs only needed for host-side orchestration.

---

## Key Results

### Patch Generation (20 multi-instance samples)

| Temperature | Samples | Patch Rate | Pass@1 | Pass@3 |
|-------------|---------|------------|--------|--------|
| T=0.2 | 5 | 60% | 60.0% | N/A |
| T=0.8 | 15 | 73% | 73.3% | 100.0% |
| **Combined** | **20** | **70%** | **70.0%** | **95.0%** |

### Functional Correctness (3 evaluable instances)

| Temperature | Resolve Rate | Pass@1 | Pass@3 |
|-------------|-------------|--------|--------|
| T=0.2 | 1/3 (33.3%) | 33.3% | N/A |
| T=0.8 | 0/3 (0%) | 0.0% | 0.0% |

### The 74pp Gap (Core Finding)

| Instance | Patches Generated | Functionally Resolved | Gap |
|----------|------------------|-----------------------|-----|
| bat-3075 | 75% | 33% | 42pp |
| clap-5527 | 100% | 0% | 100pp |
| tokio-6462 | 75% | 0% | 75pp |
| **Average** | **83%** | **9%** | **74pp** |

**Interpretation**: Generating a syntactically valid patch is easy (83%). Generating a patch that actually passes the test suite is hard (~9%). Patch generation rate is a misleading metric for LLM coding capability.

### Cost

| Scope | Runs | Total Cost | Per Sample |
|-------|------|-----------|-----------|
| Single-instance (18 runs) | 18 | $7.31 | $0.41 |
| Multi-instance (20 samples) | 20 | $8.13 | $0.41 |
| **Project total** | **39** | **$15.51** | **$0.40** |

T=0.8 costs 21% more than T=0.2 per run ($0.457 vs $0.378) due to longer completions (+96% tokens).

---

## Key Findings

### 1. Temperature: More Patches, Worse Quality

T=0.8 generates more patches (73% vs 60%) but the only successful functional resolve came from T=0.2 (bat-3075). Higher temperature produces more exploratory but less precise fixes.

### 2. Reproduction Loop Dominance

65% of agent actions are terminal commands. Across 16 active runs, 103 commands were reproduction attempts. The agent follows a rigid pattern: explore → build → try to reproduce → fail → try again → exhaust iterations.

### 3. No Explicit Completion

Zero runs called the `finish` tool. All terminated via MaxIterationsReached (30 iterations). The agent lacks a clear decision criterion for when to stop.

### 4. Pre-Existing Fix Contamination

The Docker image's repo HEAD already contained fixes. `git diff base_commit HEAD` captured pre-existing solutions, inflating single-instance results to 100%. This is a **general evaluation methodology problem** — benchmark images must guarantee the agent starts from the buggy commit.

### 5. Agent Self-Awareness

8/18 runs correctly recognized the fix already existed in HEAD. But none concluded decisively — they continued exploring instead of calling `finish`.

---

## Failure Mode Taxonomy

| Mode | Count | Description |
|------|-------|-------------|
| Reproduction loop | 6/18 | Stuck cycling test reproduction, no edits |
| Fix-aware but edits anyway | 6/18 | Recognized pre-existing fix, continued editing |
| SDK event mismatch | 2/18 | Tool calls embedded in text, not executed |
| Fix-aware, no action | 2/18 | Correct identification, didn't call finish |
| Exhaustion with edits | 1/18 | Made edits, ran out of iterations |
| Partial completion | 1/18 | Meaningful progress before limit |

---

## How Each Resume Bullet Is Substantiated

### "Designed and executed long-horizon task evaluations using custom OpenHands-based harnesses"

- 39 evaluation runs across 4 temperatures and 6 repositories
- Docker-based agent-server containers with 30-iteration agent conversations
- Custom trajectory analysis of 451 agent actions (tool usage, reasoning patterns, failure modes)
- 4 structured evaluation reports

### "Evaluated multiple model configurations and computed Pass@K metrics"

- 4 temperature configurations (T=0.0, 0.2, 0.5, 0.8)
- Pass@K computed at both patch-generation and functional-correctness levels
- Chen et al. (2021) unbiased estimator implementation
- Temperature sensitivity analysis with cost/quality tradeoffs

### "Built and maintained custom evaluation pipelines for reproducible benchmarking"

- 11 analysis scripts, PowerShell orchestrator, Docker management
- LLM config system supporting arbitrary temperature/parameter sweeps
- 9 upstream bug fixes enabling the pipeline to work on Windows
- boto3 patching automation for 20 Docker images

### "Analyzed failure modes in multi-step reasoning; summarized findings into customer-ready evaluation reports"

- 6-category failure taxonomy derived from 18-run trajectory analysis
- 74pp patch-generation-vs-resolve gap (the headline finding)
- Temperature impact on edit willingness (0% at T=0.0 → 60% at T=0.8)
- Pre-existing fix contamination methodology finding
- 4 publication-quality markdown reports with tables, metrics, and analysis

---

## Quick Reference: Explaining the Project (2 Minutes)

> I evaluated a frontier LLM — Kimi K2.5 — on its ability to autonomously fix real bugs in Rust open-source projects, using the Multi-SWE-Bench benchmark and OpenHands Agent SDK.
>
> The agent runs inside a Docker container with the buggy repository. It reads the GitHub issue, explores the codebase, runs commands, and produces a patch. I then run the project's test suite to check if the patch actually fixes the bug.
>
> I ran 39 evaluations across 4 temperature settings and 6 repositories. The key finding: the model generates valid-looking patches 70% of the time, but only 9% of those patches actually pass the test suite — a 74 percentage-point gap showing that patch generation is a poor proxy for real bug-fixing capability.
>
> I also built the infrastructure from scratch on Windows, fixing 9 bugs in the upstream evaluation framework, patching 20 Docker images for AWS Bedrock auth, implementing Pass@K metrics, and creating a trajectory analysis system that categorizes agent failure modes.

---

## Quick Reference: Explaining the Results (1 Minute)

> At temperature 0.2, the model successfully fixed 1 out of 3 evaluable Rust bugs — a syntax highlighting issue in the `bat` project where all 262 tests passed after the fix with zero regressions. At temperature 0.8, despite generating more patches, none resolved the issues — they introduced regressions or build failures.
>
> The most interesting finding is the 74-point gap between "produced a patch" and "patch actually works." Higher temperature increases the model's willingness to edit code (60% vs 0% at T=0.0) but decreases precision, producing patches with regressions.
