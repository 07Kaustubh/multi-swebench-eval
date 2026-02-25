#!/usr/bin/env python3
"""Quick metrics calculation for current evaluation results."""

from __future__ import annotations

import json
import math
from collections import defaultdict
from pathlib import Path


def pass_at_k(n: int, c: int, k: int) -> float:
    if n < k:
        return float("nan")
    if c == 0:
        return 0.0
    if c >= n:
        return 1.0
    return 1.0 - math.comb(n - c, k) / math.comb(n, k)


def main() -> None:
    base = Path(
        "eval_outputs/benchmarks__multiswebench__data__multi_instance_eval.jsonl-test/bedrock"
    )

    all_instances = [
        "BurntSushi__ripgrep-954",
        "clap-rs__clap-5527",
        "sharkdp__bat-3075",
        "sharkdp__fd-1162",
        "tokio-rs__tokio-6462",
    ]

    # Find all v4 run dirs (T=0.2 and T=0.8)
    run_dirs = sorted(base.glob("*v4"))
    print(f"Found {len(run_dirs)} v4 run directories:")
    for d in run_dirs:
        print(f"  {d.name}")

    # Collect results per instance across all runs
    instance_results: dict[str, list[dict[str, bool | str | float]]] = defaultdict(list)

    for run_dir in run_dirs:
        output_file = run_dir / "output.jsonl"
        if not output_file.exists():
            print(f"  No output.jsonl in {run_dir.name}")
            continue

        entries = [
            json.loads(line)
            for line in open(output_file, encoding="utf-8", errors="replace")
            if line.strip()
        ]
        temp = "0.8" if "t08" in run_dir.name else "0.2"
        seen_in_run = set()

        for entry in entries:
            iid = entry["instance_id"]
            patch = entry.get("test_result", {}).get("git_patch", "")
            has_patch = bool(patch and patch.strip())
            cost = entry.get("metrics", {}).get("accumulated_cost", 0.0)
            patch_len = len(patch) if has_patch else 0

            instance_results[iid].append({
                "has_patch": has_patch,
                "temperature": temp,
                "run_dir": run_dir.name,
                "cost": cost,
                "patch_len": patch_len,
            })
            seen_in_run.add(iid)

        # Add missing instances as failures
        for iid in all_instances:
            if iid not in seen_in_run:
                instance_results[iid].append({
                    "has_patch": False,
                    "temperature": temp,
                    "run_dir": run_dir.name,
                    "cost": 0.0,
                    "patch_len": 0,
                })

    print("\n" + "=" * 70)
    print("  PATCH GENERATION METRICS (Multi-SWE-bench Rust)")
    print("=" * 70)

    # Per-instance breakdown
    print(
        f"\n{'Instance':<35s} {'Samples':>7s} {'Patches':>7s} {'P@1':>7s} {'Avg Cost':>9s}"
    )
    print("-" * 70)

    k_values = [1, 3]
    agg_sums = {k: 0.0 for k in k_values}
    agg_counts = {k: 0 for k in k_values}

    for iid in all_instances:
        results = instance_results.get(iid, [])
        n = len(results)
        c = sum(1 for r in results if r["has_patch"])
        avg_cost = sum(float(r["cost"]) for r in results) / n if n else 0

        p1 = pass_at_k(n, c, 1)
        p3 = pass_at_k(n, c, 3)

        p1_str = f"{p1:.4f}" if not math.isnan(p1) else "N/A"
        p3_str = f"{p3:.4f}" if not math.isnan(p3) else "N/A"

        print(f"  {iid:<33s} {n:>7d} {c:>7d} {p1_str:>7s} ${avg_cost:>8.3f}")

        for k in k_values:
            p = pass_at_k(n, c, k)
            if not math.isnan(p):
                agg_sums[k] += p
                agg_counts[k] += 1

    print("-" * 70)
    print("\n  Aggregate Pass@K (patch generation):")
    for k in k_values:
        if agg_counts[k] > 0:
            val = agg_sums[k] / agg_counts[k]
            print(f"    Pass@{k}: {val:.4f} ({val * 100:.1f}%)")
        else:
            print(f"    Pass@{k}: N/A")

    # Cost summary
    total_cost = sum(
        float(r["cost"]) for results in instance_results.values() for r in results
    )
    total_samples = sum(len(r) for r in instance_results.values())
    print(f"\n  Total samples: {total_samples}")
    print(f"  Total cost: ${total_cost:.2f}")
    print(f"  Avg cost per instance: ${total_cost / total_samples:.3f}")
    print()


if __name__ == "__main__":
    main()
