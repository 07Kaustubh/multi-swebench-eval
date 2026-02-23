#!/usr/bin/env python3
"""
Windows-compatible evaluation pipeline for Multi-SWE-Bench Rust with Kimi K2.5.

Replaces the bash ``scripts/run_evaluation.sh`` with a pure-Python script that
works on Windows + Docker Desktop.  Applies Linux-module stubs before importing
any ``benchmarks`` code so the entire import chain succeeds.

Stages
------
0  Download & format dataset
1  Pull base images / build agent-server images
2  Inference (pilot or full)
3  Evaluation & analysis

Usage
-----
    python scripts/run_pipeline.py                # full run
    python scripts/run_pipeline.py --pilot         # 5 instances, T=0.0
    python scripts/run_pipeline.py --stage 1       # only images
    python scripts/run_pipeline.py --stage 2 --configs .llm_config/kimi-k2.5-t0.0.json
"""

from __future__ import annotations

# ── Windows compatibility — must come before ANY benchmarks/openhands import ──
import sys
from pathlib import Path


# Ensure project root is on sys.path so _win_compat is importable
_PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(_PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(_PROJECT_ROOT))

# ── Standard imports ──────────────────────────────────────────────────────────
import argparse  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import time  # noqa: E402
from datetime import datetime, timezone  # noqa: E402

import _win_compat  # noqa: E402, F401  — patches fcntl/termios/pty/tty

# ── Project imports (safe now that stubs are installed) ───────────────────────
from benchmarks.multiswebench.build_images import (  # noqa: E402
    extract_custom_tag,
)
from benchmarks.multiswebench.download_dataset import (  # noqa: E402
    download_and_concat_dataset,
)
from benchmarks.multiswebench.scripts.data.data_change import (  # noqa: E402
    format_data_for_inference,
)
from benchmarks.utils.build_utils import build_image  # noqa: E402
from benchmarks.utils.constants import EVAL_AGENT_SERVER_IMAGE  # noqa: E402
from benchmarks.utils.version import SDK_SHORT_SHA  # noqa: E402
from openhands.sdk import get_logger  # noqa: E402


logger = get_logger(__name__)

# ── Constants ─────────────────────────────────────────────────────────────────
DATASET = "ByteDance-Seed/Multi-SWE-bench"
LANGUAGE = "rust"
SPLIT = "test"
DOCKER_IMAGE_PREFIX = "mswebench"

DEFAULT_CONFIGS = [
    ".llm_config/kimi-k2.5-t0.0.json",
    ".llm_config/kimi-k2.5-t0.2.json",
    ".llm_config/kimi-k2.5-t0.5.json",
    ".llm_config/kimi-k2.5-t0.8.json",
]

# 10 Rust repos and their Docker Hub image names
RUST_REPOS = [
    ("BurntSushi", "ripgrep"),
    ("clap-rs", "clap"),
    ("nushell", "nushell"),
    ("rayon-rs", "rayon"),
    ("serde-rs", "serde"),
    ("sharkdp", "bat"),
    ("sharkdp", "fd"),
    ("tokio-rs", "bytes"),
    ("tokio-rs", "tokio"),
    ("tokio-rs", "tracing"),
]


# ── Helpers ───────────────────────────────────────────────────────────────────


def _ts() -> str:
    return datetime.now(timezone.utc).strftime("%H:%M:%S")


def _banner(msg: str) -> None:
    width = max(len(msg) + 4, 60)
    print(f"\n{'=' * width}")
    print(f"  {msg}")
    print(f"{'=' * width}\n")


def _docker_available() -> bool:
    try:
        r = subprocess.run(
            ["docker", "info"], capture_output=True, text=True, timeout=15
        )
        return r.returncode == 0
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def _image_exists_local(image: str) -> bool:
    """Check whether a Docker image is available locally."""
    r = subprocess.run(
        ["docker", "image", "inspect", image],
        capture_output=True,
        text=True,
    )
    return r.returncode == 0


# ── Stage 0: Download & format dataset ───────────────────────────────────────


def stage_0_download(args: argparse.Namespace) -> str:
    """Download and format the Rust dataset.  Returns path to formatted JSONL."""
    _banner("Stage 0 — Download & format dataset")

    raw_path = download_and_concat_dataset(DATASET, LANGUAGE)
    logger.info(f"Raw dataset: {raw_path}")

    formatted = raw_path.replace(".jsonl", "_formatted.jsonl")
    if Path(formatted).exists():
        n = sum(1 for line in open(formatted, encoding="utf-8") if line.strip())
        logger.info(f"Formatted dataset already exists ({n} instances): {formatted}")
    else:
        format_data_for_inference(raw_path, formatted)
        n = sum(1 for line in open(formatted, encoding="utf-8") if line.strip())
        logger.info(f"Formatted {n} instances → {formatted}")

    return formatted


# ── Stage 1: Pull base images & build agent-server images ────────────────────


