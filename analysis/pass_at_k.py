#!/usr/bin/env python3
"""
Pass@K Calculator for Multi-SWE-Bench Evaluation.

Computes unbiased Pass@K metrics across multiple inference runs
following the Codex (Chen et al., 2021) estimator:

    Pass@k = 1 - C(n-c, k) / C(n, k)

where n = total samples, c = correct samples, k = desired pass count.

Usage:
    python analysis/pass_at_k.py results/          # all runs under results/
    python analysis/pass_at_k.py run1/ run2/ run3/  # specific run dirs
    python analysis/pass_at_k.py --k 1 3 5 results/
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections import defaultdict
from pathlib import Path


def _comb(n: int, k: int) -> int:
    """Compute C(n, k) safely, returning 0 when k > n."""
    if k > n or k < 0:
        return 0
    return math.comb(n, k)


def pass_at_k(n: int, c: int, k: int) -> float:
    """
    Unbiased Pass@k estimator from Chen et al. (2021).

    Args:
        n: Total number of samples generated for this instance.
        c: Number of correct (resolved) samples.
        k: The k in Pass@k.

    Returns:
        Estimated probability that at least one of k samples is correct.
    """
    if n < k:
        # Not enough samples to compute Pass@k for this instance
        return float("nan")
    if c == 0:
        return 0.0
    if c >= n:
        return 1.0
    # 1 - C(n-c, k) / C(n, k)
    return 1.0 - _comb(n - c, k) / _comb(n, k)


def load_report(report_path: Path) -> dict:
    """Load a final_report.json or .report.json file."""
    with open(report_path, "r", encoding="utf-8") as f:
        return json.load(f)


def load_output_jsonl(output_path: Path) -> list[dict]:
    """Load an output.jsonl file."""
    results = []
    with open(output_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                results.append(json.loads(line))
    return results


def find_run_results(run_dirs: list[Path]) -> dict[str, list[dict]]:
    """
    Discover evaluation results across run directories.

    Returns:
        Dict mapping instance_id -> list of result dicts from different runs.
        Each result dict contains at minimum: instance_id, resolved (bool).
    """
    instance_results: dict[str, list[dict]] = defaultdict(list)

    for run_dir in run_dirs:
        run_dir = run_dir.resolve()

        # Strategy 1: Look for report.json / final_report.json
        report_files = list(run_dir.rglob("*report*.json"))
        found_valid_report = False
        if report_files:
            for report_file in report_files:
                try:
                    report = load_report(report_file)
                    # Multi-SWE-Bench report format: {"resolved": [...], "unresolved": [...]}
                    resolved_ids = set()
                    if isinstance(report, dict):
                        raw_resolved = report.get("resolved", [])
                        raw_unresolved = report.get("unresolved", [])
                        # Handle both list and non-list (bool/int) formats
                        if not isinstance(raw_resolved, list):
                            continue  # Skip non-list report formats
                        if not isinstance(raw_unresolved, list):
                            raw_unresolved = []
                        for instance_id in raw_resolved:
                            resolved_ids.add(instance_id)
                        all_ids = set(raw_resolved) | set(raw_unresolved)
                        for instance_id in all_ids:
                            instance_results[instance_id].append({
                                "instance_id": instance_id,
                                "resolved": instance_id in resolved_ids,
                                "run_dir": str(run_dir),
                                "source": str(report_file),
                            })
                        found_valid_report = True
                except (json.JSONDecodeError, KeyError) as e:
                    print(
                        f"Warning: Could not parse {report_file}: {e}", file=sys.stderr
                    )
            if found_valid_report:
                continue

        # Strategy 2: Look for output.jsonl and check for git patches
        output_files = list(run_dir.rglob("output.jsonl"))
        for output_file in output_files:
            try:
                entries = load_output_jsonl(output_file)
                for entry in entries:
                    instance_id = entry.get("instance_id", "")
                    if not instance_id:
                        continue
                    # Without a report, we can only check if a patch was generated
                    git_patch = entry.get("test_result", {}).get("git_patch", "")
                    has_patch = bool(git_patch and git_patch.strip())
                    instance_results[instance_id].append({
                        "instance_id": instance_id,
                        "resolved": False,  # Unknown without eval; conservative
                        "has_patch": has_patch,
                        "run_dir": str(run_dir),
                        "source": str(output_file),
                    })
            except (json.JSONDecodeError, KeyError) as e:
                print(f"Warning: Could not parse {output_file}: {e}", file=sys.stderr)

    return dict(instance_results)


def compute_pass_at_k(
    instance_results: dict[str, list[dict]],
    k_values: list[int],
) -> dict:
    """
    Compute Pass@k for each instance and aggregate.

    Returns:
        Dict with:
          - "per_instance": {instance_id: {k: pass@k}}
          - "aggregate": {k: mean_pass@k}
          - "stats": {n_instances, min_samples, max_samples, ...}
    """
    per_instance: dict[str, dict[str, float]] = {}
    aggregate_sums: dict[int, float] = {k: 0.0 for k in k_values}
    aggregate_counts: dict[int, int] = {k: 0 for k in k_values}

    sample_counts = []

    for instance_id, results in sorted(instance_results.items()):
        n = len(results)
        c = sum(1 for r in results if r.get("resolved", False))
        sample_counts.append(n)

        per_instance[instance_id] = {"n": n, "c": c}
        for k in k_values:
            p = pass_at_k(n, c, k)
            per_instance[instance_id][f"pass@{k}"] = p
            if not math.isnan(p):
                aggregate_sums[k] += p
                aggregate_counts[k] += 1

    aggregate = {}
    for k in k_values:
        if aggregate_counts[k] > 0:
            aggregate[f"pass@{k}"] = aggregate_sums[k] / aggregate_counts[k]
        else:
            aggregate[f"pass@{k}"] = float("nan")

    stats = {
        "n_instances": len(instance_results),
        "min_samples_per_instance": min(sample_counts) if sample_counts else 0,
        "max_samples_per_instance": max(sample_counts) if sample_counts else 0,
        "avg_samples_per_instance": (
            sum(sample_counts) / len(sample_counts) if sample_counts else 0
        ),
        "total_samples": sum(sample_counts),
        "k_values": k_values,
        "instances_with_valid_pass_at_k": {
            f"k={k}": aggregate_counts[k] for k in k_values
        },
    }

    return {
        "per_instance": per_instance,
        "aggregate": aggregate,
        "stats": stats,
    }


def print_results(results: dict, verbose: bool = False) -> None:
    """Pretty-print Pass@k results."""
    stats = results["stats"]
    aggregate = results["aggregate"]
    per_instance = results["per_instance"]

    print("\n" + "=" * 60)
    print("  Pass@K Results — Multi-SWE-Bench (Rust)")
    print("=" * 60)

    print(f"\n  Instances evaluated:  {stats['n_instances']}")
    print(f"  Total samples:        {stats['total_samples']}")
    print(
        f"  Samples/instance:     {stats['min_samples_per_instance']}"
        f"–{stats['max_samples_per_instance']}"
        f" (avg {stats['avg_samples_per_instance']:.1f})"
    )

    print("\n  Aggregate Metrics:")
    print("  " + "-" * 30)
    for metric, value in sorted(aggregate.items()):
        if math.isnan(value):
            print(f"  {metric:>12s}:  N/A (insufficient samples)")
        else:
            print(f"  {metric:>12s}:  {value:.4f}  ({value * 100:.1f}%)")

    if verbose and per_instance:
        print(f"\n  Per-Instance Breakdown ({len(per_instance)} instances):")
        print("  " + "-" * 60)
        header = f"  {'Instance ID':<40s} {'n':>3s} {'c':>3s}"
        for k in stats["k_values"]:
            header += f" {'P@' + str(k):>7s}"
        print(header)
        print("  " + "-" * 60)

        for iid, metrics in sorted(per_instance.items()):
            line = f"  {iid:<40s} {int(metrics['n']):>3d} {int(metrics['c']):>3d}"
            for k in stats["k_values"]:
                p = metrics.get(f"pass@{k}", float("nan"))
                if math.isnan(p):
                    line += f" {'N/A':>7s}"
                else:
                    line += f" {p:>7.4f}"
            print(line)

    print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Compute Pass@K metrics for Multi-SWE-Bench evaluation runs"
    )
    parser.add_argument(
        "run_dirs",
        nargs="+",
        type=Path,
        help="Directories containing evaluation results (output.jsonl or report.json)",
    )
    parser.add_argument(
        "--k",
        nargs="+",
        type=int,
        default=[1, 3, 5],
        help="K values for Pass@K (default: 1 3 5)",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Show per-instance breakdown",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Save results as JSON to this path",
    )
    args = parser.parse_args()

    # Validate directories
    run_dirs = []
    for d in args.run_dirs:
        if d.is_dir():
            run_dirs.append(d)
        elif d.is_file():
            # Assume it's a direct result file; use parent dir
            run_dirs.append(d.parent)
        else:
            print(f"Warning: {d} does not exist, skipping", file=sys.stderr)

    if not run_dirs:
        print("Error: No valid run directories found", file=sys.stderr)
        sys.exit(1)

    print(
        f"Scanning {len(run_dirs)} run director{'ies' if len(run_dirs) > 1 else 'y'}..."
    )
    instance_results = find_run_results(run_dirs)

    if not instance_results:
        print(
            "Error: No evaluation results found in the specified directories",
            file=sys.stderr,
        )
        sys.exit(1)

    results = compute_pass_at_k(instance_results, args.k)
    print_results(results, verbose=args.verbose)

    if args.output:
        # Serialize, converting NaN to null
        def sanitize(obj: object) -> object:
            if isinstance(obj, float) and math.isnan(obj):
                return None
            return obj

        with open(args.output, "w", encoding="utf-8") as f:
            json.dump(results, f, indent=2, default=sanitize)
        print(f"Results saved to {args.output}")


if __name__ == "__main__":
    main()
