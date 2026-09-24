"""The allocator builds for the test interpreter without pip or setuptools."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("build_native", ROOT / "scripts" / "build_native.py")
build_native = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build_native)


def test_each_interpreter_gets_its_own_ignored_build_folder():
    target = build_native.output_path()
    assert target.parent == ROOT / "native" / "atlas_alloc" / "build" / sys.implementation.cache_tag
    assert target.name.startswith("atlas_alloc")
    ignore = (ROOT / ".gitignore").read_text(encoding="utf-8")
    assert "native/atlas_alloc/build/" in ignore


def test_windows_is_left_to_pip_and_never_fails_the_gate(monkeypatch, tmp_path):
    monkeypatch.setattr(build_native, "output_path", lambda: tmp_path / "missing.pyd")
    monkeypatch.setattr(build_native.os, "name", "nt")
    built, message = build_native.build()
    assert not built and "pip" in message
    assert build_native.main([]) == 0


def test_a_missing_compiler_skips_rather_than_fails(monkeypatch, tmp_path):
    monkeypatch.setattr(build_native, "output_path", lambda: tmp_path / "missing.so")
    monkeypatch.setattr(build_native.sysconfig, "get_config_var",
                        lambda key: "no-such-compiler -bundle" if key == "LDSHARED" else ".so")
    built, message = build_native.build()
    assert not built and "no C compiler" in message
    assert build_native.main([]) == 0
