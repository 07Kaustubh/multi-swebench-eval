"""Validate the data formatting pipeline for Rust instances."""

import importlib.util
import json


# Direct import to bypass benchmarks.__init__ (requires fcntl on Linux)
spec = importlib.util.spec_from_file_location(
    "data_change",
    "benchmarks/multiswebench/scripts/data/data_change.py",
)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)
format_data_for_inference = mod.format_data_for_inference

input_file = "benchmarks/multiswebench/data/ByteDance_Seed_Multi_SWE_bench_rust.jsonl"
output_file = "benchmarks/multiswebench/data/rust_formatted.jsonl"
format_data_for_inference(input_file, output_file)

count = 0
with open(output_file, "r", encoding="utf-8") as f:
    for line in f:
        if line.strip():
            count += 1
            if count == 1:
                d = json.loads(line)
                print(f"Keys: {list(d.keys())}")
                print(f"instance_id: {d['instance_id']}")
                print(f"repo: {d['repo']}")
                print(f"base_commit: {d['base_commit'][:12]}...")
                print(f"problem_statement (first 100): {d['problem_statement'][:100]}")
print(f"Total formatted instances: {count}")
