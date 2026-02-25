# run_multi_instance_eval.ps1 — Cross-repo Multi-SWE-bench Rust evaluation
# Evaluates Kimi K2.5 on 5 instances from 5 different Rust repositories.
#
# Dataset: benchmarks/multiswebench/data/multi_instance_eval.jsonl
# Instances:
#   1. BurntSushi/ripgrep  - exit code error handling
#   2. clap-rs/clap        - parser num_args fix
#   3. sharkdp/bat         - piped stdout theme fix
#   4. sharkdp/fd          - option value parsing
#   5. tokio-rs/tokio      - select macro pattern
#
# Uses the base_commit checkout fix to ensure agents start from buggy state.

$ErrorActionPreference = "Stop"

# --- Config ---
$LLM_CONFIG   = ".llm_config/kimi-k2.5.json"        # temperature=0.2
$DATASET      = "benchmarks/multiswebench/data/multi_instance_eval.jsonl"
$LANG         = "rust"
$MAX_ITER     = 30
$MAX_ATTEMPTS = 3          # 3 attempts per instance for Pass@K
$NUM_WORKERS  = 1          # sequential to avoid Docker resource contention
$NOTE         = "multi-instance-5repo-t02"

# Ensure LANGUAGE env var is set for Docker image naming
$env:LANGUAGE = "rust"
$env:MULTI_SWE_BENCH_SKIP_BUILD = "1"   # use pre-built images

Write-Host "=== Multi-Instance Evaluation ===" -ForegroundColor Cyan
Write-Host "LLM Config : $LLM_CONFIG"
Write-Host "Dataset    : $DATASET"
Write-Host "Language   : $LANG"
Write-Host "Max Iter   : $MAX_ITER"
Write-Host "Attempts   : $MAX_ATTEMPTS"
Write-Host "Workers    : $NUM_WORKERS"
Write-Host "Note       : $NOTE"
Write-Host ""

# Verify dataset exists
if (-not (Test-Path $DATASET)) {
    Write-Error "Dataset not found: $DATASET"
    exit 1
}

# Verify LLM config exists
if (-not (Test-Path $LLM_CONFIG)) {
    Write-Error "LLM config not found: $LLM_CONFIG"
    exit 1
}

# Count instances
$instanceCount = (Get-Content $DATASET | Measure-Object -Line).Lines
Write-Host "Instances  : $instanceCount"
Write-Host ""

# Run inference
Write-Host "Starting inference..." -ForegroundColor Yellow
uv run multiswebench-infer $LLM_CONFIG `
    --dataset $DATASET `
    --split test `
    --lang $LANG `
    --max-iterations $MAX_ITER `
    --max-attempts $MAX_ATTEMPTS `
    --num-workers $NUM_WORKERS `
    --workspace docker `
    --note $NOTE

Write-Host ""
Write-Host "=== Evaluation Complete ===" -ForegroundColor Green
