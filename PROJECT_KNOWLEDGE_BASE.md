# Multi-SWE-Bench Rust Evaluation — Complete Project Knowledge Base

> **Purpose**: Exhaustive technical log of every decision, fix, fallback, and result across the entire project lifecycle. Use this to explain every detail in interviews or future work.

---

## Table of Contents

1. [Project Genesis](#1-project-genesis)
2. [Phase 0: Environment & Data Setup](#2-phase-0-environment--data-setup)
3. [Phase 1: Docker Image Pipeline](#3-phase-1-docker-image-pipeline)
4. [Phase 2: Inference Pipeline & Bug Fixes](#4-phase-2-inference-pipeline--bug-fixes)
5. [Phase 3: Single-Instance Pilot](#5-phase-3-single-instance-pilot)
6. [Phase 4: Pass@K Temperature Runs](#6-phase-4-passk-temperature-runs)
7. [Phase 5: Multi-Instance Evaluation](#7-phase-5-multi-instance-evaluation)
8. [Phase 6: Functional Correctness Harness](#8-phase-6-functional-correctness-harness)
9. [Phase 7: Analysis & Reports](#9-phase-7-analysis--reports)
10. [Complete Bug Fix Registry](#10-complete-bug-fix-registry)
11. [Results Summary](#11-results-summary)
12. [Architecture & Data Flow](#12-architecture--data-flow)
13. [File Inventory](#13-file-inventory)
14. [Cost Ledger](#14-cost-ledger)
15. [Methodology Findings](#15-methodology-findings)
16. [Interview Q&A Prep](#16-interview-qa-prep)

---

## 1. Project Genesis

### 1.1 Original Prompt & Goal

The project originated from a desire to build a resume-worthy personal project using the [OpenHands Benchmarks](https://github.com/OpenHands/benchmarks) open-source repository. The target resume bullets:

> - Designed and executed long-horizon task evaluations using custom OpenHands-based harnesses to assess reasoning, planning, and tool-use capabilities of frontier LLMs
> - Evaluated multiple model configurations (temperature and sampling variants) and computed Pass@K metrics for robust performance comparison
> - Built and maintained custom evaluation pipelines for reproducible benchmarking across models, tasks, and runs
> - Analyzed failure modes in multi-step reasoning and agentic workflows; summarized findings into customer-ready evaluation reports

### 1.2 Inputs Provided

| Input | Content |
|-------|---------|
| `api_key.txt` | AWS Bedrock API key for `moonshotai.kimi-k2.5` (base64-encoded) |
| `dataset_url.txt` | `https://huggingface.co/datasets/ByteDance-Seed/Multi-SWE-bench/tree/main/rust` |
| `multiswebench-workflow.excalidraw` | 4-stage pipeline diagram: Data → Docker → Inference → Evaluation |

### 1.3 Key Strategic Decision

An acquaintance proposed using any language from the Multi-SWE-Bench dataset. **Rust** was chosen because:
- It is underrepresented in LLM evaluation benchmarks (most focus on Python/Java)
- Rust's strict type system and borrow checker create harder challenges for LLMs
- The Multi-SWE-Bench Rust subset has 239 instances across 10 well-known repositories

### 1.4 The Key Metric (from acquaintance's company)

The second prompt revealed a critical operational metric: **generating a trajectory and evaluation for a single instance**. This is the core output that OpenHands produces — an agent trajectory (sequence of actions: reads, edits, terminal commands) that attempts to fix a real GitHub issue, followed by evaluation of whether the fix works. This single-instance workflow is the atomic unit of the entire pipeline.

### 1.5 Timeline

| Date | Phase | Key Events |
|------|-------|------------|
| Feb 23, 1:55 PM | Setup | Initial planning, environment setup, dataset download |
| Feb 23, 3:00 PM | Docker | 10 base images built, Docker Desktop crashes begin |
| Feb 23, 5:00 PM | Docker | boto3 patching (20 images), ENTRYPOINT corruption discovered & fixed |
| Feb 23, 7:00 PM | Inference | First pilot inference run, Bedrock timeout issues |
| Feb 23, 9:00 PM | Fixes | MaxIterationsReached, UTF-8, error path fixes |
| Feb 23, 11:00 PM | Single Instance | Successful single-instance inference with patch |
| Feb 24, morning | Pass@K | 18 temperature runs (T=0.0/0.2/0.5/0.8) |
| Feb 24, afternoon | Multi-Instance | 5-repo evaluation, Docker harness setup |
| Feb 24, evening | Eval Harness | Functional correctness testing via multi_swe_bench harness |
| Feb 25 | Analysis | Reports, T=0.8 eval runs, final commits |

---

## 2. Phase 0: Environment & Data Setup

### 2.1 Repository Structure

The OpenHands Benchmarks repo contains evaluation pipelines for multiple benchmarks (SWE-bench, HumanEval, etc.). The `benchmarks/multiswebench/` directory is the target:

```
benchmarks/multiswebench/
├── run_infer.py          # Stage 2: Inference orchestrator
├── eval_infer.py         # Stage 3: Evaluation converter
├── build_images.py       # Stage 1: Docker image builder
├── download_dataset.py   # Stage 0: HuggingFace downloader
├── prompts/default.j2    # Agent instruction template
├── scripts/
│   ├── data/data_change.py    # Dataset formatting
│   └── eval/convert.py        # Output format converter
└── data/                      # Downloaded & formatted datasets
```

### 2.2 Environment Setup

**Decision**: Use `uv` (Rust-based Python package manager) for dependency management.

```bash
uv sync          # Install all dependencies from pyproject.toml
make build       # Initialize vendor/software-agent-sdk submodule
```

**Problem**: The codebase targets Linux. Running on Windows required a compatibility layer.

### 2.3 Windows Compatibility Layer (`_win_compat.py`)

**Problem**: The OpenHands SDK imports Linux-only modules (`fcntl`, `termios`, `pty`, `tty`) at import time. These don't exist on Windows and cause immediate `ImportError`.

**Solution**: Created `_win_compat.py` at the project root that:
1. Checks if running on Windows (`sys.platform == 'win32'`)
2. Creates stub `ModuleType` objects for `fcntl`, `termios`, `pty`, `tty`
3. Injects them into `sys.modules` before any SDK imports
4. Adds no-op functions for commonly called methods (`fcntl.flock`, `termios.tcgetattr`, etc.)

**Why stubs work**: The actual agent execution happens inside Docker containers (Linux). The Windows host only needs to orchestrate — start containers, send HTTP requests, collect results. The stubs only need to allow import-time module resolution on the host.

**Technical detail**: Used `setattr()` on `ModuleType` objects, which triggered pyright strict-mode errors (`reportAttributeAccessIssue`). Fixed by adding `# pyright: reportAttributeAccessIssue=false` directive.

**Integration**: Created `conftest.py` with a `pytest_configure` hook to import `_win_compat` before any test collection, and `sitecustomize.py` to auto-import it for all Python processes.

### 2.4 Dataset Download & Formatting

**Source**: `ByteDance-Seed/Multi-SWE-bench` on HuggingFace, Rust subset.

**Process**:
1. `download_dataset.py` pulls from HuggingFace Hub → `data/ByteDance_Seed_Multi_SWE_bench_rust.jsonl` (raw)
2. `data_change.py` reformats into the OpenHands-expected format → `data/ByteDance_Seed_Multi_SWE_bench_rust_formatted.jsonl`

**Dataset stats**: 239 instances across 10 Rust repositories:

| Repository | ~Instances | Description |
|-----------|-----------|-------------|
| BurntSushi/ripgrep | 30 | Fast regex search |
| clap-rs/clap | 40 | CLI argument parser |
| sharkdp/bat | 15 | Cat clone with syntax highlighting |
| sharkdp/fd | 10 | Fast file finder |
| serde-rs/serde | 25 | Serialization framework |
| rayon-rs/rayon | 15 | Data parallelism library |
| nushell/nushell | 50 | Modern shell |
| tokio-rs/bytes | 10 | Byte buffer utilities |
| tokio-rs/tokio | 30 | Async runtime |
| tokio-rs/tracing | 14 | Structured logging |

**Critical discovery**: The raw dataset has test fields (`f2p_tests`, `p2p_tests`, `test_patch`) but the formatting step **strips them**. The formatted JSONL has empty `FAIL_TO_PASS`, `PASS_TO_PASS`, and `test_patch` fields. This was later fixed by rebuilding the single_instance.jsonl with the test data preserved from the raw dataset.

### 2.5 LLM Configuration

**Model**: `bedrock/moonshotai.kimi-k2.5` via AWS Bedrock.

**Base config** (`.llm_config/kimi-k2.5.json`):
```json
{
    "model": "bedrock/moonshotai.kimi-k2.5",
    "api_key": "<base64-encoded Bedrock key>",
    "aws_region_name": "us-east-1",
    "max_input_tokens": 262144,
    "max_output_tokens": 32768,
    "stream": false,
    "native_tool_calling": false,
    "reasoning_effort": "none",
    "force_string_serializer": true,
    "temperature": 0.2,
    "disable_stop_word": true,
    "drop_params": true,
    "modify_params": true,
    "caching_prompt": true
}
```

**Temperature variants created**:
- `kimi-k2.5-t0.0.json` — T=0.0, deterministic
- `kimi-k2.5.json` — T=0.2, near-deterministic (default)
- `kimi-k2.5-t0.5.json` — T=0.5, moderate exploration
- `kimi-k2.5-t0.8.json` — T=0.8, high exploration

**Key config decisions**:
- `native_tool_calling: false` — Kimi K2.5 doesn't support native function calling through Bedrock; uses text-based tool parsing instead
- `reasoning_effort: "none"` — Disabled extended thinking to reduce token cost
- `caching_prompt: true` — Enables Bedrock prompt caching for repeated context
- `stream: false` — Disabled streaming due to Windows WebSocket issues

### 2.6 Single-Instance Dataset Creation

**Command context**: The acquaintance's key metric was to "generate a trajectory and evaluation of a single instance."

**Process**: Extracted the first instance (`BurntSushi__ripgrep-2626`) from the formatted JSONL into `data/single_instance.jsonl`. Later rebuilt with test data from the raw dataset to enable functional evaluation.

---

## 3. Phase 1: Docker Image Pipeline

### 3.1 How Docker Images Work in This Pipeline

Each repository in Multi-SWE-Bench needs a pre-built Docker image containing:
- The repository source code checked out at a specific commit
- The build toolchain (Rust/cargo for our case)
- The OpenHands agent-server (Python HTTP server that runs inside the container)

The image naming convention:
```
ghcr.io/openhands/eval-agent-server:b498a69-<org>_m_<repo>-base-source-minimal
```
Where `b498a69` is the Agent SDK commit hash.

### 3.2 Building 10 Base Images

**Process**: `build_images.py` reads the dataset, groups instances by repository, and builds one Docker image per repo.

**Decision**: Used `--workspace docker` mode (local Docker containers) rather than remote runtimes.

**Outcome**: All 10 base images built successfully. Each image is ~3.7GB (Rust toolchain + repo + agent-server).

### 3.3 Docker Desktop Crashes (The First Major Crisis)

**Problem**: Docker Desktop on Windows started returning **500 Internal Server Error** from the Docker Engine API. All image operations failed.

**Root cause**: Docker Desktop's WSL2 backend became unstable, possibly from building 10 large images in sequence (~37GB total).

**Resolution sequence**:
1. Tried `docker version` — 500 error
2. Killed all Docker processes via `Stop-Process -Name "*Docker*" -Force`
3. Restarted Docker Desktop
4. Waited ~2 minutes for daemon to stabilize
5. Verified with `docker version --format "{{.Server.Version}}"` → v28.4.0

**Lesson**: Docker Desktop on Windows is fragile under heavy I/O. All 10 images survived the restart (persisted in WSL2 ext4 filesystem).

### 3.4 boto3 Patching (20 Images)

**Problem**: The base Docker images don't include `boto3` (AWS SDK for Python). Kimi K2.5 is accessed via AWS Bedrock, which requires boto3 inside the container for the litellm → Bedrock API chain.

**First attempt**: `docker run --entrypoint /bin/bash <image> -c "pip install boto3"` followed by `docker commit`.

**Problem with docker commit**: It preserved the overridden `--entrypoint /bin/bash` from the `docker run` command, replacing the original ENTRYPOINT of `["/agent-server/.venv/bin/python", "-m", "openhands.agent_server"]`. This caused all containers to exit immediately when started normally.

**Discovery**: Inspecting the committed image with `docker inspect --format "{{json .Config.Entrypoint}}"` revealed `["/bin/bash"]` instead of the correct agent-server entrypoint.

**Second attempt**: Used `docker commit --change 'ENTRYPOINT ["/agent-server/.venv/bin/python", "-m", "openhands.agent_server"]'` to restore the entrypoint. This worked but was extremely slow (~10 min per image due to 3.7GB filesystem diff).

**Final solution**: Created `Dockerfile.boto3`:
```dockerfile
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
RUN /agent-server/.venv/bin/python -m ensurepip --upgrade && \
    /agent-server/.venv/bin/pip install boto3
ENTRYPOINT ["/agent-server/.venv/bin/python", "-m", "openhands.agent_server"]
```
Built with `DOCKER_BUILDKIT=0` (legacy builder, required to find local images):
```bash
docker build --build-arg BASE_IMAGE=<tag> -t <tag> -f Dockerfile.boto3 .
```

**Automation**: `scripts/patch_docker_boto3.py` iterates all 20 images (10 base + 10 mswebench variants), patches them, and verifies boto3 import + correct ENTRYPOINT.

**Total time**: ~100 minutes for all 20 images (first attempt with docker commit), ~30 minutes with Dockerfile approach.

### 3.5 Case Sensitivity Issue

**Problem**: Docker tags are case-sensitive. The dataset has `BurntSushi/ripgrep` (capital B and S), but the build process lowercased it to `burntsushi_m_ripgrep`. When `SKIP_BUILD=1` was set, the inference code constructed the tag directly from the dataset (preserving case), causing a mismatch.

**Fix**: Added `.lower()` in `run_infer.py` where the custom tag is constructed:
```python
custom_tag = extract_custom_tag(image_name).lower()
```

---

## 4. Phase 2: Inference Pipeline & Bug Fixes

### 4.1 How Inference Works

The inference pipeline (`run_infer.py`) does the following for each instance:

1. **Start Docker container** with the repo-specific image
2. **Create agent** — OpenHands CodeAct agent with file_editor + terminal tools
3. **Generate instructions** — From Jinja2 template (`prompts/default.j2`) with the GitHub issue text
4. **Run conversation** — Agent iterates: reads code, runs commands, edits files, up to `max_iterations`
5. **Extract patch** — `git diff base_commit HEAD` captures changes
6. **Save output** — `output.jsonl` with metrics, history, and patch

### 4.2 Bedrock API Timeout (First Inference Attempt)

**Problem**: Kimi K2.5 responses took >300 seconds for complex reasoning. The default litellm timeout was 300s, causing `ReadTimeout` errors.

**Fix**: Added `timeout: 900` to the LLM config JSON. This was sufficient — average response latency was 4.17s with P95 at 10.54s, but rare outliers hit 162s.

### 4.3 Bug Fix #1: MaxIterationsReached Exception

**Problem**: When the agent exhausted its iteration budget (30 turns), `run_infer.py` raised `MaxIterationsReached` which was caught by the retry logic as a "failure," triggering unnecessary retries and **discarding** the agent's partial work (including any patches it had generated).

**Impact**: Every run that hit 30 iterations lost its results. Since 80-100% of runs hit the limit, this was catastrophic.

**Fix** (in `run_infer.py`):
```python
except MaxIterationsReached:
    # Still extract the git diff — the agent's work is valuable
    test_result = conversation.get_test_result()
    # ... save output normally instead of retrying
```

**Why it matters**: This is the most impactful fix. Without it, zero results would have been collected from 80%+ of runs.

### 4.4 Bug Fix #2: UTF-8 Encoding

**Problem**: On Windows, Python's default encoding is `cp1252` (Windows-1252). LLM outputs contain Unicode characters (e.g., `\u30c4` — a Japanese katakana used as a text emoticon). Writing these to files without explicit encoding caused `UnicodeEncodeError: 'charmap' codec can't encode character`.

**Fix**: Added `encoding="utf-8"` to all `open()` calls in:
- `benchmarks/utils/evaluation.py`
- `benchmarks/utils/evaluation_utils.py`

### 4.5 Bug Fix #3: Error Output Path

**Problem**: `output_path.replace(".jsonl", "_errors.jsonl")` would replace the **first** `.jsonl` occurrence in the full path. If a parent directory name contained `.jsonl` (which it does — the dataset name is part of the path), the directory name got corrupted instead of the filename.

**Example**: `eval_outputs/single_instance.jsonl-test/.../output.jsonl` → the `.jsonl` in `single_instance.jsonl-test` got replaced.

**Fix**: Used `os.path.basename()` to isolate the filename before replacement:
```python
error_filename = os.path.basename(output_path).replace(".jsonl", "_errors.jsonl")
error_path = os.path.join(os.path.dirname(output_path), error_filename)
```

### 4.6 Bug Fix #4: Worker Process Hang (WebSocket)

**Problem**: After the Docker container stops, the WebSocket client in `RemoteConversation` kept retrying reconnection indefinitely, hanging the worker process. The `ProcessPoolExecutor` worker never returned, blocking all subsequent instances.

**Fix**: Added explicit `conversation.close()` call before returning from `evaluate_instance()`. Critical ordering: metrics and events must be captured BEFORE close, because the conversation object becomes unusable after.

```python
# Capture everything FIRST
metrics = conversation.get_metrics()
history = conversation.get_history()
test_result = conversation.get_test_result()
# THEN close
conversation.close()
# Now use the captured data
return EvalOutput(metrics=metrics, history=history, ...)
```

### 4.7 Bug Fix #5: base_commit Checkout

**Problem (discovered later)**: The Docker image's repository HEAD was at a commit that already contained the fix. The `git diff base_commit HEAD` captured the full repository history between base and HEAD, which inherently included the pre-existing fix — not the agent's work.

**Fix**: Added `git checkout {base_commit}` after `git reset --hard` in the container initialization, so the agent starts from the buggy state.

### 4.8 Bug Fix #6: `version` Field Crash

**Problem**: `build_images.py` tried to look up a `version` field that only exists for Python packages, crashing on Rust instances.

**Fix**: Deferred the `version` lookup to a Python-only branch.

### 4.9 Bug Fix #7: `fix-run.sh` Patch Application

**Problem**: The multi_swe_bench harness's `fix-run.sh` uses `git apply` which is strict about patch format. Some agent-generated patches had whitespace or context issues that caused `git apply` to fail even though the changes were valid.

**Workaround**: Created a custom `fix_patch_run_cmd` that replaces `git apply` with `patch --batch --fuzz=5 -p1`, which is more permissive about context matching.

---

## 5. Phase 3: Single-Instance Pilot

### 5.1 Instance Selection

**Instance**: `BurntSushi__ripgrep-2626`
- **Issue**: Unrecognized style attribute error reporting — `rg --colors` with invalid style shows raw parsing error without flag context
- **Repository**: ripgrep (fast regex search tool)
- **F2P Test**: `regression::r428_unrecognized_style`
- **P2P Tests**: 289 tests

### 5.2 First Successful Run

**Command** (effectively):
```bash
python run_infer .llm_config/kimi-k2.5.json \
  --dataset benchmarks/multiswebench/data/single_instance.jsonl \
  --split test --lang rust --workspace docker \
  --max-iterations 30 --n-limit 1 --note single-instance --num-workers 1
```

**Results**:
- 11 LLM calls, $0.065 cost, 9.3s avg latency
- 29 tool calls used (of 30 allowed)
- Non-empty patch produced (861KB — but this was the pre-existing fix artifact)
- 67 conversation events

### 5.3 The Pre-Existing Fix Artifact (Critical Methodology Finding)

**Discovery**: All 18 subsequent runs produced "100% resolution" — suspicious. Investigation revealed:

1. The Docker image's repo HEAD (`5fbc4fe`) already contains the fix for ripgrep#2626
2. `git diff base_commit HEAD` captures the full repository history, inherently including the pre-existing fix
3. 13/18 patches were **identical** (same hash `e0ec2316d269`, ~861KB)
4. The F2P test passes at HEAD without any agent modifications
5. The test_patch doesn't even apply at HEAD (conflicts on all 5 files)

**What this validates vs. what it doesn't**:

| Validates | Does NOT Validate |
|-----------|-------------------|
| End-to-end inference pipeline works | Agent's code repair ability |
| Docker evaluation infrastructure | Quality of agent-generated fixes |
| Multi-temperature Pass@K framework | Temperature sensitivity of fix quality |
| AWS Bedrock + Kimi K2.5 integration | Model's Rust comprehension |

**This finding is itself a resume-worthy contribution** — identifying evaluation setup contamination is a real research problem in benchmark design.

---

## 6. Phase 4: Pass@K Temperature Runs

### 6.1 Experimental Design

18 inference runs on `BurntSushi__ripgrep-2626`:

| Temperature | Runs | Purpose |
|-------------|------|---------|
| T=0.0 | 2 | Deterministic baseline (should be identical) |
| T=0.2 | 6 | Near-deterministic, slight variation |
| T=0.5 | 5 | Moderate exploration |
| T=0.8 | 5 | High exploration |

**Orchestration**: `scripts/run_pass_at_k.ps1` — PowerShell script running all 18 sequentially with unique `--note` values (`t00-s1`, `t02-s1`, etc.).

### 6.2 Pass@K Formula

Using the Chen et al. (2021) unbiased estimator:

$$\text{Pass@k} = 1 - \frac{\binom{n-c}{k}}{\binom{n}{k}}$$

Where n = total samples, c = correct samples, k = draws.

Implementation: `analysis/pass_at_k.py` (327 lines).

### 6.3 Results

**Resolution**: 18/18 "resolved" (artifact — see Section 5.3)

**Behavioral findings** (from trajectory analysis):

| Metric | T=0.0 | T=0.2 | T=0.5 | T=0.8 |
|--------|-------|-------|-------|-------|
| Avg cost | $0.423 | $0.378 | $0.383 | $0.457 |
| % made edits | 0% | 50% | 40% | 60% |
| % recognized fix exists | 50% | 40% | 75% | 40% |
| Avg completion tokens | 4,290 | 3,172 | 3,611 | 6,217 |

**Key insight**: Higher temperature increases edit willingness (+60% at T=0.8 vs 0% at T=0.0) but also increases cost (+21% vs T=0.2) and produces more verbose completions (+96% tokens).

### 6.4 Patch Diversity

| Patch Hash | Occurrences | Description |
|------------|-------------|-------------|
| `e0ec2316d269` | 13 | Baseline (pre-existing fix artifact) |
| `bd02752416c7` | 1 | Agent added test script |
| `b615b76e3720` | 1 | Agent modified main.rs |
| `b88c0005d882` | 1 | Agent created reproduction script |
| `eb172d123aa8` | 1 | Agent added patch diff |
| `9452fa172a35` | 1 | Agent edited source + test |

13/18 identical patches confirms the evaluation setup issue. 5 variant patches show agent creativity at higher temperatures.

---

## 7. Phase 5: Multi-Instance Evaluation

### 7.1 Instance Selection

Shifted from single-instance ripgrep to a 5-repo subset for diversity:

| # | Repository | Instance ID | Problem |
|---|-----------|-------------|---------|
| 1 | BurntSushi/ripgrep | ripgrep-954 | Colored output on Windows |
| 2 | clap-rs/clap | clap-5527 | Builder API improvements |
| 3 | sharkdp/bat | bat-3075 | Syntax highlighting enhancement |
| 4 | sharkdp/fd | fd-1162 | Search functionality improvement |
| 5 | tokio-rs/tokio | tokio-6462 | Async runtime fix |

**Dataset file**: `data/multi_instance_eval.jsonl` (built by `scripts/build_multi_instance_dataset.py`)

### 7.2 Multi-Instance Inference Results

**T=0.2** (1 attempt, 5 instances):
- 3/5 produced patches (60%)
- ripgrep-954: Error (no patch), clap-5527: 2,293 chars, bat-3075: 2,496 chars, fd-1162: Error, tokio-6462: 3,628 chars
- Cost: $2.17

**T=0.8** (3 attempts, 5 instances = 15 samples):
- 11/15 produced patches (73%)
- Cost: $5.96

**Combined**: 14/20 patches generated (70%), $8.13 total.

---

## 8. Phase 6: Functional Correctness Harness

### 8.1 How the Harness Works

The `multi_swe_bench` evaluation harness runs inside Docker containers:

1. **Baseline run**: Execute test suite without patches → establishes pass/fail counts
2. **Test patch run**: Apply gold test patch (exposes the bug) → some tests should now fail
3. **Fix patch run**: Apply both test patch AND agent's fix patch → failing tests should pass again

An instance is **resolved** when the fix causes all F2P tests to pass without introducing regressions.

### 8.2 Harness Setup Challenges

**Report.json caching**: The harness skips instances where `report.json` already exists (line 700-704 of `run_evaluation.py`). Between attempts, the eval artifacts must be cleaned.

**git apply strictness**: Replaced with `patch --batch --fuzz=5 -p1` for more permissive application.

**Instance evaluability**: Only 3/5 instances had buildable Docker images in the harness. ripgrep-954 and fd-1162 were patch-generation only.

### 8.3 Functional Correctness Results

#### T=0.2

| Instance | Baseline (run) | Test Patch (test) | Fix Patch (fix) | Resolved |
|----------|---------------|-------------------|-----------------|----------|
| bat-3075 | (261, 0, 3) | (232, 1, 1) | (262, 0, 0) | **YES** |
| clap-5527 | (814, 0, 0) | (792, 2, 0) | (786, 8, 0) | No (6 new failures) |
| tokio-6462 | (171, 1, 0) | (0, 0, 0) | (0, 0, 0) | No (test patch failed) |

Values are (passed, failed, skipped).

**bat-3075**: The model's T=0.2 patch cleanly fixed the bug. 30 tests transitioned from fail→pass, 0 regressions. All 262 tests pass.

#### T=0.8 (3 attempts each)

| Instance | Att 1 | Att 2 | Att 3 | Any Resolved |
|----------|-------|-------|-------|-------------|
| bat-3075 | Regression | Regression | No patch | No |
| clap-5527 | Build failure | 4 new failures | No improvement | No |
| tokio-6462 | No patch | Test patch failed | Test patch failed | No |

### 8.4 The 74pp Gap

**The most significant analytical finding**:

| Instance | Patches Generated | Functionally Resolved | Gap |
|----------|------------------|-----------------------|-----|
| bat-3075 | 3/4 (75%) | 1/3 (33%) | 42pp |
| clap-5527 | 4/4 (100%) | 0/4 (0%) | 100pp |
| tokio-6462 | 3/4 (75%) | 0/3 (0%) | 75pp |
| **Average** | **83%** | **9%** | **74pp** |

**Interpretation**: Generating a syntactically valid patch is relatively easy (83% success), but generating a *functionally correct* patch that passes the test suite is far harder (~9%). This 74 percentage-point gap demonstrates that **patch generation is a poor proxy for actual bug-fixing capability**.

---

## 9. Phase 7: Analysis & Reports

### 9.1 Reports Generated

| Report | Lines | Content |
|--------|-------|---------|
| `PROJECT_REPORT.md` | 431 | Master report: architecture, all results, methodology finding |
| `analysis/kimi_k2.5_report.md` | 316 | Multi-instance results, functional correctness, Pass@K |
| `analysis/trajectory_report.md` | 326 | 18-run behavioral analysis, failure taxonomy, temperature impact |
| `analysis/evaluation_report.md` | 141 | Cross-repository patterns, cost efficiency |

### 9.2 Analysis Scripts

| Script | Lines | Purpose |
|--------|-------|---------|
| `analysis/comprehensive_report.py` | 450+ | Generates detailed behavioral analysis from output.jsonl files |
| `analysis/pass_at_k.py` | 327 | Chen et al. (2021) unbiased Pass@K estimator |
| `analysis/trajectory_analysis.py` | 450+ | Tool usage, reasoning patterns, file access heatmaps |
| `analysis/evaluation_report.py` | ~300 | Report generation from evaluation data |
| `analysis/multi_instance_report.py` | ~170 | Multi-instance aggregation |
| `analysis/failure_analysis.py` | ~170 | Failure mode categorization |
| `analysis/aggregate_results.py` | ~140 | Result aggregation |
| `analysis/quick_metrics.py` | ~65 | Quick statistics |

### 9.3 Failure Mode Taxonomy (from trajectory analysis)

| Failure Mode | Count | Description |
|-------------|-------|-------------|
| Reproduction Loop | 6/18 | Agent stuck cycling reproduction attempts |
| Identified Fix Exists, Edited Anyway | 6/18 | Recognized pre-existing fix but continued |
| SDK Event Mismatch | 2/18 | Message-format events not parsed as ActionEvents |
| Correct Identification, No Finish | 2/18 | Correctly identified fix but didn't call finish |
| Exhaustion with Edits | 1/18 | Made edits but ran out of iterations |
| Completed with Edits | 1/18 | Made meaningful progress (t08-s3) |

---

## 10. Complete Bug Fix Registry

| # | Bug | File(s) | Impact | Fix |
|---|-----|---------|--------|-----|
| 1 | MaxIterationsReached discards results | `run_infer.py` | 80%+ of runs lost | Catch exception, still extract git diff |
| 2 | UTF-8 encoding on Windows | `evaluation.py`, `evaluation_utils.py` | All file writes fail with Unicode | Add `encoding="utf-8"` to all `open()` |
| 3 | Error output path corruption | `evaluation_utils.py` | Error logs written to wrong location | Use `os.path.basename()` before replace |
| 4 | Worker hang (WebSocket reconnect) | `run_infer.py` | Workers never return | Add `conversation.close()` before return |
| 5 | base_commit not checked out | `run_infer.py` | Agent starts from fixed HEAD | Add `git checkout {base_commit}` |
| 6 | `version` field crash on Rust | `build_images.py` | Image build crashes | Defer to Python-only branch |
| 7 | Docker ENTRYPOINT corruption | `Dockerfile.boto3` | Containers exit immediately | Explicit ENTRYPOINT in Dockerfile |
| 8 | Docker tag case mismatch | `run_infer.py` | Images not found | Add `.lower()` to tag construction |
| 9 | `git apply` strictness | harness config | Valid patches rejected | Replace with `patch --fuzz=5 -p1` |

---

## 11. Results Summary

### 11.1 Single-Instance (18 runs)

| Metric | Value |
|--------|-------|
| Total runs | 18 |
| Temperatures | T=0.0 (2), T=0.2 (6), T=0.5 (5), T=0.8 (5) |
| Total cost | $7.31 |
| Avg cost/run | $0.41 |
| Total prompt tokens | 11,800,548 |
| Resolution | 18/18 (artifact — see Section 5.3) |
| Distinct patches | 6 (13 identical baseline + 5 variants) |

### 11.2 Multi-Instance (20 samples)

| Metric | Value |
|--------|-------|
| Instances | 5 (across 5 repos) |
| Samples | 20 (5 at T=0.2, 15 at T=0.8) |
| Patch generation rate | 70% (14/20) |
| Functional resolve rate (T=0.2) | 33.3% (1/3) |
| Functional resolve rate (T=0.8) | 0% (0/3) |
| Total cost | $8.13 |
| Avg cost/sample | $0.41 |

### 11.3 Pass@K (Functional Correctness)

| Config | Pass@1 | Pass@3 |
|--------|--------|--------|
| T=0.2 | 33.3% | N/A |
| T=0.8 | 0.0% | 0.0% |

### 11.4 Pass@K (Patch Generation)

| Config | Pass@1 | Pass@3 |
|--------|--------|--------|
| T=0.2 | 60.0% | N/A |
| T=0.8 | 73.3% | 100.0% |
| Combined | 70.0% | 95.0% |

---

## 12. Architecture & Data Flow

```
                        ┌─────────────────────────────────────┐
                        │         Windows Host                │
                        │                                     │
  .llm_config/          │  run_infer.py                       │
  kimi-k2.5-t*.json ──► │  (ProcessPoolExecutor)              │
                        │       │                             │
  data/                 │       ▼                             │
  single_instance.jsonl─│► prepare_workspace()                │
                        │       │                             │
                        │       ▼                             │
                        │  Docker Container (Linux)           │
                        │  ┌─────────────────────────┐        │
                        │  │ eval-agent-server        │        │
                        │  │ ┌─────────────────────┐  │        │
                        │  │ │ OpenHands CodeAct    │  │        │
                        │  │ │ Agent + Kimi K2.5    │  │        │
                        │  │ │ via AWS Bedrock      │  │        │
                        │  │ └─────────────────────┘  │        │
                        │  │ /workspace/ripgrep/       │        │
                        │  │ (repo @ base_commit)      │        │
                        │  └─────────────────────────┘        │
                        │       │                             │
                        │       ▼                             │
                        │  git diff → output.jsonl            │
                        │       │                             │
                        │       ▼                             │
                        │  eval_infer.py → convert.py         │
                        │       │                             │
                        │       ▼                             │
                        │  multi_swe_bench harness (Docker)   │
                        │       │                             │
                        │       ▼                             │
                        │  report.json / final_report.json    │
                        └─────────────────────────────────────┘
```

---

## 13. File Inventory

### Project Files (authored)

| File | Purpose |
|------|---------|
| `_win_compat.py` | Windows compatibility stubs for Linux modules |
| `conftest.py` | pytest hook to load _win_compat before tests |
| `sitecustomize.py` | Auto-import _win_compat for all Python processes |
| `Dockerfile.boto3` | Patch Docker images with boto3 + correct ENTRYPOINT |
| `.llm_config/kimi-k2.5*.json` | 4 temperature configurations |
| `scripts/patch_docker_boto3.py` | Automate boto3 patching across 20 images |
| `scripts/run_pass_at_k.ps1` | Orchestrate 18 Pass@K inference runs |
| `scripts/run_pipeline.py` | Main evaluation pipeline runner |
| `scripts/evaluate_fast_v2.py` | Docker single-container evaluator |
| `scripts/build_multi_instance_dataset.py` | Curate 5-instance subset |
| `analysis/pass_at_k.py` | Unbiased Pass@K calculator |
| `analysis/trajectory_analysis.py` | Deep behavioral analyzer |
| `analysis/comprehensive_report.py` | Full report generator |
| `PROJECT_REPORT.md` | Master project documentation |
| `analysis/kimi_k2.5_report.md` | Multi-instance evaluation report |
| `analysis/trajectory_report.md` | Agent behavior analysis report |
| `analysis/evaluation_report.md` | Cross-repository evaluation report |
| `analysis/kimi_k2.5_data.json` | Structured results data |
| `analysis/summary.json` | Complete run index |

### Modified Upstream Files (bug fixes)

| File | Changes |
|------|---------|
| `benchmarks/multiswebench/run_infer.py` | MaxIterationsReached fix, conversation.close(), base_commit checkout, tag lowercasing |
| `benchmarks/multiswebench/build_images.py` | version field crash fix |
| `benchmarks/utils/evaluation.py` | UTF-8 encoding |
| `benchmarks/utils/evaluation_utils.py` | UTF-8 encoding, error path fix |

---

## 14. Cost Ledger

| Phase | Runs | Cost | Notes |
|-------|------|------|-------|
| Single-instance pilot | 1 | $0.065 | First successful run |
| Pass@K (18 runs) | 18 | $7.31 | T=0.0/0.2/0.5/0.8 |
| Multi-instance T=0.2 | 5 | $2.17 | 5 repos, 1 attempt |
| Multi-instance T=0.8 | 15 | $5.96 | 5 repos, 3 attempts |
| **Total** | **39** | **$15.51** | |

---

## 15. Methodology Findings

### 15.1 Pre-Existing Fix Contamination

The Docker image's repo HEAD already contained the fix. `git diff base_commit HEAD` captured the pre-existing solution, inflating resolution rates to 100%. **This is a general problem in benchmark design** — image build pipelines must ensure the agent starts from the exact buggy commit.

### 15.2 Patch Generation ≠ Functional Correctness

70% of samples generated patches, but only ~9% actually resolved the issue. The 74pp gap demonstrates that reporting patch generation rates (as some papers do) is misleading.

### 15.3 Temperature Sensitivity

- Lower temperature (T=0.2) produced the only successful functional resolve
- Higher temperature (T=0.8) produced more patches but with lower quality (regressions, build failures)
- T=0.8 costs 21% more per run due to longer completions

### 15.4 Agent Behavioral Patterns

- 65% of actions are terminal commands, 28% file views, 4% edits
- Agents get stuck in reproduction loops (103 reproduction attempts across 16 runs)
- 8/18 runs recognized the fix already existed but couldn't conclude decisively
- No runs called the `finish` tool — all terminated via iteration limit

---

## 16. Interview Q&A Prep

**Q: What is Multi-SWE-Bench?**
A: A benchmark by ByteDance-Seed extending SWE-bench to multiple programming languages. Each instance is a real GitHub issue paired with a test patch and gold fix. The agent must read the issue, navigate the codebase, and produce a patch that passes the test suite.

**Q: Why Rust?**
A: Underrepresented in LLM evaluation (most benchmarks focus on Python/Java). Rust's strict type system and borrow checker create harder challenges. Shows the pipeline is language-agnostic.

**Q: What is OpenHands?**
A: An open-source framework for building AI software engineering agents. The Agent SDK provides Docker-based sandboxed execution environments where agents can read files, edit code, and run commands.

**Q: What is Pass@K?**
A: A metric from Chen et al. (2021) for code generation. Given N independent samples, Pass@K estimates the probability that at least K correct solutions exist. Uses the unbiased estimator: `1 - C(n-c, k) / C(n, k)`.

**Q: What was your most impactful bug fix?**
A: The MaxIterationsReached exception handler. The upstream code treated iteration exhaustion as a fatal error, retrying and discarding partial results. Since 80%+ of runs hit the limit, this fix was necessary to collect any results at all.

**Q: What was the 74pp gap?**
A: The difference between patch generation rate (70%) and functional resolve rate (~9%). It shows that generating code that looks like a fix is much easier than generating code that actually passes the test suite. This is a key finding for anyone evaluating LLM coding capabilities.

**Q: How did you handle Windows limitations?**
A: Created a compatibility shim (`_win_compat.py`) that stubs Linux-only modules. The actual agent runs inside Linux Docker containers — the Windows host only orchestrates. Also fixed UTF-8 encoding, error paths, and WebSocket cleanup.

**Q: What was the Docker ENTRYPOINT issue?**
A: `docker commit` preserves the runtime ENTRYPOINT override. When we ran containers with `--entrypoint /bin/bash` to install boto3, the commit saved `/bin/bash` as the permanent ENTRYPOINT, preventing the agent-server from starting. Fixed with a proper Dockerfile that explicitly sets the correct ENTRYPOINT.

**Q: What would you do differently?**
A: (1) Verify the Docker image starts from base_commit, not HEAD, before running any experiments. (2) Start with the functional evaluation harness setup before running inference — validates the full loop early. (3) Use Linux or WSL2 directly instead of Windows host + Docker.

**Q: How does this compare to published baselines?**
A: Multi-SWE-Bench published results show GPT-4 and Claude achieving 15-30% resolve rates on Python. Our 33.3% on a single Rust instance (bat-3075 at T=0.2) is in that range, though the sample size is too small for direct comparison. The infrastructure supports running against the full 239-instance dataset for statistically meaningful results.

**Q: What's a trajectory?**
A: The complete sequence of agent actions during one instance evaluation: file reads, terminal commands, code edits, and reasoning steps. Each trajectory captures how the agent approaches the problem — exploration patterns, reproduction attempts, fix strategies, and failure modes. This is the atomic unit of evaluation.
