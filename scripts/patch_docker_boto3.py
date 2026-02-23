"""Patch all eval-agent-server Docker images with boto3."""

import subprocess
import sys

# Original ENTRYPOINT from the source-minimal Dockerfile target
ORIGINAL_ENTRYPOINT = [
    "/agent-server/.venv/bin/python",
    "-m",
    "openhands.agent_server",
]


def get_images() -> list[str]:
    """Get all eval-agent-server image tags."""
    result = subprocess.run(
        ["docker", "images", "--format", "{{.Repository}}:{{.Tag}}"],
        capture_output=True,
        text=True,
    )
    return sorted(
        set(
            line.strip()
            for line in result.stdout.splitlines()
            if "eval-agent-server" in line and line.strip()
        )
    )


def patch_image(image: str) -> bool:
    """Add boto3 to a Docker image using Dockerfile build with legacy builder."""
    env = {**subprocess.os.environ, "DOCKER_BUILDKIT": "0"}
    result = subprocess.run(
        [
            "docker",
            "build",
            "--build-arg",
            f"BASE_IMAGE={image}",
            "-t",
            image,
            "-f",
            "Dockerfile.boto3",
            ".",
        ],
        capture_output=True,
        text=True,
        timeout=300,
        env=env,
    )
    if result.returncode != 0:
        print(f"  FAILED to build: {result.stderr[-300:]}")
        return False
    return True


def verify_image(image: str) -> bool:
    """Check if boto3 is importable and ENTRYPOINT is correct."""
    # Check boto3
    result = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "--entrypoint",
            "/bin/bash",
            image,
            "-c",
            "/agent-server/.venv/bin/python3 -c 'import boto3; print(boto3.__version__)'",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if result.returncode != 0:
        return False

    # Check ENTRYPOINT
    ep_result = subprocess.run(
        [
            "docker",
            "inspect",
            "--format",
            "{{json .Config.Entrypoint}}",
            image,
        ],
        capture_output=True,
        text=True,
        timeout=30,
    )
    expected = '["/agent-server/.venv/bin/python","-m","openhands.agent_server"]'
    actual = ep_result.stdout.strip().replace(" ", "")
    if expected != actual:
        print(f"  ENTRYPOINT mismatch: {ep_result.stdout.strip()}")
        return False
    return True


def main() -> None:
    images = get_images()
    print(f"Found {len(images)} images to patch")

    success = 0
    failed = 0

    for i, image in enumerate(images, 1):
        tag_short = image.split(":")[-1]
        print(f"[{i}/{len(images)}] {tag_short}")

        # Check if already patched
        if verify_image(image):
            print("  Already has boto3 ✓")
            success += 1
            continue

        # Patch
        if patch_image(image):
            # Verify
            if verify_image(image):
                print("  Patched and verified ✓")
                success += 1
            else:
                print("  Patched but verification failed ✗")
                failed += 1
        else:
            failed += 1

    print(f"\nDone: {success} ok, {failed} failed out of {len(images)}")
    sys.exit(1 if failed > 0 else 0)


if __name__ == "__main__":
    main()
