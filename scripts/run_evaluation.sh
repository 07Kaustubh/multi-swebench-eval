#!/usr/bin/env bash
#
# run_evaluation.sh — Orchestrate Multi-SWE-Bench (Rust) Evaluation Pipeline
#
# This script runs the full 4-stage pipeline from the excalidraw architecture:
#   Stage 0: Download & format dataset
#   Stage 1: Build Docker images
#   Stage 2: Run inference (trajectory generation) across temperature configs
#   Stage 3: Evaluate predictions & run analysis
#
# Usage:
#   chmod +x scripts/run_evaluation.sh
#   ./scripts/run_evaluation.sh                    # Full pipeline
#   ./scripts/run_evaluation.sh --stage 2          # From stage 2 onward
#   ./scripts/run_evaluation.sh --pilot            # Pilot run (5 instances, T=0.0 only)
#   ./scripts/run_evaluation.sh --configs t0.0     # Single config
#
# Prerequisites:
#   - Docker installed and running
#   - uv installed with dependencies synced (make build)
#   - LLM configs in .llm_config/
#   - Linux/WSL environment (fcntl dependency)

set -euo pipefail

# ── Configuration ──────────────────────────────────────────────────────────────
DATASET="ByteDance-Seed/Multi-SWE-bench"
SPLIT="test"
LANGUAGE="rust"
MAX_ITERATIONS=500
OUTPUT_DIR="./eval_outputs"
NUM_WORKERS=1
WORKSPACE_TYPE="docker"
DOCKER_IMAGE_PREFIX="mswebench"
LLM_CONFIG_DIR=".llm_config"

# Temperature configurations to run
ALL_CONFIGS=("kimi-k2.5-t0.0" "kimi-k2.5-t0.2" "kimi-k2.5-t0.5" "kimi-k2.5-t0.8")

# ── Argument Parsing ──────────────────────────────────────────────────────────
START_STAGE=0
PILOT_MODE=false
N_LIMIT=0  # 0 = no limit
SELECTED_CONFIGS=()
SKIP_BUILD=false
MAX_ATTEMPTS=3

while [[ $# -gt 0 ]]; do
    case "$1" in
        --stage)
            START_STAGE="$2"
            shift 2
            ;;
        --pilot)
            PILOT_MODE=true
            N_LIMIT=5
            SELECTED_CONFIGS=("kimi-k2.5-t0.0")
            MAX_ITERATIONS=100
            shift
            ;;
        --configs)
            IFS=',' read -ra SELECTED_CONFIGS <<< "$2"
            shift 2
            ;;
        --n-limit)
            N_LIMIT="$2"
            shift 2
            ;;
        --max-iterations)
            MAX_ITERATIONS="$2"
            shift 2
            ;;
        --skip-build)
            SKIP_BUILD=true
            shift
            ;;
        --num-workers)
            NUM_WORKERS="$2"
            shift 2
            ;;
        -h|--help)
            echo "Usage: $0 [OPTIONS]"
            echo ""
            echo "Options:"
            echo "  --stage N          Start from stage N (0-3)"
            echo "  --pilot            Pilot run: 5 instances, T=0.0 only, 100 iterations"
            echo "  --configs C1,C2    Comma-separated config names (without .json)"
            echo "  --n-limit N        Limit instances (0 = no limit)"
            echo "  --max-iterations N Maximum agent iterations (default: 500)"
            echo "  --skip-build       Skip Docker image building"
            echo "  --num-workers N    Parallel worker count"
            echo "  -h, --help         Show this help"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

