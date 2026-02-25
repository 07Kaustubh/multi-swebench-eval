"""Quick check of v3 evaluation results."""

import json
import os

V3DIR = os.path.join(
    "eval_outputs",
    "benchmarks__multiswebench__data__multi_instance_eval.jsonl-test",
    "bedrock",
    "moonshotai.kimi-k2.5_sdk_b498a69_maxiter_30_N_multi-5repo-v3",
)

for attempt in range(1, 4):
    fname = os.path.join(V3DIR, f"output.critic_attempt_{attempt}.jsonl")
    if not os.path.isfile(fname):
        print(f"Attempt {attempt}: NOT FOUND")
        continue
    print(f"=== Attempt {attempt} ===")
    with open(fname, encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            iid = obj.get("instance_id", "?")
            tr = obj.get("test_result") or {}
            patch = tr.get("git_patch", "") or ""
            metrics = obj.get("metrics") or {}
            cost = metrics.get("accumulated_cost", 0)
            error = obj.get("error", {}) or {}
            err_msg = (
                error.get("message", "") if isinstance(error, dict) else str(error)
            )
            status = "PATCH" if patch else "NO PATCH"
            if err_msg:
                status += f" (err: {err_msg[:60]})"
            print(f"  {iid:45s}  {status:20s}  patch={len(patch):5d}  cost=${cost:.4f}")
    print()

# Also check errors
err_file = os.path.join(V3DIR, "output_errors.jsonl")
if os.path.isfile(err_file):
    print("=== Errors ===")
    with open(err_file, encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            iid = obj.get("instance_id", "?")
            error = obj.get("error", {}) or {}
            if isinstance(error, dict):
                msg = error.get("message", "")[:100]
            else:
                msg = str(error)[:100]
            print(f"  {iid:45s}  {msg}")
