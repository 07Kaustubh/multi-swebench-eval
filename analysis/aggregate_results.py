#!/usr/bin/env python3
"""
Aggregate Results — Multi-SWE-Bench Evaluation Across Configurations.

Collects output.jsonl and report files from multiple inference runs
(e.g., different temperature settings) and produces a unified summary table.

Usage:
    python analysis/aggregate_results.py eval_outputs/
    python analysis/aggregate_results.py eval_outputs/ --output analysis/summary.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path


def extract_config_from_path(run_dir: Path) -> dict[str, str]:
    """
    Extract configuration metadata from the run directory name.

    Expected directory structure:
      eval_outputs/<dataset>/<model>/maxiter_<N>_N_<limit>_<note>/
    """
    parts = str(run_dir).replace("\\", "/").split("/")
    config: dict[str, str] = {"run_dir": str(run_dir)}

    for part in parts:
        if "maxiter_" in part:
            # Parse maxiter_500_N_50_temp0.2
            config["raw_note"] = part
            m = re.search(r"maxiter_(\d+)", part)
            if m:
                config["max_iterations"] = m.group(1)
            m = re.search(r"_N_(\d+)", part)
            if m:
                config["n_limit"] = m.group(1)
            m = re.search(r"temp([\d.]+)", part)
            if m:
                config["temperature"] = m.group(1)
            else:
                # Match shorthand like t02, t08, t05 in notes
                m = re.search(r"[-_]t(\d{2})(?:[-_]|$)", part)
                if m:
                    raw = m.group(1)
                    config["temperature"] = f"0.{raw.lstrip('0') or '0'}"
        elif "kimi" in part.lower() or "bedrock" in part.lower():
            config["model"] = part

    return config


def load_output_jsonl(path: Path) -> list[dict]:
    """Load output.jsonl entries."""
    results = []
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                try:
                    results.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    return results


def analyze_run(run_dir: Path) -> dict:
    """
    Analyze a single inference run directory.

    Returns a summary dict with key metrics.
    """
    config = extract_config_from_path(run_dir)
    summary: dict = {**config}

    # Find output.jsonl
    output_files = list(run_dir.rglob("output.jsonl"))
    if not output_files:
        summary["status"] = "no_output"
        return summary

    all_entries: list[dict] = []
    for of in output_files:
        all_entries.extend(load_output_jsonl(of))

    summary["total_instances"] = len(all_entries)

    # Count instances with non-empty patches
    patches = [
        e for e in all_entries if e.get("test_result", {}).get("git_patch", "").strip()
    ]
    summary["instances_with_patch"] = len(patches)
    summary["patch_rate"] = len(patches) / len(all_entries) if all_entries else 0.0

    # Count errors
    errors = [e for e in all_entries if e.get("error")]
    summary["errors"] = len(errors)
    summary["error_rate"] = len(errors) / len(all_entries) if all_entries else 0.0

    # Aggregate metrics (token counts, costs)
    total_input_tokens = 0
    total_output_tokens = 0
    total_cost = 0.0
    iteration_counts = []

    for entry in all_entries:
        metrics = entry.get("metrics", {})
        if isinstance(metrics, dict):
            total_input_tokens += metrics.get("accumulated_input_tokens", 0) or 0
            total_output_tokens += metrics.get("accumulated_output_tokens", 0) or 0
            total_cost += metrics.get("accumulated_cost", 0.0) or 0.0
            iterations = metrics.get("accumulated_iterations", 0) or 0
            if iterations:
                iteration_counts.append(iterations)

    summary["total_input_tokens"] = total_input_tokens
    summary["total_output_tokens"] = total_output_tokens
    summary["total_cost_usd"] = round(total_cost, 4)
    summary["avg_iterations"] = (
        sum(iteration_counts) / len(iteration_counts) if iteration_counts else 0
    )
    summary["max_iterations_used"] = max(iteration_counts) if iteration_counts else 0

    # Load report if available
    report_files = list(run_dir.rglob("*report*.json"))
    for rf in report_files:
        try:
            report = json.loads(rf.read_text(encoding="utf-8"))
            if isinstance(report, dict):
                resolved = report.get("resolved", [])
                unresolved = report.get("unresolved", [])
                # Handle both list and non-list (bool/int) formats
                resolved_count = (
                    len(resolved) if isinstance(resolved, list) else int(bool(resolved))
                )
                unresolved_count = (
                    len(unresolved)
                    if isinstance(unresolved, list)
                    else int(bool(unresolved))
                )
                summary["resolved"] = resolved_count
                summary["unresolved"] = unresolved_count
                total_eval = resolved_count + unresolved_count
                summary["resolve_rate"] = (
                    resolved_count / total_eval if total_eval else 0.0
                )
                break
        except (json.JSONDecodeError, OSError):
            continue

    summary["status"] = "complete"
    return summary


def discover_runs(base_dir: Path) -> list[Path]:
    """
    Discover run directories under a base evaluation output directory.

    Looks for directories containing output.jsonl files.
    """
    runs = set()
    for output_file in base_dir.rglob("output.jsonl"):
        runs.add(output_file.parent)
    return sorted(runs)


def print_summary_table(summaries: list[dict]) -> None:
    """Print a formatted summary table."""
    if not summaries:
        print("No results found.")
        return

    print("\n" + "=" * 100)
    print("  Multi-SWE-Bench Evaluation — Aggregate Results")
    print("=" * 100)

    # Table header
    header = (
        f"{'Temperature':>11s} | "
        f"{'Instances':>9s} | "
        f"{'Patches':>7s} | "
        f"{'Patch%':>6s} | "
        f"{'Resolved':>8s} | "
        f"{'Res%':>6s} | "
        f"{'Errors':>6s} | "
        f"{'AvgIter':>7s} | "
        f"{'Cost($)':>8s}"
    )
    print(f"\n  {header}")
    print("  " + "-" * len(header))

    for s in summaries:
        temp = s.get("temperature", "?")
        total = s.get("total_instances", 0)
        patches = s.get("instances_with_patch", 0)
        patch_pct = s.get("patch_rate", 0) * 100
        resolved = s.get("resolved", "–")
        res_pct = s.get("resolve_rate", 0) * 100 if "resolve_rate" in s else 0
        errors = s.get("errors", 0)
        avg_iter = s.get("avg_iterations", 0)
        cost = s.get("total_cost_usd", 0)

        resolved_str = str(resolved) if isinstance(resolved, int) else "–"
        res_pct_str = f"{res_pct:.1f}" if "resolve_rate" in s else "–"

        row = (
            f"{'T=' + str(temp):>11s} | "
            f"{total:>9d} | "
            f"{patches:>7d} | "
            f"{patch_pct:>5.1f}% | "
            f"{resolved_str:>8s} | "
            f"{res_pct_str:>5s}% | "
            f"{errors:>6d} | "
            f"{avg_iter:>7.1f} | "
            f"${cost:>7.2f}"
        )
        print(f"  {row}")

    print()

    # Token summary
    total_tokens = sum(
        s.get("total_input_tokens", 0) + s.get("total_output_tokens", 0)
        for s in summaries
    )
    total_cost = sum(s.get("total_cost_usd", 0) for s in summaries)
    print(f"  Total tokens across all runs: {total_tokens:,}")
    print(f"  Total cost across all runs:   ${total_cost:.2f}")
    print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Aggregate evaluation results across multiple runs"
    )
    parser.add_argument(
        "base_dir",
        type=Path,
        help="Base directory containing evaluation outputs",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Save aggregate results as JSON",
    )
    args = parser.parse_args()

    if not args.base_dir.exists():
        print(f"Error: {args.base_dir} does not exist", file=sys.stderr)
        sys.exit(1)

    runs = discover_runs(args.base_dir)
    if not runs:
        print(f"No runs found under {args.base_dir}", file=sys.stderr)
        sys.exit(1)

    print(f"Found {len(runs)} run(s)")

    summaries = []
    for run_dir in runs:
        print(f"  Analyzing: {run_dir}")
        summary = analyze_run(run_dir)
        summaries.append(summary)

    # Sort by temperature
    summaries.sort(key=lambda s: float(s.get("temperature", "0")))

    print_summary_table(summaries)

    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(summaries, f, indent=2)
        print(f"Results saved to {args.output}")


if __name__ == "__main__":
    main()
