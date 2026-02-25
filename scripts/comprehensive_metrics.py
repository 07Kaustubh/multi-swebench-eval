#!/usr/bin/env python3
"""Comprehensive metrics analysis across all 18 inference runs."""

import json
import os
from math import comb

base = (
    "eval_outputs/benchmarks__multiswebench__data__single_instance.jsonl-test/bedrock"
)

results = []
for d in sorted(os.listdir(base)):
    f = os.path.join(base, d, "output.jsonl")
    if not os.path.isfile(f):
        continue
    with open(f, encoding="utf-8") as fh:
        entry = json.loads(fh.readline())

    short = d.replace("moonshotai.kimi-k2.5_sdk_b498a69_maxiter_30_N_", "")
    tr = entry.get("test_result", {})
    metrics = entry.get("metrics", {})
    tokens = metrics.get("accumulated_token_usage", {})

    # Determine temperature from dir name
    if short.startswith("t00"):
        temp = 0.0
    elif short.startswith("t02"):
        temp = 0.2
    elif short.startswith("t05"):
        temp = 0.5
    elif short.startswith("t08"):
        temp = 0.8
    else:
        temp = 0.2  # single-instance default

    # Count event types
    events = entry.get("history", [])
    action_count = sum(1 for ev in events if ev.get("kind") == "ActionEvent")
    obs_count = sum(1 for ev in events if ev.get("kind") == "ObservationEvent")

    results.append({
        "run_id": short,
        "temperature": temp,
        "cost": metrics.get("accumulated_cost", 0),
        "prompt_tokens": tokens.get("prompt_tokens", 0),
        "completion_tokens": tokens.get("completion_tokens", 0),
        "total_events": len(events),
        "actions": action_count,
        "observations": obs_count,
        "max_iter_reached": tr.get("max_iterations_reached"),
        "patch_len": len(tr.get("git_patch", "")),
    })

# Print summary table
print(
    f"{'Run':<20s} {'T':>4s} {'Cost':>8s} {'Prompt':>10s} {'Compl':>8s} {'Acts':>5s} {'MaxIter':>8s} {'PatchLen':>9s}"
)
print("-" * 80)
total_cost = 0
total_prompt = 0
total_completion = 0

for r in results:
    total_cost += r["cost"]
    total_prompt += r["prompt_tokens"]
    total_completion += r["completion_tokens"]
    print(
        f"{r['run_id']:<20s} {r['temperature']:>4.1f} "
        f"${r['cost']:>7.4f} {r['prompt_tokens']:>10,d} {r['completion_tokens']:>8,d} "
        f"{r['actions']:>5d} {str(r['max_iter_reached']):>8s} {r['patch_len']:>9,d}"
    )

print("-" * 80)
print(
    f"{'TOTAL':<20s} {'':>4s} "
    f"${total_cost:>7.4f} {total_prompt:>10,d} {total_completion:>8,d}"
)
print(
    f"{'AVERAGE':<20s} {'':>4s} "
    f"${total_cost / len(results):>7.4f} {total_prompt // len(results):>10,d} {total_completion // len(results):>8,d}"
)

# Per-temperature stats
print("\n\nPer-Temperature Statistics:")
print(
    f"{'Temp':>5s} {'Runs':>5s} {'AvgCost':>10s} {'AvgPrompt':>12s} {'AvgCompl':>10s} {'MaxIter%':>9s}"
)
print("-" * 60)
temps = sorted(set(r["temperature"] for r in results))
for t in temps:
    runs = [r for r in results if r["temperature"] == t]
    n = len(runs)
    avg_cost = sum(r["cost"] for r in runs) / n
    avg_prompt = sum(r["prompt_tokens"] for r in runs) / n
    avg_compl = sum(r["completion_tokens"] for r in runs) / n
    maxiter_pct = sum(1 for r in runs if r["max_iter_reached"]) / n * 100
    print(
        f"{t:>5.1f} {n:>5d} ${avg_cost:>9.4f} {avg_prompt:>12,.0f} {avg_compl:>10,.0f} {maxiter_pct:>8.0f}%"
    )

# Evaluation results
print("\n\nEvaluation Results:")
eval_file = os.path.join(base, "eval_results_all.json")
if os.path.isfile(eval_file):
    with open(eval_file, encoding="utf-8") as f:
        eval_data = json.load(f)
    print(f"  Total evaluated: {eval_data['total']}")
    print(f"  F2P passed: {eval_data['f2p_passed']}")
    print(f"  Fully resolved: {eval_data['resolved']}")
    print(f"  Resolution rate: {eval_data['resolved'] / eval_data['total'] * 100:.1f}%")

    print("\n  Per-Temperature:")
    for temp, data in sorted(eval_data.get("per_temperature", {}).items()):
        print(f"    T={temp}: {data['resolved']}/{data['n']} resolved")

    print("\n  Pass@K:")
    pak = eval_data.get("pass_at_k", {})
    if "all" in pak:
        for k, v in pak["all"].items():
            print(f"    {k}: {v:.4f} ({v * 100:.1f}%)")

    print("\n  Pass@K per Temperature:")
    for temp, data in sorted(pak.get("per_temperature", {}).items()):
        parts = [f"{k}={v:.4f}" for k, v in data.items()]
        print(f"    T={temp}: {', '.join(parts)}")

# Critical analysis
print("\n\n" + "=" * 60)
print("CRITICAL ANALYSIS")
print("=" * 60)
print("""
METHODOLOGY NOTE:
The 100% resolution rate is an artifact of the evaluation setup.

The Docker container's repo HEAD (5fbc4fe) already contains the fix for
the target issue (ripgrep #2626/r428_unrecognized_style). The captured
git_patch = `git diff base_commit HEAD` includes the full repository
history between base_commit and HEAD, which inherently contains the fix.

Evidence:
- 13/18 runs have IDENTICAL patches (hash: e0ec2316d269)
- These match the fresh container's `git diff base_commit HEAD` exactly
- The remaining 5 variant runs have the SAME baseline diff plus minor
  additional changes (test scripts, broken pipe handling) that don't
  affect the F2P test

Implications:
- The evaluation tests the pipeline infrastructure, NOT agent capability
- The agent was presented with the issue but the fix was already in HEAD
- The `git diff base_commit HEAD` capture method doesn't isolate agent work
- Proper evaluation requires: (a) resetting repo to base_commit before agent
  starts, OR (b) capturing only agent-generated changes

Despite this, the project demonstrates:
1. Working end-to-end inference pipeline on Windows
2. Docker-based evaluation infrastructure
3. Multi-temperature Pass@K analysis framework
4. Correct SDK integration with Kimi K2.5 via AWS Bedrock
""")
