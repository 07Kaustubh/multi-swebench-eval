#!/usr/bin/env python3
"""
Pass@K Analysis Pipeline for Multi-SWE-Bench.

Combines evaluation results (eval_report.json) with inference metrics (output.jsonl)
to produce comprehensive analysis across temperature settings.

Usage:
    python scripts/analyze_pass_at_k.py eval_outputs/benchmarks__multiswebench__data__single_instance.jsonl-test/
    python scripts/analyze_pass_at_k.py --k 1 5 eval_outputs/
"""

from __future__ import annotations

import argparse
import json
import math
import re
import sys
from collections import defaultdict
from pathlib import Path


def pass_at_k(n: int, c: int, k: int) -> float:
    """Unbiased Pass@k estimator (Chen et al., 2021)."""
    if n < k:
        return float("nan")
    if c == 0:
        return 0.0
    if c >= n:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def extract_temp_from_dir(dir_name: str) -> str | None:
    """Extract temperature label from directory name like ..._N_t02-s1."""
    match = re.search(r"_N_t(\d+)-s\d+$", dir_name)
    if match:
        temp_code = match.group(1)
        # Convert: t00 -> 0.0, t02 -> 0.2, t05 -> 0.5, t08 -> 0.8
        return f"0.{temp_code[1:]}" if len(temp_code) == 2 else temp_code
    # Legacy dir naming
    match = re.search(r"_N_single-instance$", dir_name)
    if match:
        return "0.2"  # Known original config
    return None


def extract_sample_from_dir(dir_name: str) -> int | None:
    """Extract sample number from directory name like ..._N_t02-s1."""
    match = re.search(r"-s(\d+)$", dir_name)
    if match:
        return int(match.group(1))
    return None


