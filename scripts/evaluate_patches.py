#!/usr/bin/env python3
"""
Docker-based evaluator for Multi-SWE-Bench Rust patches.

Evaluates patches produced by inference runs by:
1. Starting a Docker container with the target repo
2. Applying the agent's patch to the base commit
3. Applying the test_patch (which adds regression tests)
4. Running cargo test for FAIL_TO_PASS tests
5. Running cargo test for a subset of PASS_TO_PASS tests
6. Producing a report.json with resolved/unresolved classification

Usage:
    python scripts/evaluate_patches.py eval_outputs/<dir>
    python scripts/evaluate_patches.py eval_outputs/<dir1> eval_outputs/<dir2> ...
    python scripts/evaluate_patches.py --all  # evaluate all found output dirs
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path


def docker_run(container_id: str, cmd: str, timeout: int = 300) -> tuple[int, str, str]:
    """Execute a command in a running Docker container."""
    result = subprocess.run(
        ["docker", "exec", container_id, "bash", "-c", cmd],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    return result.returncode, result.stdout, result.stderr


def start_container(image: str) -> str:
    """Start a Docker container and return its ID."""
    result = subprocess.run(
        [
            "docker", "run", "-d",
            "--name", f"eval-{int(time.time())}",
            image,
            "sleep", "3600",  # Keep alive for 1 hour
        ],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to start container: {result.stderr}")
    return result.stdout.strip()


def stop_container(container_id: str) -> None:
    """Stop and remove a Docker container."""
    subprocess.run(["docker", "stop", container_id], capture_output=True, timeout=30)
    subprocess.run(["docker", "rm", "-f", container_id], capture_output=True, timeout=30)


def copy_to_container(container_id: str, local_path: str, container_path: str) -> None:
    """Copy a file into a Docker container."""
    result = subprocess.run(
        ["docker", "cp", local_path, f"{container_id}:{container_path}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Failed to copy file: {result.stderr}")


def find_repo_path(container_id: str) -> str:
    """Find the git repository path inside the container."""
    # Try common locations
    for path in ["/testbed", "/home"]:
        rc, out, _ = docker_run(
            container_id,
            f"find {path} -name '.git' -type d 2>/dev/null | head -1 | xargs dirname"
        )
        if rc == 0 and out.strip():
            return out.strip()
    raise RuntimeError("Could not find git repo in container")


def run_cargo_test(container_id: str, repo_path: str, test_name: str, timeout: int = 600) -> tuple[bool, str]:
    """Run a single cargo test and return (passed, output)."""
    rc, stdout, stderr = docker_run(
        container_id,
        f"cd {repo_path} && cargo test {test_name} -- --exact 2>&1",
        timeout=timeout,
    )
    output = stdout + stderr
    # Check if the test passed
    passed = rc == 0 and "test result: ok" in output
    return passed, output


def evaluate_single_output(
    output_entry: dict,
    dataset_entry: dict,
    docker_image: str,
    sdk_sha: str = "b498a69",
) -> dict:
    """
    Evaluate a single inference output entry.

    Returns a result dict with: instance_id, resolved, f2p_results, p2p_results
    """
    instance_id = output_entry.get("instance_id", "")
    git_patch = output_entry.get("test_result", {}).get("git_patch", "")
    base_commit = dataset_entry.get("base_commit", "")
    test_patch = dataset_entry.get("test_patch", "")
    f2p_tests = dataset_entry.get("FAIL_TO_PASS", [])
    p2p_tests = dataset_entry.get("PASS_TO_PASS", [])

    result = {
        "instance_id": instance_id,
        "resolved": False,
        "has_patch": bool(git_patch and git_patch.strip()),
        "f2p_results": {},
        "p2p_results": {},
        "error": None,
    }

    if not git_patch or not git_patch.strip():
        result["error"] = "No patch generated"
        return result

    container_id = None
    try:
        # Start container
        print(f"  Starting container for {instance_id}...")
        container_id = start_container(docker_image)
        time.sleep(2)  # Wait for container to be ready

        # Find repo path
        repo_path = find_repo_path(container_id)
        print(f"  Repo path: {repo_path}")

        # Reset to base commit
        rc, out, err = docker_run(container_id, f"cd {repo_path} && git reset --hard {base_commit}")
        if rc != 0:
            result["error"] = f"git reset failed: {err}"
            return result

        # Apply agent's patch
        with tempfile.NamedTemporaryFile(mode="w", suffix=".patch", delete=False, encoding="utf-8") as f:
            f.write(git_patch)
            patch_file = f.name

        try:
            copy_to_container(container_id, patch_file, "/tmp/agent.patch")
        finally:
            os.unlink(patch_file)

        rc, out, err = docker_run(
            container_id,
            f"cd {repo_path} && git apply --allow-empty /tmp/agent.patch 2>&1"
        )
        if rc != 0:
            # Try with 3-way merge
            rc, out, err = docker_run(
                container_id,
                f"cd {repo_path} && git apply --3way --allow-empty /tmp/agent.patch 2>&1"
            )
            if rc != 0:
                result["error"] = f"Patch apply failed: {out} {err}"
                return result

        # Apply test patch (adds regression tests)
        if test_patch:
            with tempfile.NamedTemporaryFile(mode="w", suffix=".patch", delete=False, encoding="utf-8") as f:
                f.write(test_patch)
                test_patch_file = f.name

            try:
                copy_to_container(container_id, test_patch_file, "/tmp/test.patch")
            finally:
                os.unlink(test_patch_file)

            rc, out, err = docker_run(
                container_id,
                f"cd {repo_path} && git apply --allow-empty /tmp/test.patch 2>&1"
            )
            if rc != 0:
                # Try with 3-way merge
                rc, out, err = docker_run(
                    container_id,
                    f"cd {repo_path} && git apply --3way --allow-empty /tmp/test.patch 2>&1"
                )
                if rc != 0:
                    result["error"] = f"Test patch apply failed: {out} {err}"
                    # Continue anyway — some test patches may conflict with agent patches

        # Build first to catch compilation errors
        print(f"  Building project...")
        rc, out, err = docker_run(
            container_id,
            f"cd {repo_path} && cargo build 2>&1 | tail -5",
            timeout=600,
        )
        if rc != 0:
            result["error"] = f"Build failed: {out}"
            # Still try to run tests — maybe only some crates fail

        # Run FAIL_TO_PASS tests (these must pass for resolution)
        print(f"  Running {len(f2p_tests)} FAIL_TO_PASS tests...")
        f2p_all_pass = True
        for test_name in f2p_tests:
            passed, output = run_cargo_test(container_id, repo_path, test_name)
            result["f2p_results"][test_name] = {
                "passed": passed,
                "output_tail": output[-500:] if output else "",
            }
            if not passed:
                f2p_all_pass = False
                print(f"    FAIL: {test_name}")
            else:
                print(f"    PASS: {test_name}")

        # Run a sample of PASS_TO_PASS tests (limit to 20 to save time)
        p2p_sample = p2p_tests[:20] if len(p2p_tests) > 20 else p2p_tests
        print(f"  Running {len(p2p_sample)}/{len(p2p_tests)} PASS_TO_PASS tests...")
        p2p_all_pass = True
        for test_name in p2p_sample:
            passed, output = run_cargo_test(container_id, repo_path, test_name)
            result["p2p_results"][test_name] = {"passed": passed}
            if not passed:
                p2p_all_pass = False
                print(f"    REGRESS: {test_name}")

        # Instance is resolved if ALL f2p tests pass AND all p2p tests pass
        result["resolved"] = f2p_all_pass and p2p_all_pass
        p2p_pass_count = sum(1 for v in result["p2p_results"].values() if v["passed"])
        print(f"  Result: {'RESOLVED' if result['resolved'] else 'UNRESOLVED'}")
        print(f"  F2P: {sum(1 for v in result['f2p_results'].values() if v['passed'])}/{len(f2p_tests)}")
        print(f"  P2P: {p2p_pass_count}/{len(p2p_sample)} (sampled)")

    except Exception as e:
        result["error"] = str(e)
        print(f"  ERROR: {e}")

    finally:
        if container_id:
            print(f"  Cleaning up container...")
            stop_container(container_id)

    return result


def load_output_entries(output_path: Path) -> list[dict]:
    """Load entries from output.jsonl."""
    entries = []
    with open(output_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entries.append(json.loads(line))
    return entries


def load_dataset(dataset_path: Path) -> dict[str, dict]:
    """Load dataset and return dict mapping instance_id -> entry."""
    dataset = {}
    with open(dataset_path, "r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                entry = json.loads(line)
                iid = entry.get("instance_id", "")
                if iid:
                    dataset[iid] = entry
    return dataset


def find_output_dirs(base_dir: Path) -> list[Path]:
    """Find all directories containing output.jsonl under base_dir."""
    return [p.parent for p in base_dir.rglob("output.jsonl")]


def get_docker_image(instance_id: str, sdk_sha: str = "b498a69") -> str:
    """Get the Docker image name for an instance."""
    # Parse instance_id: BurntSushi__ripgrep-2626 -> burntsushi_m_ripgrep
    parts = instance_id.split("-")[0]  # BurntSushi__ripgrep
    org_repo = parts.replace("__", "_m_").lower()
    return f"ghcr.io/openhands/eval-agent-server:{sdk_sha}-{org_repo}-base-source-minimal"


def main():
    parser = argparse.ArgumentParser(description="Evaluate Multi-SWE-Bench Rust patches using Docker")
    parser.add_argument(
        "output_dirs",
        nargs="*",
        type=Path,
        help="Directories containing output.jsonl files",
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="Evaluate all output dirs under eval_outputs/",
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        default=Path("benchmarks/multiswebench/data/single_instance.jsonl"),
        help="Path to dataset JSONL file with test data",
    )
    parser.add_argument(
        "--sdk-sha",
        default="b498a69",
        help="SDK SHA for Docker image tags",
    )
    args = parser.parse_args()

    # Find output directories
    if args.all:
        base = Path("eval_outputs")
        output_dirs = find_output_dirs(base)
    elif args.output_dirs:
        output_dirs = []
        for d in args.output_dirs:
            if d.is_dir():
                if (d / "output.jsonl").exists():
                    output_dirs.append(d)
                else:
                    output_dirs.extend(find_output_dirs(d))
            elif d.is_file() and d.name == "output.jsonl":
                output_dirs.append(d.parent)
    else:
        print("Error: Specify output directories or use --all")
        sys.exit(1)

    if not output_dirs:
        print("No output.jsonl files found")
        sys.exit(1)

    # Load dataset
    dataset = load_dataset(args.dataset)
    print(f"Loaded dataset: {len(dataset)} instances")

    # Process each output directory
    all_results = []
    for output_dir in sorted(output_dirs):
        output_file = output_dir / "output.jsonl"
        print(f"\n{'='*60}")
        print(f"Evaluating: {output_dir}")
        print(f"{'='*60}")

        entries = load_output_entries(output_file)
        print(f"Found {len(entries)} entries")

        dir_results = []
        for entry in entries:
            iid = entry.get("instance_id", "")
            if iid not in dataset:
                print(f"  Skipping {iid}: not in dataset")
                continue

            docker_image = get_docker_image(iid, args.sdk_sha)
            print(f"\n  Evaluating {iid} with {docker_image}")

            result = evaluate_single_output(
                output_entry=entry,
                dataset_entry=dataset[iid],
                docker_image=docker_image,
                sdk_sha=args.sdk_sha,
            )
            result["source_dir"] = str(output_dir)
            dir_results.append(result)

        # Write per-directory report
        report = {
            "resolved": [r["instance_id"] for r in dir_results if r["resolved"]],
            "unresolved": [r["instance_id"] for r in dir_results if not r["resolved"]],
            "details": dir_results,
        }
        report_path = output_dir / "eval_report.json"
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2, ensure_ascii=False)
        print(f"\nReport saved to {report_path}")

        all_results.extend(dir_results)

    # Print summary
    resolved = sum(1 for r in all_results if r["resolved"])
    total = len(all_results)
    print(f"\n{'='*60}")
    print(f"  Evaluation Summary")
    print(f"{'='*60}")
    print(f"  Total evaluated: {total}")
    print(f"  Resolved: {resolved}")
    print(f"  Unresolved: {total - resolved}")
    if total > 0:
        print(f"  Resolution rate: {resolved/total*100:.1f}%")
    print(f"{'='*60}")


if __name__ == "__main__":
    main()
