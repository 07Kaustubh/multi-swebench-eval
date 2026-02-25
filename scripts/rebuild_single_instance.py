#!/usr/bin/env python3
"""Rebuild single_instance.jsonl with test data from raw dataset."""
import json

# Read the raw instance
with open("benchmarks/multiswebench/data/ByteDance_Seed_Multi_SWE_bench_rust.jsonl", "r", encoding="utf-8") as f:
    for line in f:
        d = json.loads(line)
        if d.get("instance_id") == "BurntSushi__ripgrep-2626":
            raw = d
            break

# Build the formatted instance WITH test data
org = raw.get("org", "")
repo_name = raw.get("repo", "")
number = str(raw.get("number", ""))

item = {}
item["repo"] = f"{org}/{repo_name}"
item["instance_id"] = f"{org}__{repo_name}-{number}"

resolved_issue = raw["resolved_issues"][0]
title = resolved_issue.get("title") or ""
body = resolved_issue.get("body") or ""
item["problem_statement"] = title + "\n" + body

# Extract test names from f2p_tests and p2p_tests
item["FAIL_TO_PASS"] = list(raw.get("f2p_tests", {}).keys())
item["PASS_TO_PASS"] = list(raw.get("p2p_tests", {}).keys())
item["base_commit"] = raw["base"].get("sha", "")
item["version"] = "0.1"
item["test_patch"] = raw.get("test_patch", "")

# Also include raw test details for our evaluator
item["f2p_tests"] = raw.get("f2p_tests", {})
item["p2p_tests"] = raw.get("p2p_tests", {})

with open("benchmarks/multiswebench/data/single_instance.jsonl", "w", encoding="utf-8") as f:
    f.write(json.dumps(item, ensure_ascii=False) + "\n")

print(f"Written instance: {item['instance_id']}")
print(f"FAIL_TO_PASS: {item['FAIL_TO_PASS']}")
print(f"PASS_TO_PASS count: {len(item['PASS_TO_PASS'])}")
print(f"test_patch length: {len(item['test_patch'])}")
print(f"base_commit: {item['base_commit']}")