def load_inference_metrics(output_path: Path) -> dict:
    """Extract LLM metrics from output.jsonl entry."""
    with open(output_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entry = json.loads(line)
                metrics = entry.get("metrics", {})
                has_patch = bool(
                    entry.get("test_result", {}).get("git_patch", "").strip()
                )
                return {
                    "instance_id": entry.get("instance_id", ""),
                    "has_patch": has_patch,
                    "cost": metrics.get("accumulated_cost", 0),
                    "prompt_tokens": metrics.get("accumulated_token_usage", {}).get(
                        "prompt_tokens", 0
                    ),
                    "completion_tokens": metrics.get(
                        "accumulated_token_usage", {}
                    ).get("completion_tokens", 0),
                    "n_llm_calls": metrics.get("accumulated_llm_calls", 0),
                    "error": entry.get("error"),
                }
    return {}


def load_eval_report(report_path: Path) -> dict:
    """Load evaluation report."""
    with open(report_path, "r", encoding="utf-8") as f:
        return json.load(f)


def analyze_runs(base_dir: Path, k_values: list[int]) -> dict:
    """
    Analyze all runs under base_dir and compute Pass@K.

    Returns a comprehensive analysis dict.
    """
    # Discover all output directories
    output_dirs = sorted(
        [p.parent for p in base_dir.rglob("output.jsonl")]
    )

    if not output_dirs:
        print(f"No output.jsonl files found under {base_dir}")
        sys.exit(1)

    # Group runs by temperature
    temp_runs: dict[str, list[dict]] = defaultdict(list)

    for od in output_dirs:
        dir_name = od.name
        temp = extract_temp_from_dir(dir_name)
        sample = extract_sample_from_dir(dir_name)

        if temp is None:
            print(f"  Warning: Could not determine temperature for {dir_name}")
            continue

        # Load inference metrics
        metrics = load_inference_metrics(od / "output.jsonl")
        metrics["dir"] = str(od)
        metrics["temperature"] = temp
        metrics["sample"] = sample

        # Load eval report if available
        report_path = od / "eval_report.json"
        if report_path.exists():
            report = load_eval_report(report_path)
            iid = metrics.get("instance_id", "")
            metrics["resolved"] = iid in report.get("resolved", [])
        else:
            metrics["resolved"] = None  # Not yet evaluated

        temp_runs[temp].append(metrics)

    # Compute Pass@K per temperature
    results_by_temp = {}
    for temp in sorted(temp_runs.keys()):
        runs = temp_runs[temp]
        n = len(runs)
        c_resolved = sum(1 for r in runs if r.get("resolved") is True)
        c_has_patch = sum(1 for r in runs if r.get("has_patch"))
        c_evaluated = sum(1 for r in runs if r.get("resolved") is not None)

        # Cost statistics
        costs = [r.get("cost", 0) for r in runs if r.get("cost")]
        prompt_tokens = [r.get("prompt_tokens", 0) for r in runs]
        completion_tokens = [r.get("completion_tokens", 0) for r in runs]
        n_calls = [r.get("n_llm_calls", 0) for r in runs]

        temp_result = {
            "temperature": temp,
            "n_samples": n,
            "n_evaluated": c_evaluated,
            "n_resolved": c_resolved,
            "n_has_patch": c_has_patch,
            "patch_rate": c_has_patch / n if n > 0 else 0,
            "cost": {
                "total": sum(costs),
                "mean": sum(costs) / len(costs) if costs else 0,
                "min": min(costs) if costs else 0,
                "max": max(costs) if costs else 0,
            },
            "tokens": {
                "mean_prompt": sum(prompt_tokens) / n if n > 0 else 0,
                "mean_completion": sum(completion_tokens) / n if n > 0 else 0,
                "total_prompt": sum(prompt_tokens),
                "total_completion": sum(completion_tokens),
            },
            "llm_calls": {
                "mean": sum(n_calls) / n if n > 0 else 0,
                "total": sum(n_calls),
            },
            "pass_at_k": {},
            "runs": runs,
        }

        # Compute Pass@K if we have evaluation results
        if c_evaluated > 0:
            for k in k_values:
                p = pass_at_k(c_evaluated, c_resolved, k)
                temp_result["pass_at_k"][f"pass@{k}"] = p

        results_by_temp[temp] = temp_result

    # Overall statistics
    all_runs = [r for runs in temp_runs.values() for r in runs]
    overall = {
        "total_runs": len(all_runs),
        "total_cost": sum(r.get("cost", 0) for r in all_runs),
        "total_prompt_tokens": sum(r.get("prompt_tokens", 0) for r in all_runs),
        "total_completion_tokens": sum(
            r.get("completion_tokens", 0) for r in all_runs
        ),
        "temperatures": sorted(temp_runs.keys()),
    }

    return {
        "by_temperature": results_by_temp,
        "overall": overall,
        "k_values": k_values,
    }


def print_analysis(analysis: dict) -> None:
    """Pretty-print the analysis results."""
    print("\n" + "=" * 70)
    print("  Pass@K Analysis — Multi-SWE-Bench (Rust) — Kimi K2.5")
    print("=" * 70)

    overall = analysis["overall"]
    print(f"\n  Total runs: {overall['total_runs']}")
    print(f"  Total cost: ${overall['total_cost']:.3f}")
    print(f"  Temperatures: {', '.join(overall['temperatures'])}")

    k_values = analysis["k_values"]

    # Header
    header = f"\n  {'Temp':>5s} | {'N':>3s} | {'Patch%':>6s} | {'Resolved':>8s}"
    for k in k_values:
        header += f" | {'P@'+str(k):>6s}"
    header += f" | {'Avg Cost':>8s} | {'Avg Calls':>9s}"
    print(header)
    print("  " + "-" * (len(header) - 2))

    for temp in sorted(analysis["by_temperature"].keys()):
        data = analysis["by_temperature"][temp]
        line = f"  {temp:>5s} | {data['n_samples']:>3d} | {data['patch_rate']*100:>5.1f}% | {data['n_resolved']:>3d}/{data['n_evaluated']:>3d}  "
        for k in k_values:
            p = data["pass_at_k"].get(f"pass@{k}")
            if p is not None and not math.isnan(p):
                line += f" | {p*100:>5.1f}%"
            else:
                line += f" | {'N/A':>6s}"
        line += f" | ${data['cost']['mean']:>6.3f} | {data['llm_calls']['mean']:>8.1f}"
        print(line)

    print()


def main():
    parser = argparse.ArgumentParser(
        description="Analyze Pass@K results for Multi-SWE-Bench evaluation"
    )
    parser.add_argument(
        "base_dir",
        type=Path,
        help="Base directory containing evaluation outputs",
    )
    parser.add_argument(
        "--k",
        nargs="+",
        type=int,
        default=[1, 5],
        help="K values for Pass@K (default: 1 5)",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Save analysis as JSON",
    )
    args = parser.parse_args()

    analysis = analyze_runs(args.base_dir, args.k)
    print_analysis(analysis)

    if args.output:
        # Sanitize NaN values
        def sanitize(obj: object) -> object:
            if isinstance(obj, float) and math.isnan(obj):
                return None
            return obj

        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(analysis, f, indent=2, default=sanitize)
        print(f"Analysis saved to {args.output}")


if __name__ == "__main__":
    main()
