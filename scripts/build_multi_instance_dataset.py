"""Build a curated multi-instance JSONL dataset for cross-repo evaluation.

Picks one small-patch instance per repo from the **formatted** dataset
(which has proper ``problem_statement`` and ``base_commit`` fields),
creating a diverse evaluation set covering 5 distinct Rust projects.
"""

import json
import os
import sys


# Use the formatted dataset – it contains ``problem_statement`` and
# ``base_commit`` fields that the Jinja2 prompt template expects.
FORMATTED_DATASET = os.path.join(
    "benchmarks",
    "multiswebench",
    "data",
    "ByteDance_Seed_Multi_SWE_bench_rust_formatted.jsonl",
)

# Target instances: one per repo, small patches (agent-feasible)
TARGET_IDS = {
    "BurntSushi__ripgrep-954",  # patch=14, exit code 2 for errors
    "sharkdp__fd-1162",  # patch=14, fix --threads/-j parsing
    "sharkdp__bat-3075",  # patch=14, don't output theme to pipe
    "tokio-rs__tokio-6462",  # patch=17, allow if let Some() in select
    "clap-rs__clap-5527",  # patch=14, report correct num_args on too-few
}

OUTPUT = os.path.join(
    "benchmarks", "multiswebench", "data", "multi_instance_eval.jsonl"
)


def main() -> None:
    if not os.path.isfile(FORMATTED_DATASET):
        print(
            f"ERROR: formatted dataset not found: {FORMATTED_DATASET}", file=sys.stderr
        )
        sys.exit(1)

    found: dict[str, dict] = {}
    with open(FORMATTED_DATASET, encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            iid = obj.get("instance_id", "")
            if iid in TARGET_IDS:
                found[iid] = obj

    missing = TARGET_IDS - set(found)
    if missing:
        print(f"ERROR: missing instances: {missing}", file=sys.stderr)
        sys.exit(1)

    with open(OUTPUT, "w", encoding="utf-8") as out:
        for iid in sorted(found):
            obj = found[iid]
            ps_len = len(obj.get("problem_statement", ""))
            bc = obj.get("base_commit", "MISSING")
            print(f"  {iid:45s}  ps_len={ps_len:5d}  base_commit={bc[:12]}")
            out.write(json.dumps(obj) + "\n")

    print(f"\nWrote {len(found)} instances to {OUTPUT}")


if __name__ == "__main__":
    main()
