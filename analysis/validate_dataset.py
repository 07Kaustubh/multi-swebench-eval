"""Quick script to download and validate the Rust dataset.

Standalone script that bypasses benchmarks.__init__ (which requires fcntl
on Linux) by importing the download module directly.
"""

import json
import sys
from pathlib import Path

from huggingface_hub import hf_hub_download, list_repo_files

# Use the same cache dir as the main download module
DATASET_CACHE_DIR = (
    Path(__file__).resolve().parent.parent / "benchmarks" / "multiswebench" / "data"
)


def download_rust_dataset(
    dataset_path: str = "ByteDance-Seed/Multi-SWE-bench", language: str = "rust"
) -> str:
    """Standalone download function matching the main module's logic."""
    DATASET_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    dataset_name = dataset_path.replace("/", "_").replace("-", "_")
    output_filename = f"{dataset_name}_{language.lower()}.jsonl"
    output_path = DATASET_CACHE_DIR / output_filename

    if output_path.exists():
        print(f"Dataset already cached: {output_path}")
        return str(output_path)

    print(f"Downloading dataset: {dataset_path}")
    repo_files = list_repo_files(dataset_path, repo_type="dataset")
    jsonl_files = [f for f in repo_files if f.endswith(".jsonl")]
    print(f"Found {len(jsonl_files)} JSONL files in repository")

    language_instances = []
    for file_path in jsonl_files:
        if "/" in file_path:
            file_language = file_path.split("/")[0].lower()
            if file_language != language.lower():
                continue
        else:
            continue

        print(f"Processing: {file_path}")
        local_file = hf_hub_download(
            repo_id=dataset_path,
            filename=file_path,
            repo_type="dataset",
            cache_dir=str(DATASET_CACHE_DIR / "hf_cache"),
        )
        with open(local_file, "r", encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    language_instances.append(json.loads(line))

    with open(output_path, "w", encoding="utf-8") as f:
        for instance in language_instances:
            f.write(json.dumps(instance) + "\n")

    print(f"Saved {len(language_instances)} instances to: {output_path}")
    return str(output_path)


def main():
    path = download_rust_dataset()
    print(f"Dataset path: {path}")

    # Count instances
    count = 0
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                count += 1
    print(f"Total Rust instances: {count}")

    # Show first instance structure
    with open(path, "r", encoding="utf-8") as f:
        first = json.loads(f.readline())
        print(f"Instance keys: {list(first.keys())}")
        print(f"Org: {first.get('org', '?')}")
        print(f"Repo: {first.get('repo', '?')}")
        print(f"Number: {first.get('number', '?')}")
        print(f"Has base: {bool(first.get('base'))}")
        if first.get("base"):
            print(f"Base SHA: {first['base'].get('sha', '?')[:12]}...")
        if first.get("resolved_issues"):
            ri = first["resolved_issues"][0]
            print(f"Issue title: {ri.get('title', '?')[:80]}")

    # Show unique repos
    repos = set()
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                d = json.loads(line)
                org = d.get("org", "")
                repo = d.get("repo", "")
                repos.add(f"{org}/{repo}")

    print(f"\nUnique repositories ({len(repos)}):")
    for r in sorted(repos):
        print(f"  - {r}")


if __name__ == "__main__":
    main()
