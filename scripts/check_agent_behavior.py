#!/usr/bin/env python3
"""Quick analysis of agent behavior from output files."""

import json
import os

base = (
    "eval_outputs/benchmarks__multiswebench__data__single_instance.jsonl-test/bedrock"
)

for dirname_suffix in ["t00-s1", "t02-s3", "t05-s1", "t08-s3"]:
    print(f"\n{'=' * 60}")
    print(f"Run: {dirname_suffix}")
    print(f"{'=' * 60}")

    f = f"{base}/moonshotai.kimi-k2.5_sdk_b498a69_maxiter_30_N_{dirname_suffix}/output.jsonl"
    with open(f, encoding="utf-8") as fh:
        entry = json.loads(fh.readline())

    tr = entry.get("test_result", {})
    print(f"max_iterations_reached: {tr.get('max_iterations_reached')}")
    print(f"error: {entry.get('error', None)}")

    # Check metrics
    metrics = entry.get("metrics", {})
    print(f"cost: ${metrics.get('accumulated_cost', 0):.4f}")
    tokens = metrics.get("accumulated_token_usage", {})
    print(f"tokens in: {tokens.get('prompt_tokens', 0):,}")
    print(f"tokens out: {tokens.get('completion_tokens', 0):,}")

    # Count events by type
    events = entry.get("history", [])
    event_types: dict[str, int] = {}
    for ev in events:
        et = ev.get("action", "")
        if not isinstance(et, str):
            et = str(type(et).__name__)
        if not et:
            et = ev.get("observation", "")
            if not isinstance(et, str):
                et = str(type(et).__name__)
        event_types[et] = event_types.get(et, 0) + 1
    print(f"event count: {len(events)}")
    for et, cnt in sorted(event_types.items(), key=lambda x: -x[1])[:10]:
        print(f"  {et}: {cnt}")
