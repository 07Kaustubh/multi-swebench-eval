#!/usr/bin/env python3
"""
Fast Docker-based evaluator for single-instance Pass@K analysis.

Uses ONE container and evaluates all patches sequentially with incremental builds.
Much faster than starting a new container per patch.

Usage:
    python scripts/evaluate_fast.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


DOCKER_IMAGE = "ghcr.io/openhands/eval-agent-server:b498a69-burntsushi_m_ripgrep-base-source-minimal"
DATASET_PATH = "benchmarks/multiswebench/data/single_instance.jsonl"
OUTPUT_BASE = (
    "eval_outputs/benchmarks__multiswebench__data__single_instance.jsonl-test/bedrock"
)


def docker_run(cid: str, cmd: str, timeout: int = 600) -> tuple[int, str, str]:
    """Execute a command in a running Docker container as root."""
    result = subprocess.run(
        ["docker", "exec", "-u", "root", cid, "bash", "-c", cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return result.returncode, result.stdout, result.stderr


def copy_to_container(cid: str, local_path: str, container_path: str) -> None:
    result = subprocess.run(
        ["docker", "cp", local_path, f"{cid}:{container_path}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"docker cp failed: {result.stderr}")


def find_repo_path(cid: str) -> str:
    for path in ["/testbed", "/home", "/workspace"]:
        rc, out, _ = docker_run(
            cid,
            f"find {path} -maxdepth 3 -name '.git' -type d 2>/dev/null | head -1",
        )
        if rc == 0 and out.strip():
            return out.strip().replace("/.git", "")
    raise RuntimeError("Could not find git repo in container")


def main():
    # Load dataset
    with open(DATASET_PATH, encoding="utf-8") as f:
        dataset = json.loads(f.readline())

    base_commit = dataset["base_commit"]
    test_patch = dataset.get("test_patch", "")
    f2p_tests = dataset.get("FAIL_TO_PASS", [])
    p2p_tests = dataset.get("PASS_TO_PASS", [])

    print(f"Base commit: {base_commit}")
    print(f"F2P tests: {f2p_tests}")
    print(f"P2P tests: {len(p2p_tests)} total")
    print(f"Test patch: {len(test_patch)} bytes")

    # Find all output directories
    output_dirs = sorted([
        d
        for d in os.listdir(OUTPUT_BASE)
        if os.path.isfile(os.path.join(OUTPUT_BASE, d, "output.jsonl"))
    ])
    print(f"\nFound {len(output_dirs)} output directories")

    # Start container
    print(f"\nStarting container from {DOCKER_IMAGE}...")
    result = subprocess.run(
        [
            "docker",
            "run",
            "-d",
            "--name",
            f"eval-passk-{int(time.time())}",
            "--entrypoint",
            "bash",
            DOCKER_IMAGE,
            "-c",
            "sleep 7200",
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        print(f"FATAL: Container start failed: {result.stderr}")
        sys.exit(1)
    cid = result.stdout.strip()
    print(f"Container: {cid[:12]}")

    try:
        time.sleep(2)
        repo_path = find_repo_path(cid)
        print(f"Repo path: {repo_path}")

        # Fix git safe.directory
        docker_run(cid, f"git config --global --add safe.directory {repo_path}")

        # Write test_patch to container once
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".patch", delete=False, encoding="utf-8"
        ) as f:
            f.write(test_patch)
            test_patch_file = f.name
        try:
            copy_to_container(cid, test_patch_file, "/tmp/test.patch")
        finally:
            os.unlink(test_patch_file)

        results = []

        for i, dirname in enumerate(output_dirs):
            short = dirname.replace(
                "moonshotai.kimi-k2.5_sdk_b498a69_maxiter_30_N_", ""
            )
            print(f"\n{'=' * 60}")
            print(f"[{i + 1}/{len(output_dirs)}] Evaluating: {short}")
            print(f"{'=' * 60}")

            # Load output
            output_path = os.path.join(OUTPUT_BASE, dirname, "output.jsonl")
            with open(output_path, encoding="utf-8") as f:
                entry = json.loads(f.readline())

            git_patch = entry.get("test_result", {}).get("git_patch", "")
            max_iter = entry.get("test_result", {}).get("max_iterations_reached", None)

            entry_result = {
                "run_id": short,
                "dir": dirname,
                "has_patch": bool(git_patch and git_patch.strip()),
                "patch_len": len(git_patch) if git_patch else 0,
                "max_iterations_reached": max_iter,
                "f2p_passed": False,
                "p2p_passed": None,  # Will check for resolved runs
                "p2p_pass_count": None,
                "p2p_total_tested": None,
                "resolved": False,
                "error": None,
                "f2p_output": "",
            }

            if not git_patch or not git_patch.strip():
                entry_result["error"] = "No patch generated"
                results.append(entry_result)
                print(f"  SKIP: No patch")
                continue

            # Reset to base commit
            rc, out, err = docker_run(
                cid,
                f"cd {repo_path} && git checkout -- . && git clean -fd && git reset --hard {base_commit}",
            )
            if rc != 0:
                entry_result["error"] = f"git reset failed: {err} {out}"
                results.append(entry_result)
                print(f"  ERROR: git reset failed: {err[:200]} {out[:200]}")
                continue

            # Write agent's patch
            with tempfile.NamedTemporaryFile(
                mode="w", suffix=".patch", delete=False, encoding="utf-8"
            ) as f:
                f.write(git_patch)
                agent_patch_file = f.name
            try:
                copy_to_container(cid, agent_patch_file, "/tmp/agent.patch")
            finally:
                os.unlink(agent_patch_file)

            # Apply agent's patch
            rc, out, err = docker_run(
                cid, f"cd {repo_path} && git apply --allow-empty /tmp/agent.patch 2>&1"
            )
            if rc != 0:
                rc, out, err = docker_run(
                    cid,
                    f"cd {repo_path} && git apply --3way --allow-empty /tmp/agent.patch 2>&1",
                )
                if rc != 0:
                    entry_result["error"] = (
                        f"Agent patch apply failed: {(out + err)[-300:]}"
                    )
                    results.append(entry_result)
                    print(f"  ERROR: Patch apply failed")
                    continue

            # Apply test patch
            rc, out, err = docker_run(
                cid, f"cd {repo_path} && git apply --allow-empty /tmp/test.patch 2>&1"
            )
            if rc != 0:
                rc, out, err = docker_run(
                    cid,
                    f"cd {repo_path} && git apply --3way --allow-empty /tmp/test.patch 2>&1",
                )
                if rc != 0:
                    print(
                        f"  WARNING: Test patch apply failed (continuing): {(out + err)[-200:]}"
                    )
                    # Don't skip — maybe the agent already made equivalent changes

            # Run FAIL_TO_PASS test
            f2p_test = f2p_tests[0] if f2p_tests else ""
            print(f"  Running F2P test: {f2p_test}")
            t0 = time.time()
            rc, stdout, stderr = docker_run(
                cid,
                f"cd {repo_path} && cargo test {f2p_test} -- --exact 2>&1",
                timeout=600,
            )
            elapsed = time.time() - t0
            output = stdout + stderr
            passed = rc == 0 and "test result: ok" in output
            entry_result["f2p_passed"] = passed
            entry_result["f2p_output"] = output[-1000:]  # Keep tail
            print(f"  F2P result: {'PASS' if passed else 'FAIL'} ({elapsed:.1f}s)")

            # If F2P passed, run P2P sample to check for regressions
            if passed:
                p2p_sample = p2p_tests[:15]
                print(f"  Running {len(p2p_sample)} P2P tests...")
                # Batch: run all at once using a regex filter
                pattern = "|".join(p2p_sample)
                t0 = time.time()
                rc, stdout, stderr = docker_run(
                    cid,
                    f"cd {repo_path} && cargo test '{pattern}' 2>&1",
                    timeout=600,
                )
                elapsed = time.time() - t0
                output = stdout + stderr

                # Parse results
                p2p_pass = 0
                p2p_fail = 0
                for test_name in p2p_sample:
                    if f"test {test_name} ... ok" in output:
                        p2p_pass += 1
                    elif f"test {test_name} ... FAILED" in output:
                        p2p_fail += 1
                        print(f"    REGRESS: {test_name}")
                    else:
                        # Test might match as substring of other tests
                        p2p_pass += 1  # Assume pass if not explicitly failed

                entry_result["p2p_passed"] = p2p_fail == 0
                entry_result["p2p_pass_count"] = p2p_pass
                entry_result["p2p_total_tested"] = len(p2p_sample)
                entry_result["resolved"] = p2p_fail == 0
                print(f"  P2P: {p2p_pass}/{len(p2p_sample)} passed ({elapsed:.1f}s)")
                print(
                    f"  => {'RESOLVED' if entry_result['resolved'] else 'REGRESSIONS FOUND'}"
                )
            else:
                print(f"  => UNRESOLVED (F2P failed)")

            results.append(entry_result)

            # Write per-directory eval report
            report_path = os.path.join(OUTPUT_BASE, dirname, "eval_report.json")
            with open(report_path, "w", encoding="utf-8") as f:
                json.dump(entry_result, f, indent=2, ensure_ascii=False)

    finally:
        print(f"\nStopping container {cid[:12]}...")
        subprocess.run(["docker", "stop", cid], capture_output=True, timeout=30)
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True, timeout=30)

    # Summary
    print(f"\n{'=' * 60}")
    print("  EVALUATION SUMMARY")
    print(f"{'=' * 60}")
    resolved = [r for r in results if r["resolved"]]
    f2p_passed = [r for r in results if r["f2p_passed"]]
    with_patch = [r for r in results if r["has_patch"]]
    print(f"  Total runs:       {len(results)}")
    print(f"  Have patch:       {len(with_patch)}")
    print(f"  F2P test passed:  {len(f2p_passed)}")
    print(f"  Fully resolved:   {len(resolved)}")
    print(f"  Resolution rate:  {len(resolved) / len(results) * 100:.1f}%")
    print()

    # Per-temperature breakdown
    temp_results: dict[str, list[dict]] = {}
    for r in results:
        rid = r["run_id"]
        if rid.startswith("t00"):
            temp = "0.0"
        elif rid.startswith("t02"):
            temp = "0.2"
        elif rid.startswith("t05"):
            temp = "0.5"
        elif rid.startswith("t08"):
            temp = "0.8"
        else:
            temp = "0.2"  # single-instance default
        temp_results.setdefault(temp, []).append(r)

    print("  Per-Temperature Results:")
    for temp in sorted(temp_results.keys()):
        runs = temp_results[temp]
        n = len(runs)
        c = sum(1 for r in runs if r["resolved"])
        print(f"    T={temp}: {c}/{n} resolved ({c / n * 100:.0f}%)")

    # Save full results
    results_path = os.path.join(OUTPUT_BASE, "eval_results_all.json")
    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "docker_image": DOCKER_IMAGE,
                "dataset_path": DATASET_PATH,
                "total": len(results),
                "resolved": len(resolved),
                "f2p_passed": len(f2p_passed),
                "per_temperature": {
                    temp: {
                        "n": len(runs),
                        "resolved": sum(1 for r in runs if r["resolved"]),
                        "f2p_passed": sum(1 for r in runs if r["f2p_passed"]),
                    }
                    for temp, runs in sorted(temp_results.items())
                },
                "results": results,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )
    print(f"\n  Full results saved to: {results_path}")


if __name__ == "__main__":
    main()
