"""Check which target instances exist in the formatted dataset."""

import json

TARGETS = {
    "BurntSushi__ripgrep-954",
    "sharkdp__fd-1162",
    "sharkdp__bat-3075",
    "tokio-rs__tokio-6462",
    "clap-rs__clap-5527",
}

FORMATTED = (
    "benchmarks/multiswebench/data/ByteDance_Seed_Multi_SWE_bench_rust_formatted.jsonl"
)

found: dict[str, dict] = {}
with open(FORMATTED, encoding="utf-8") as f:
    for line in f:
        obj = json.loads(line)
        iid = obj.get("instance_id", "")
        if iid in TARGETS:
            found[iid] = obj

for iid in sorted(found):
    obj = found[iid]
    ps = obj.get("problem_statement", "")
    bc = obj.get("base_commit", "MISSING")
    keys = sorted(obj.keys())
    print(f"{iid}")
    print(f"  keys: {keys}")
    print(f"  problem_statement length: {len(ps)}")
    print(f"  problem_statement preview: {ps[:150]}")
    print(f"  base_commit: {bc}")
    print()

print(f"Found {len(found)}/{len(TARGETS)}")
missing = TARGETS - set(found)
if missing:
    print(f"MISSING: {missing}")