def stage_1_images(args: argparse.Namespace) -> None:
    _banner("Stage 1 — Pull base images & build agent-server images")

    if not _docker_available():
        print("ERROR: Docker is not running.  Start Docker Desktop and retry.")
        sys.exit(1)

    # 1a) Pull Multi-SWE-bench base images from Docker Hub
    print(f"[{_ts()}] Pulling {len(RUST_REPOS)} base images …")
    for org, repo in RUST_REPOS:
        image = f"{DOCKER_IMAGE_PREFIX}/{org.lower()}_m_{repo.lower()}:base"
        if _image_exists_local(image):
            print(f"  ✓ {image} (cached)")
            continue
        print(f"  ↓ pulling {image} …", end=" ", flush=True)
        r = subprocess.run(["docker", "pull", image], capture_output=True, text=True)
        if r.returncode != 0:
            print(f"FAILED\n    {r.stderr.strip()}")
        else:
            print("OK")

    # 1b) Build agent-server overlay images
    print(f"\n[{_ts()}] Building agent-server images (SDK {SDK_SHORT_SHA}) …")
    for org, repo in RUST_REPOS:
        base = f"{DOCKER_IMAGE_PREFIX}/{org.lower()}_m_{repo.lower()}:base"
        custom_tag = extract_custom_tag(base)
        # The expected tag the inference code will look for
        expected = (
            f"{EVAL_AGENT_SERVER_IMAGE}:{SDK_SHORT_SHA}-{custom_tag}-source-minimal"
        )
        if _image_exists_local(expected):
            print(f"  ✓ {expected} (cached)")
            continue
        print(f"  🔨 building {expected} …", end=" ", flush=True)
        try:
            result = build_image(
                base_image=base,
                target_image=EVAL_AGENT_SERVER_IMAGE,
                custom_tag=custom_tag,
                target="source-minimal",
                push=False,
            )
            if result.error:
                print(f"FAILED\n    {result.error}")
            else:
                print("OK")
        except Exception as exc:
            print(f"ERROR: {exc}")


# ── Stage 2: Inference ───────────────────────────────────────────────────────


def _run_inference(
    config_path: str,
    *,
    n_limit: int = 0,
    max_iterations: int = 500,
    note: str | None = None,
    num_workers: int = 1,
) -> str:
    """
    Launch ``multiswebench-infer`` as a subprocess, returning the output dir.

    We run via subprocess (not direct import) so the child process gets its own
    LANGUAGE env-var and the full CLI argument validation.
    """
    cmd = [
        sys.executable,
        "-c",
        # Bootstrap stubs then call main()
        "import _win_compat; from benchmarks.multiswebench.run_infer import main; main()",
        config_path,
        "--dataset",
        DATASET,
        "--split",
        SPLIT,
        "--lang",
        LANGUAGE,
        "--workspace",
        "docker",
        "--max-iterations",
        str(max_iterations),
        "--num-workers",
        str(num_workers),
    ]
    if n_limit > 0:
        cmd.extend(["--n-limit", str(n_limit)])
    if note:
        cmd.extend(["--note", note])

    env = os.environ.copy()
    env["LANGUAGE"] = LANGUAGE
    env["EVAL_DOCKER_IMAGE_PREFIX"] = DOCKER_IMAGE_PREFIX
    env["MULTI_SWE_BENCH_SKIP_BUILD"] = "1"  # images already built in stage 1

    logger.info(f"Running inference: {' '.join(cmd[:6])} …")
    t0 = time.time()

    proc = subprocess.run(cmd, env=env, text=True, capture_output=True)

    elapsed = time.time() - t0
    print(f"  Elapsed: {elapsed / 60:.1f} min  |  exit={proc.returncode}")

    if proc.returncode != 0:
        print(f"  STDERR (last 500 chars): {proc.stderr[-500:]}")
        logger.error(f"Inference failed for {config_path}")
    else:
        # Extract output directory from stdout JSON
        for line in proc.stdout.strip().splitlines():
            if line.startswith("{"):
                try:
                    info = json.loads(line)
                    out_dir = info.get("output_json", "")
                    if out_dir:
                        logger.info(f"Output: {out_dir}")
                        return str(Path(out_dir).parent)
                except json.JSONDecodeError:
                    pass

    return ""


def stage_2_inference(args: argparse.Namespace) -> list[str]:
    """Run inference across config files.  Returns list of output directories."""
    _banner("Stage 2 — Inference")
    configs = args.configs or DEFAULT_CONFIGS
    run_dirs: list[str] = []

    for cfg in configs:
        if not Path(cfg).exists():
            print(f"  ⚠ Config not found: {cfg} — skipping")
            continue

        with open(cfg, encoding="utf-8") as f:
            c = json.load(f)
        temp = c.get("temperature", "?")
        print(f"\n[{_ts()}] Config: {cfg}  (T={temp})")

        # Determine note from temperature
        note = f"temp{temp}"
        out_dir = _run_inference(
            cfg,
            n_limit=args.n_limit,
            max_iterations=args.max_iterations,
            note=note,
            num_workers=args.num_workers,
        )
        if out_dir:
            run_dirs.append(out_dir)

    return run_dirs


