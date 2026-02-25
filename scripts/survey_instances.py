"""Survey all Multi-SWE-bench Rust instances for dataset selection."""

import json
import os

hf_dir = os.path.join(
    "benchmarks",
    "multiswebench",
    "data",
    "hf_cache",
    "datasets--ByteDance-Seed--Multi-SWE-bench",
    "snapshots",
    "85a3cf39ae22a2439f472d2525a2e07ca18809af",
    "rust",
)

for fname in sorted(os.listdir(hf_dir)):
    if not fname.endswith(".jsonl"):
        continue
    fpath = os.path.join(hf_dir, fname)
    with open(fpath) as f:
        for line in f:
            obj = json.loads(line)
            patch_lines = len(obj.get("fix_patch", "").split("\n"))
            ft = obj.get("fixed_tests", {})
            test_count = (
                len(ft.get("fixed_tests_content", {})) if isinstance(ft, dict) else 0
            )
            title = obj.get("title", "")[:80]
            iid = obj["instance_id"]
            print(f"{iid:45s}  patch={patch_lines:3d}  tests={test_count}  {title}")
