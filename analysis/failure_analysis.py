#!/usr/bin/env python3
"""
Failure Analysis for Multi-SWE-Bench Evaluation.

Categorizes failures across inference runs to identify patterns
in model reasoning, tool use, and patch generation.

Failure Categories:
  - no_patch:       Agent produced no git diff at all
  - empty_patch:    Agent produced a diff that only contains whitespace changes
  - wrong_file:     Patch modifies files not related to the issue
  - compile_error:  Patch produces code that fails to compile (Rust: cargo build)
  - test_failure:   Patch compiles but fails tests
  - partial_fix:    Some tests pass, some still fail
  - timeout:        Agent exceeded max iterations without finishing
  - agent_error:    Runtime/API error during the agent conversation

Usage:
    python analysis/failure_analysis.py eval_outputs/run1/
    python analysis/failure_analysis.py eval_outputs/ --output analysis/failures.json
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path


def classify_failure(entry: dict, report_data: dict | None = None) -> str:
    """
    Classify a single instance's failure mode.

    Args:
        entry: An output.jsonl entry for one instance.
        report_data: Optional evaluation report data.

    Returns:
        Failure category string, or "resolved" if successful.
    """
    instance_id = entry.get("instance_id", "")

    # Check if resolved via report
    if report_data:
        resolved_ids = report_data.get("resolved", [])
        if instance_id in resolved_ids:
            return "resolved"

    # Check for agent errors
    error = entry.get("error")
    if error:
        error_str = str(error).lower()
        if "timeout" in error_str or "max_iteration" in error_str:
            return "timeout"
        if "api" in error_str or "rate_limit" in error_str:
            return "api_error"
        return "agent_error"

    # Check git patch
    test_result = entry.get("test_result", {})
    git_patch = test_result.get("git_patch", "")

    if not git_patch or not git_patch.strip():
        # Check if it was a timeout based on metrics
        metrics = entry.get("metrics", {})
        if isinstance(metrics, dict):
            iterations = metrics.get("accumulated_iterations", 0)
            max_iter = 500  # Default
            if iterations and iterations >= max_iter * 0.95:
                return "timeout"
        return "no_patch"

    # Analyze patch content
    patch_lines = git_patch.strip().split("\n")
    diff_lines = [
        line for line in patch_lines if line.startswith("+") or line.startswith("-")
    ]
    # Filter out header lines (--- and +++)
    content_lines = [
        line
        for line in diff_lines
        if not line.startswith("---") and not line.startswith("+++")
    ]

    if not content_lines:
        return "empty_patch"

    # Check if only whitespace changes
    meaningful_changes = [
        line
        for line in content_lines
        if line[1:].strip()  # Strip change marker and check remaining
    ]
    if not meaningful_changes:
        return "empty_patch"

    # If we have a report indicating unresolved, it's a wrong fix
    if report_data and instance_id in report_data.get("unresolved", []):
        # Could be compile error, test failure, or wrong file
        # We mark as test_failure by default since the patch exists but didn't resolve
        return "test_failure"

    # Without eval report, we don't know if it passes tests
    # Mark as "pending_eval" - has a patch but not yet evaluated
    return "pending_eval"


def extract_patch_stats(git_patch: str) -> dict:
    """Extract statistics from a git patch."""
    if not git_patch or not git_patch.strip():
        return {"files_changed": 0, "insertions": 0, "deletions": 0, "files": []}

    files = set()
    insertions = 0
    deletions = 0

    for line in git_patch.split("\n"):
        if line.startswith("diff --git"):
            m = re.search(r"b/(.*)", line)
            if m:
                files.add(m.group(1))
        elif line.startswith("+") and not line.startswith("+++"):
            insertions += 1
        elif line.startswith("-") and not line.startswith("---"):
            deletions += 1

    return {
        "files_changed": len(files),
        "insertions": insertions,
        "deletions": deletions,
        "files": sorted(files),
    }


def analyze_run(run_dir: Path) -> dict:
    """Analyze failures in a single run directory."""
    output_files = list(run_dir.rglob("output.jsonl"))
    if not output_files:
        return {"error": f"No output.jsonl found in {run_dir}"}

    # Load evaluation report if available
    report_data = None
    report_files = list(run_dir.rglob("*report*.json"))
    for rf in report_files:
        try:
            report_data = json.loads(rf.read_text(encoding="utf-8"))
            if isinstance(report_data, dict) and "resolved" in report_data:
                break
        except (json.JSONDecodeError, OSError):
            report_data = None

    all_entries = []
    for of in output_files:
        with open(of, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        all_entries.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue

    # Classify each instance
    categories: Counter = Counter()
    detailed_failures: dict[str, list[dict]] = defaultdict(list)
    patch_size_by_category: dict[str, list[int]] = defaultdict(list)

    for entry in all_entries:
        instance_id = entry.get("instance_id", "unknown")
        category = classify_failure(entry, report_data)
        categories[category] += 1

        git_patch = entry.get("test_result", {}).get("git_patch", "")
        patch_stats = extract_patch_stats(git_patch)

        detail = {
            "instance_id": instance_id,
            "category": category,
            "patch_stats": patch_stats,
        }

        # Add iteration/token info
        metrics = entry.get("metrics", {})
        if isinstance(metrics, dict):
            detail["iterations"] = metrics.get("accumulated_iterations", 0)
            detail["input_tokens"] = metrics.get("accumulated_input_tokens", 0)
            detail["output_tokens"] = metrics.get("accumulated_output_tokens", 0)
            detail["cost"] = metrics.get("accumulated_cost", 0)

        if entry.get("error"):
            detail["error_message"] = str(entry["error"])[:200]

        detailed_failures[category].append(detail)
        total_changes = patch_stats["insertions"] + patch_stats["deletions"]
        patch_size_by_category[category].append(total_changes)

    # Build summary
    total = len(all_entries)
    summary = {
        "run_dir": str(run_dir),
        "total_instances": total,
        "category_counts": dict(categories.most_common()),
        "category_rates": {
            cat: count / total if total else 0 for cat, count in categories.items()
        },
        "avg_patch_size_by_category": {
            cat: sum(sizes) / len(sizes) if sizes else 0
            for cat, sizes in patch_size_by_category.items()
        },
        "detailed_failures": {
            cat: failures
            for cat, failures in detailed_failures.items()
            if cat != "resolved"
        },
    }

    return summary


def print_failure_report(analysis: dict) -> None:
    """Pretty-print failure analysis."""
    print("\n" + "=" * 70)
    print("  Failure Analysis — Multi-SWE-Bench (Rust)")
    print("=" * 70)

    total = analysis.get("total_instances", 0)
    counts = analysis.get("category_counts", {})
    rates = analysis.get("category_rates", {})
    avg_patch = analysis.get("avg_patch_size_by_category", {})

    print(f"\n  Total instances: {total}")
    print(f"\n  {'Category':<18s} {'Count':>6s} {'Rate':>7s}  {'Avg Patch Size':>14s}")
    print("  " + "-" * 50)

    # Order: resolved first, then failures by count
    ordered = ["resolved"] + [
        c for c in sorted(counts.keys(), key=lambda x: -counts[x]) if c != "resolved"
    ]

    for cat in ordered:
        if cat not in counts:
            continue
        count = counts[cat]
        rate = rates.get(cat, 0)
        avg_p = avg_patch.get(cat, 0)
        marker = " *" if cat == "resolved" else ""
        print(f"  {cat:<18s} {count:>6d} {rate:>6.1%}  {avg_p:>14.1f}{marker}")

    # Show top failed instances
    failures = analysis.get("detailed_failures", {})
    for cat in ["no_patch", "timeout", "agent_error", "test_failure"]:
        if cat in failures and failures[cat]:
            print(f"\n  Top {cat} instances:")
            for f in failures[cat][:5]:
                iid = f["instance_id"]
                iters = f.get("iterations", "?")
                cost = f.get("cost", 0)
                err = f.get("error_message", "")
                print(f"    - {iid} (iters={iters}, cost=${cost:.3f})")
                if err:
                    print(f"      Error: {err[:80]}")

    print()


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Analyze failure modes in Multi-SWE-Bench evaluation runs"
    )
    parser.add_argument(
        "run_dirs",
        nargs="+",
        type=Path,
        help="Run directories to analyze",
    )
    parser.add_argument(
        "--output",
        "-o",
        type=Path,
        help="Save analysis as JSON",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Show all failed instance details",
    )
    args = parser.parse_args()

    for run_dir in args.run_dirs:
        if not run_dir.exists():
            print(f"Warning: {run_dir} does not exist, skipping", file=sys.stderr)
            continue

        analysis = analyze_run(run_dir)
        if "error" in analysis:
            print(f"Error: {analysis['error']}", file=sys.stderr)
            continue

        print_failure_report(analysis)

    if args.output and len(args.run_dirs) == 1:
        last_analysis = analyze_run(args.run_dirs[0])
        with open(args.output, "w", encoding="utf-8") as f:
            # Remove detailed_failures for file output unless verbose
            output_data = last_analysis.copy()
            if not args.verbose:
                output_data.pop("detailed_failures", None)
            json.dump(output_data, f, indent=2)
        print(f"Analysis saved to {args.output}")


if __name__ == "__main__":
    main()