# Use selected configs or all
if [[ ${#SELECTED_CONFIGS[@]} -eq 0 ]]; then
    CONFIGS=("${ALL_CONFIGS[@]}")
else
    CONFIGS=("${SELECTED_CONFIGS[@]}")
fi

export EVAL_DOCKER_IMAGE_PREFIX="$DOCKER_IMAGE_PREFIX"
export LANGUAGE="$LANGUAGE"

echo "═══════════════════════════════════════════════════════════════════"
echo "  Multi-SWE-Bench Evaluation Pipeline (Rust)"
echo "═══════════════════════════════════════════════════════════════════"
echo "  Dataset:        $DATASET ($LANGUAGE)"
echo "  Split:          $SPLIT"
echo "  Configs:        ${CONFIGS[*]}"
echo "  Max iterations: $MAX_ITERATIONS"
echo "  Instance limit: $N_LIMIT (0=all)"
echo "  Workers:        $NUM_WORKERS"
echo "  Start stage:    $START_STAGE"
echo "  Pilot mode:     $PILOT_MODE"
echo "═══════════════════════════════════════════════════════════════════"
echo ""

# ── Stage 0: Dataset Download & Formatting ─────────────────────────────────────
if [[ $START_STAGE -le 0 ]]; then
    echo "━━━ Stage 0: Downloading & Formatting Dataset ━━━"
    uv run python -c "
from benchmarks.multiswebench.download_dataset import download_and_concat_dataset
path = download_and_concat_dataset('$DATASET', '$LANGUAGE')
print(f'Dataset ready: {path}')
"
    echo "Stage 0 complete."
    echo ""
fi

# ── Stage 1: Docker Image Build ───────────────────────────────────────────────
if [[ $START_STAGE -le 1 && "$SKIP_BUILD" != "true" ]]; then
    echo "━━━ Stage 1: Building Docker Images ━━━"
    uv run python benchmarks/multiswebench/build_images.py \
        --dataset "$DATASET" \
        --split "$SPLIT" \
        --target source-minimal \
        --num-workers "$NUM_WORKERS"
    echo "Stage 1 complete."
    echo ""
elif [[ "$SKIP_BUILD" == "true" ]]; then
    echo "━━━ Stage 1: Skipped (--skip-build) ━━━"
    export MULTI_SWE_BENCH_SKIP_BUILD=1
    echo ""
fi

# ── Stage 2: Inference (Trajectory Generation) ────────────────────────────────
if [[ $START_STAGE -le 2 ]]; then
    echo "━━━ Stage 2: Running Inference Across Configurations ━━━"

    for config_name in "${CONFIGS[@]}"; do
        config_path="$LLM_CONFIG_DIR/${config_name}.json"

        if [[ ! -f "$config_path" ]]; then
            echo "WARNING: Config not found: $config_path — skipping"
            continue
        fi

        # Extract temperature for note
        temp=$(python3 -c "import json; print(json.load(open('$config_path'))['temperature'])")
        note="temp${temp}-rust"
        if [[ "$PILOT_MODE" == "true" ]]; then
            note="pilot-${note}"
        fi

        echo ""
        echo "  ┌─ Running: $config_name (temperature=$temp)"
        echo "  │  Config:  $config_path"
        echo "  │  Note:    $note"
        echo "  └──────────────────────────────────"

        uv run multiswebench-infer "$config_path" \
            --dataset "$DATASET" \
            --split "$SPLIT" \
            --lang "$LANGUAGE" \
            --workspace "$WORKSPACE_TYPE" \
            --max-iterations "$MAX_ITERATIONS" \
            --num-workers "$NUM_WORKERS" \
            --output-dir "$OUTPUT_DIR" \
            --note "$note" \
            --n-limit "$N_LIMIT" \
            --max-attempts "$MAX_ATTEMPTS" \
            || echo "WARNING: Inference failed for $config_name (continuing...)"

        echo "  Done: $config_name"
        echo ""
    done

    echo "Stage 2 complete."
    echo ""
fi

# ── Stage 3: Evaluation & Analysis ────────────────────────────────────────────
if [[ $START_STAGE -le 3 ]]; then
    echo "━━━ Stage 3: Evaluation & Analysis ━━━"

    # 3a. Run Multi-SWE-Bench evaluation harness on each output
    echo "  Running evaluation harness..."
    for output_jsonl in $(find "$OUTPUT_DIR" -name "output.jsonl" -path "*${LANGUAGE}*" 2>/dev/null); do
        echo "  Evaluating: $output_jsonl"
        uv run multiswebench-eval "$output_jsonl" \
            --lang "$LANGUAGE" \
            --dataset "$DATASET" \
            || echo "  WARNING: Evaluation failed for $output_jsonl"
    done

    # 3b. Aggregate results
    echo ""
    echo "  Aggregating results..."
    uv run python analysis/aggregate_results.py "$OUTPUT_DIR" \
        --output analysis/summary.json \
        || echo "  WARNING: Aggregation failed"

    # 3c. Compute Pass@K
    echo ""
    echo "  Computing Pass@K..."
    uv run python analysis/pass_at_k.py "$OUTPUT_DIR" \
        --k 1 3 5 \
        --verbose \
        --output analysis/pass_at_k_results.json \
        || echo "  WARNING: Pass@K computation failed"

    # 3d. Failure analysis
    echo ""
    echo "  Running failure analysis..."
    for run_dir in $(find "$OUTPUT_DIR" -name "output.jsonl" -exec dirname {} \; 2>/dev/null | sort -u); do
        uv run python analysis/failure_analysis.py "$run_dir" \
            || echo "  WARNING: Failure analysis failed for $run_dir"
    done

    echo ""
    echo "Stage 3 complete."
fi

echo ""
echo "═══════════════════════════════════════════════════════════════════"
echo "  Pipeline Complete!"
echo "  Results: $OUTPUT_DIR"
echo "  Analysis: analysis/"
echo "═══════════════════════════════════════════════════════════════════"