# ── Stage 3: Evaluation & Analysis ──────────────────────────────────────────


def _run_evaluation(output_jsonl: str) -> None:
    """Run Multi-SWE-Bench evaluation harness on an output.jsonl."""
    cmd = [
        sys.executable,
        "-c",
        "import _win_compat; from benchmarks.multiswebench.eval_infer import main; main()",
        output_jsonl,
        "--lang",
        LANGUAGE,
        "--dataset",
        DATASET,
    ]
    logger.info(f"Evaluating: {output_jsonl}")
    proc = subprocess.run(cmd, text=True, capture_output=True)
    if proc.returncode != 0:
        print(f"  Evaluation failed: {proc.stderr[-300:]}")
    else:
        print(f"  Evaluation complete for {output_jsonl}")


def _run_analysis(run_dirs: list[str]) -> None:
    """Run analysis scripts on completed runs."""
    if not run_dirs:
        return

    # --- Pass@K ---
    print(f"\n[{_ts()}] Computing Pass@K metrics …")
    cmd = [
        sys.executable,
        "analysis/pass_at_k.py",
        *run_dirs,
        "--k",
        "1",
        "3",
        "5",
        "--verbose",
    ]
    subprocess.run(cmd)

    # --- Aggregate ---
    print(f"\n[{_ts()}] Aggregating results …")
    # Use the parent of the first run dir (all runs should be under eval_outputs/)
    parent = str(Path(run_dirs[0]).parent)
    cmd = [sys.executable, "analysis/aggregate_results.py", parent]
    subprocess.run(cmd)

    # --- Failure analysis (per run) ---
    for rd in run_dirs:
        print(f"\n[{_ts()}] Failure analysis: {rd}")
        cmd = [sys.executable, "analysis/failure_analysis.py", rd]
        subprocess.run(cmd)


def stage_3_evaluation(args: argparse.Namespace, run_dirs: list[str]) -> None:
    _banner("Stage 3 — Evaluation & Analysis")

    # Find output.jsonl files
    output_files: list[str] = []
    for rd in run_dirs:
        candidate = Path(rd) / "output.jsonl"
        if candidate.exists():
            output_files.append(str(candidate))
        else:
            print(f"  ⚠ No output.jsonl in {rd}")

    # Run Multi-SWE-Bench evaluation harness
    for of in output_files:
        _run_evaluation(of)

    # Run analysis scripts
    _run_analysis(run_dirs)


# ── CLI ───────────────────────────────────────────────────────────────────────


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Run Multi-SWE-Bench Rust evaluation pipeline on Windows",
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument(
        "--pilot",
        action="store_true",
        help="Pilot run: 5 instances, T=0.0, max 100 iterations",
    )
    p.add_argument(
        "--stage",
        type=int,
        choices=[0, 1, 2, 3],
        help="Run only this stage (0–3).  Default: all stages.",
    )
    p.add_argument(
        "--configs",
        nargs="+",
        help="LLM config files (default: all four temperatures)",
    )
    p.add_argument(
        "--n-limit",
        type=int,
        default=0,
        help="Limit instances (0 = all 239)",
    )
    p.add_argument(
        "--max-iterations",
        type=int,
        default=500,
        help="Agent max iterations per instance (default: 500)",
    )
    p.add_argument(
        "--num-workers",
        type=int,
        default=1,
        help="Parallel inference workers (default: 1)",
    )
    p.add_argument(
        "--skip-eval",
        action="store_true",
        help="Skip harness evaluation, run analysis only",
    )
    p.add_argument(
        "--run-dirs",
        nargs="+",
        help="Existing run directories (skip stages 0-2, jump to analysis)",
    )
    return p


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()

    # Pilot mode overrides
    if args.pilot:
        args.configs = [DEFAULT_CONFIGS[0]]  # T=0.0 only
        args.n_limit = 5
        args.max_iterations = 100
        print("🧪 PILOT MODE — 5 instances, T=0.0, max 100 iterations\n")

    # If run_dirs provided, jump straight to analysis
    if args.run_dirs:
        stage_3_evaluation(args, args.run_dirs)
        return

    t0 = time.time()

    if args.stage is None or args.stage == 0:
        stage_0_download(args)

    if args.stage is None or args.stage == 1:
        stage_1_images(args)

    run_dirs: list[str] = []
    if args.stage is None or args.stage == 2:
        run_dirs = stage_2_inference(args)

    if args.stage is None or args.stage == 3:
        stage_3_evaluation(args, run_dirs)

    elapsed = time.time() - t0
    print(f"\n{'=' * 60}")
    print(f"  Pipeline complete — {elapsed / 60:.1f} min total")
    print(f"{'=' * 60}")


if __name__ == "__main__":
    main()
