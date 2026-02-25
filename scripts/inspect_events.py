#!/usr/bin/env python3
"""Inspect event structure from an output file."""

import json

f = "eval_outputs/benchmarks__multiswebench__data__single_instance.jsonl-test/bedrock/moonshotai.kimi-k2.5_sdk_b498a69_maxiter_30_N_t00-s1/output.jsonl"
with open(f, encoding="utf-8") as fh:
    entry = json.loads(fh.readline())

events = entry.get("history", [])
print(f"Total events: {len(events)}")

for i, ev in enumerate(events[:5]):
    print(f"\n--- Event {i} ---")
    print(f"Keys: {list(ev.keys())[:15]}")
    action = ev.get("action")
    if isinstance(action, dict):
        print(f"action type: {action.get('action', action.get('type', '?'))}")
        if "command" in action:
            cmd = action["command"]
            print(f"  command: {cmd[:200] if isinstance(cmd, str) else cmd}")
    elif isinstance(action, str):
        print(f"action: {action[:200]}")

    obs = ev.get("observation")
    if isinstance(obs, dict):
        print(f"obs type: {obs.get('observation', obs.get('type', '?'))}")
    elif isinstance(obs, str):
        print(f"obs: {obs[:200]}")

# Also look for CmdRunAction or similar
print("\n\n=== Agent commands summary ===")
for i, ev in enumerate(events):
    action = ev.get("action")
    if isinstance(action, dict):
        atype = action.get("action", action.get("type", ""))
        if "run" in str(atype).lower() or "cmd" in str(atype).lower():
            cmd = action.get("command", action.get("args", {}).get("command", ""))
            if isinstance(cmd, str) and cmd:
                print(f"  [{i}] {cmd[:150]}")
        elif "message" in str(atype).lower():
            msg = action.get("message", action.get("content", ""))
            if isinstance(msg, str):
                print(f"  [{i}] MSG: {msg[:150]}")
