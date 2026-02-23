"""Tests for _win_compat Windows compatibility stubs."""

from __future__ import annotations

import sys
import types

import pytest


def test_patch_installs_fcntl_module():
    """After patching, fcntl should be importable and usable."""
    import _win_compat

    _win_compat.patch()

    assert "fcntl" in sys.modules
    fcntl = sys.modules["fcntl"]
    assert isinstance(fcntl, types.ModuleType)
    # Constants should exist
    assert hasattr(fcntl, "F_GETFL")
    assert hasattr(fcntl, "LOCK_EX")
    # Functions should be callable no-ops
    assert callable(fcntl.flock)  # type: ignore[union-attr]
    assert fcntl.flock() == 0  # type: ignore[union-attr]


def test_patch_installs_termios_module():
    """After patching, termios should be importable."""
    import _win_compat

    _win_compat.patch()

    assert "termios" in sys.modules
    termios = sys.modules["termios"]
    assert hasattr(termios, "ECHO")
    assert hasattr(termios, "tcgetattr")
    # tcgetattr should return a list-like structure
    result = termios.tcgetattr()  # type: ignore[union-attr]
    assert isinstance(result, list)


def test_patch_installs_pty_module():
    """After patching, pty should be importable."""
    import _win_compat

    _win_compat.patch()

    assert "pty" in sys.modules
    pty_mod = sys.modules["pty"]
    assert hasattr(pty_mod, "openpty")
    assert hasattr(pty_mod, "fork")
    # openpty returns a tuple of two ints
    result = pty_mod.openpty()  # type: ignore[union-attr]
    assert isinstance(result, tuple)
    assert len(result) == 2


def test_patch_installs_tty_module():
    """After patching, tty should be importable."""
    import _win_compat

    _win_compat.patch()

    assert "tty" in sys.modules
    tty_mod = sys.modules["tty"]
    assert hasattr(tty_mod, "setraw")
    assert hasattr(tty_mod, "setcbreak")


def test_patch_is_idempotent():
    """Calling patch() multiple times should be safe."""
    import _win_compat

    _win_compat.patch()
    fcntl_first = sys.modules.get("fcntl")

    _win_compat.patch()
    fcntl_second = sys.modules.get("fcntl")

    # Same module object — not replaced on re-patch
    assert fcntl_first is fcntl_second


@pytest.mark.skipif(sys.platform != "win32", reason="Only relevant on Windows")
def test_benchmarks_import_succeeds():
    """With stubs, the full benchmarks import chain should work on Windows."""
    import _win_compat  # noqa: F811

    _win_compat.patch()

    # This import triggers the fcntl/termios/pty chain via TerminalTool
    import benchmarks  # noqa: F401

    assert True


@pytest.mark.skipif(sys.platform != "win32", reason="Only relevant on Windows")
def test_build_images_import_succeeds():
    """build_images should be importable on Windows with stubs."""
    import _win_compat  # noqa: F811

    _win_compat.patch()

    from benchmarks.multiswebench.build_images import (
        get_official_docker_image,
    )

    # Quick smoke test: given a known instance dict, get the image name
    instance = {"repo": "BurntSushi/ripgrep", "version": "1234"}
    image = get_official_docker_image(instance, docker_image_prefix="mswebench")
    assert "burntsushi" in image.lower() or "ripgrep" in image.lower()
