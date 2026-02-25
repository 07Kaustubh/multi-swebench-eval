#!/usr/bin/env python3
"""
Fast Docker-based evaluator for single-instance Pass@K analysis.

Strategy:
- The container starts at HEAD.
- The baseline patch = git diff base_commit HEAD (already applied).
- For baseline runs (no agent changes): just apply test_patch and test.
- For variant runs: extract the agent's incremental diff, apply it, then test_patch.

Uses ONE container for all evaluations.
"""

from __future__ import annotations

import hashlib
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


def load_all_patches(output_base: str) -> list[tuple[str, str, dict]]:
    """Load all output patches. Returns list of (short_name, dirname, entry)."""
    results = []
    for d in sorted(os.listdir(output_base)):
        f = os.path.join(output_base, d, "output.jsonl")
        if os.path.isfile(f):
            with open(f, encoding="utf-8") as fh:
                entry = json.loads(fh.readline())
            short = d.replace("moonshotai.kimi-k2.5_sdk_b498a69_maxiter_30_N_", "")
            results.append((short, d, entry))
    return results


def compute_incremental_diff(baseline_patch: str, variant_patch: str) -> str | None:
    """Extract lines present in variant but not in baseline.

    This gives us the agent's incremental changes on top of HEAD.
    Returns a patch string or None if identical.
    """
    if baseline_patch == variant_patch:
        return None

    # Find diff sections that are in variant but not baseline
    bl_lines = baseline_patch.split("\n")
    var_lines = variant_patch.split("\n")

    # Find where they diverge
    # Simple approach: collect all the lines until they differ, then grab the new diffs
    # Better approach: use difflib or parse the git diff format

    # Actually, let's use a more robust approach:
    # The variant patch = baseline_patch + some additional diff hunks
    # We can use set difference on diff file headers
    bl_files = set()
    var_files = set()
    for line in bl_lines:
        if line.startswith("diff --git"):
            bl_files.add(line)
    for line in var_lines:
        if line.startswith("diff --git"):
            var_files.add(line)

    new_files = var_files - bl_files
    if not new_files:
        # Same files, but content differs — need to extract the changed hunks
        # For now, return the full variant patch and apply differently
        return "FULL_VARIANT"

    # Extract the diff sections for new files
    result_lines = []
    in_new_section = False
    for line in var_lines:
        if line.startswith("diff --git"):
            in_new_section = line in new_files
        if in_new_section:
            result_lines.append(line)

    return "\n".join(result_lines)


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

    # Load all patches
    all_entries = load_all_patches(OUTPUT_BASE)
    print(f"Found {len(all_entries)} output directories")

    # Identify baseline patch (most common hash)
    patch_hashes: dict[str, list[str]] = {}
    patches_by_name: dict[str, str] = {}
    for short, dirname, entry in all_entries:
        patch = entry.get("test_result", {}).get("git_patch", "")
        h = hashlib.md5(patch.encode()).hexdigest()
        patch_hashes.setdefault(h, []).append(short)
        patches_by_name[short] = patch

    # Baseline = most common hash
    baseline_hash = max(patch_hashes, key=lambda h: len(patch_hashes[h]))
    baseline_patch = patches_by_name[patch_hashes[baseline_hash][0]]
    baseline_names = set(patch_hashes[baseline_hash])
    variant_names = {short for short in patches_by_name if short not in baseline_names}

    print(f"\nBaseline patch hash: {baseline_hash[:12]}")
    print(f"Baseline runs ({len(baseline_names)}): {sorted(baseline_names)}")
    print(f"Variant runs ({len(variant_names)}): {sorted(variant_names)}")

    # Start container
    print(f"\nStarting container...")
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
        docker_run(cid, f"git config --global --add safe.directory {repo_path}")

        # Get container HEAD
        _, head_sha, _ = docker_run(cid, f"cd {repo_path} && git rev-parse HEAD")
        head_sha = head_sha.strip()
        print(f"Container HEAD: {head_sha[:12]}")

        # Copy test_patch once
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".patch", delete=False, encoding="utf-8"
        ) as f:
            f.write(test_patch)
            tp_file = f.name
        try:
            copy_to_container(cid, tp_file, "/tmp/test.patch")
        finally:
            os.unlink(tp_file)

        results = []

        # ========= PHASE 1: Test baseline at HEAD + test_patch =========
        print(f"\n{'=' * 60}")
        print("PHASE 1: Testing baseline at HEAD + test_patch")
        print(f"{'=' * 60}")

        # Reset to HEAD and apply test_patch
        rc, out, err = docker_run(
            cid, f"cd {repo_path} && git checkout -- . && git clean -fd"
        )
        rc, out, err = docker_run(
            cid, f"cd {repo_path} && git apply --allow-empty /tmp/test.patch 2>&1"
        )
        if rc != 0:
            print(f"  Test patch apply: {out[:200]}")
            rc, out, err = docker_run(
                cid,
                f"cd {repo_path} && git apply --3way --allow-empty /tmp/test.patch 2>&1",
            )

        # Build first
        print("  Building project...")
        t0 = time.time()
        rc, out, err = docker_run(
            cid,
            f"cd {repo_path} && cargo build --tests 2>&1 | tail -5",
            timeout=900,
        )
        build_time = time.time() - t0
        build_ok = rc == 0
        print(f"  Build: {'OK' if build_ok else 'FAILED'} ({build_time:.0f}s)")
        if not build_ok:
            print(f"  Build output: {(out + err)[-300:]}")

        # Run F2P test
        f2p_test = f2p_tests[0]
        print(f"  Running F2P test: {f2p_test}")
        t0 = time.time()
        rc, stdout, stderr = docker_run(
            cid,
            f"cd {repo_path} && cargo test {f2p_test} -- --exact 2>&1",
            timeout=600,
        )
        elapsed = time.time() - t0
        output = stdout + stderr
        baseline_f2p_passed = rc == 0 and "test result: ok" in output
        print(
            f"  F2P result: {'PASS' if baseline_f2p_passed else 'FAIL'} ({elapsed:.1f}s)"
        )
        if not baseline_f2p_passed:
            # Show last 500 chars for debugging
            print(f"  Output tail: {output[-500:]}")

        # Run P2P sample
        p2p_sample = p2p_tests[:15]
        print(f"  Running {len(p2p_sample)} P2P tests...")
        t0 = time.time()
        pattern = "|".join(p2p_sample)
        rc, stdout, stderr = docker_run(
            cid,
            f"cd {repo_path} && cargo test '{pattern}' 2>&1",
            timeout=600,
        )
        elapsed = time.time() - t0
        output = stdout + stderr
        p2p_pass = sum(1 for t in p2p_sample if f"test {t} ... ok" in output)
        p2p_fail = sum(1 for t in p2p_sample if f"test {t} ... FAILED" in output)
        baseline_p2p_ok = p2p_fail == 0
        print(
            f"  P2P: {p2p_pass}/{len(p2p_sample)} passed, {p2p_fail} regressions ({elapsed:.1f}s)"
        )
        for t in p2p_sample:
            if f"test {t} ... FAILED" in output:
                print(f"    REGRESS: {t}")

        baseline_resolved = baseline_f2p_passed and baseline_p2p_ok

        # Record results for all baseline runs
        for short in sorted(baseline_names):
            dirname = [d for s, d, e in all_entries if s == short][0]
            entry = [e for s, d, e in all_entries if s == short][0]
            r = {
                "run_id": short,
                "dir": dirname,
                "has_patch": True,
                "patch_len": len(patches_by_name[short]),
                "is_baseline": True,
                "max_iterations_reached": entry.get("test_result", {}).get(
                    "max_iterations_reached"
                ),
                "f2p_passed": baseline_f2p_passed,
                "p2p_passed": baseline_p2p_ok,
                "p2p_pass_count": p2p_pass,
                "p2p_total_tested": len(p2p_sample),
                "resolved": baseline_resolved,
                "error": None,
            }
            results.append(r)

            # Save per-dir report
            rp = os.path.join(OUTPUT_BASE, dirname, "eval_report.json")
            with open(rp, "w", encoding="utf-8") as fw:
                json.dump(r, fw, indent=2)

        print(
            f"\n  Baseline verdict: {'RESOLVED' if baseline_resolved else 'UNRESOLVED'}"
        )
        print(f"  Applied to {len(baseline_names)} baseline runs")

        # ========= PHASE 2: Test variant runs =========
        if variant_names:
            print(f"\n{'=' * 60}")
            print(f"PHASE 2: Testing {len(variant_names)} variant runs")
            print(f"{'=' * 60}")

            for short in sorted(variant_names):
                dirname = [d for s, d, e in all_entries if s == short][0]
                entry = [e for s, d, e in all_entries if s == short][0]
                variant_patch = patches_by_name[short]

                print(f"\n--- {short} (patch: {len(variant_patch)} bytes) ---")

                # Reset to HEAD
                docker_run(cid, f"cd {repo_path} && git checkout -- . && git clean -fd")

                # Compute and apply incremental changes
                incremental = compute_incremental_diff(baseline_patch, variant_patch)

                if incremental and incremental != "FULL_VARIANT":
                    # Apply only new file diffs
                    with tempfile.NamedTemporaryFile(
                        mode="w", suffix=".patch", delete=False, encoding="utf-8"
                    ) as f:
                        f.write(incremental)
                        inc_file = f.name
                    try:
                        copy_to_container(cid, inc_file, "/tmp/inc.patch")
                    finally:
                        os.unlink(inc_file)

                    rc, out, err = docker_run(
                        cid,
                        f"cd {repo_path} && git apply --allow-empty /tmp/inc.patch 2>&1",
                    )
                    if rc != 0:
                        print(f"  Incremental patch apply: {out[:200]}")
                elif incremental == "FULL_VARIANT":
                    # Same files modified differently — need to use base_commit approach
                    # Apply the full variant patch from base_commit
                    print(
                        f"  Variant modifies existing files differently — testing from base_commit"
                    )
                    rc, _, _ = docker_run(
                        cid,
                        f"cd {repo_path} && git reset --hard {base_commit}",
                    )
                    with tempfile.NamedTemporaryFile(
                        mode="w", suffix=".patch", delete=False, encoding="utf-8"
                    ) as f:
                        f.write(variant_patch)
                        vp_file = f.name
                    try:
                        copy_to_container(cid, vp_file, "/tmp/variant.patch")
                    finally:
                        os.unlink(vp_file)

                    rc, out, err = docker_run(
                        cid,
                        f"cd {repo_path} && git apply --allow-empty /tmp/variant.patch 2>&1",
                    )
                    if rc != 0:
                        rc, out, err = docker_run(
                            cid,
                            f"cd {repo_path} && git apply --3way --allow-empty /tmp/variant.patch 2>&1",
                        )
                    if rc != 0:
                        print(
                            f"  Variant patch apply failed, falling back to HEAD state"
                        )
                        docker_run(
                            cid,
                            f"cd {repo_path} && git checkout -- . && git clean -fd && git checkout {head_sha}",
                        )

                # Apply test_patch
                rc, out, err = docker_run(
                    cid,
                    f"cd {repo_path} && git apply --allow-empty /tmp/test.patch 2>&1",
                )
                if rc != 0:
                    docker_run(
                        cid,
                        f"cd {repo_path} && git apply --3way --allow-empty /tmp/test.patch 2>&1",
                    )

                # Run F2P test
                print(f"  Running F2P test: {f2p_test}")
                t0 = time.time()
                rc, stdout, stderr = docker_run(
                    cid,
                    f"cd {repo_path} && cargo test {f2p_test} -- --exact 2>&1",
                    timeout=600,
                )
                elapsed = time.time() - t0
                output = stdout + stderr
                var_f2p_passed = rc == 0 and "test result: ok" in output
                print(f"  F2P: {'PASS' if var_f2p_passed else 'FAIL'} ({elapsed:.1f}s)")
                if not var_f2p_passed:
                    print(f"  Output tail: {output[-300:]}")

                # P2P for resolved variants
                var_p2p_ok = None
                var_p2p_pass = None
                if var_f2p_passed:
                    t0 = time.time()
                    rc, stdout, stderr = docker_run(
                        cid,
                        f"cd {repo_path} && cargo test '{pattern}' 2>&1",
                        timeout=600,
                    )
                    elapsed = time.time() - t0
                    output = stdout + stderr
                    var_p2p_pass = sum(
                        1 for t in p2p_sample if f"test {t} ... ok" in output
                    )
                    var_p2p_fail = sum(
                        1 for t in p2p_sample if f"test {t} ... FAILED" in output
                    )
                    var_p2p_ok = var_p2p_fail == 0
                    print(f"  P2P: {var_p2p_pass}/{len(p2p_sample)} ({elapsed:.1f}s)")

                var_resolved = var_f2p_passed and (var_p2p_ok is True)
                print(f"  => {'RESOLVED' if var_resolved else 'UNRESOLVED'}")

                r = {
                    "run_id": short,
                    "dir": dirname,
                    "has_patch": True,
                    "patch_len": len(variant_patch),
                    "is_baseline": False,
                    "max_iterations_reached": entry.get("test_result", {}).get(
                        "max_iterations_reached"
                    ),
                    "f2p_passed": var_f2p_passed,
                    "p2p_passed": var_p2p_ok,
                    "p2p_pass_count": var_p2p_pass,
                    "p2p_total_tested": len(p2p_sample)
                    if var_p2p_pass is not None
                    else None,
                    "resolved": var_resolved,
                    "error": None,
                }
                results.append(r)

                rp = os.path.join(OUTPUT_BASE, dirname, "eval_report.json")
                with open(rp, "w", encoding="utf-8") as fw:
                    json.dump(r, fw, indent=2)

                # Reset for next iteration
                docker_run(
                    cid,
                    f"cd {repo_path} && git checkout -- . && git clean -fd && git checkout {head_sha}",
                )

    finally:
        print(f"\nStopping container {cid[:12]}...")
        subprocess.run(["docker", "stop", cid], capture_output=True, timeout=30)
        subprocess.run(["docker", "rm", "-f", cid], capture_output=True, timeout=30)

    # ========= Summary =========
    print(f"\n{'=' * 60}")
    print("  EVALUATION SUMMARY")
    print(f"{'=' * 60}")
    resolved = [r for r in results if r["resolved"]]
    f2p_passed = [r for r in results if r["f2p_passed"]]
    print(f"  Total runs:       {len(results)}")
    print(f"  F2P test passed:  {len(f2p_passed)}")
    print(f"  Fully resolved:   {len(resolved)}")
    print(f"  Resolution rate:  {len(resolved) / len(results) * 100:.1f}%")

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
            temp = "0.2"
        temp_results.setdefault(temp, []).append(r)

    print("\n  Per-Temperature:")
    for temp in sorted(temp_results.keys()):
        runs = temp_results[temp]
        n = len(runs)
        c = sum(1 for r in runs if r["resolved"])
        f = sum(1 for r in runs if r["f2p_passed"])
        print(f"    T={temp}: {c}/{n} resolved, {f}/{n} F2P passed")

    # Pass@K computation (Chen et al., 2021)
    from math import comb

    def pass_at_k(n: int, c: int, k: int) -> float:
        if n - c < k:
            return 1.0
        return 1.0 - comb(n - c, k) / comb(n, k)

    print("\n  Pass@K (all temperatures combined):")
    n_all = len(results)
    c_all = len(resolved)
    for k in [1, 5, 10]:
        if k <= n_all:
            pak = pass_at_k(n_all, c_all, k)
            print(f"    Pass@{k}: {pak:.4f} ({pak * 100:.1f}%)")

    print("\n  Pass@K per temperature:")
    for temp in sorted(temp_results.keys()):
        runs = temp_results[temp]
        n = len(runs)
        c = sum(1 for r in runs if r["resolved"])
        parts = []
        for k in [1, 5]:
            if k <= n:
                pak = pass_at_k(n, c, k)
                parts.append(f"Pass@{k}={pak:.4f}")
        print(f"    T={temp} (n={n}, c={c}): {', '.join(parts)}")

    # Save full results
    results_path = os.path.join(OUTPUT_BASE, "eval_results_all.json")
    with open(results_path, "w", encoding="utf-8") as f:
        json.dump(
            {
                "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
                "docker_image": DOCKER_IMAGE,
                "dataset_path": DATASET_PATH,
                "instance_id": dataset.get("instance_id", ""),
                "base_commit": base_commit,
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
                "pass_at_k": {
                    "all": {
                        f"pass@{k}": pass_at_k(n_all, c_all, k)
                        for k in [1, 5, 10]
                        if k <= n_all
                    },
                    "per_temperature": {
                        temp: {
                            f"pass@{k}": pass_at_k(
                                len(runs),
                                sum(1 for r in runs if r["resolved"]),
                                k,
                            )
                            for k in [1, 5]
                            if k <= len(runs)
                        }
                        for temp, runs in sorted(temp_results.items())
                    },
                },
                "results": results,
            },
            f,
            indent=2,
            ensure_ascii=False,
        )
    print(f"\n  Full results: {results_path}")


if __name__ == "__main__":
    main()
