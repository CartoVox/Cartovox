"""Settings › Performance: the cores a build may use and its priority (M2).

A machine setting, never a world's: the cores decide how many workers a
build's pools start, never what they compute, and the priority decides who
gives way to whom on this computer.
"""

from __future__ import annotations

import os

import pytest

from world import generation_performance, performance


@pytest.fixture
def machine(tmp_path, monkeypatch):
    monkeypatch.setenv("CARTOVOX_DATA_DIR", str(tmp_path))
    monkeypatch.delenv(performance.CORES_ENV, raising=False)
    monkeypatch.setattr(os, "cpu_count", lambda: 12)
    monkeypatch.setitem(performance._APPLIED, "priority", "normal")
    return tmp_path


def test_cores_default_to_the_whole_machine_and_follow_the_setting(machine):
    assert performance.read()["build_cores"] is None
    assert performance.usable_cpus() == 12
    performance.save({"build_cores": 4})
    assert performance.read()["build_cores"] == 4
    assert performance.usable_cpus() == 4
    # Every pool sized from the machine now sees four.
    assert generation_performance.kernel_threads(1) == 4
    assert performance.plate_workers() == 3
    performance.save({"build_cores": None})
    assert performance.usable_cpus() == 12


def test_cores_are_bounded_and_the_environment_wins(machine, monkeypatch):
    performance.save({"build_cores": 64})
    assert performance.read()["build_cores"] == 12
    with pytest.raises(ValueError):
        performance.save({"build_cores": 0})
    with pytest.raises(ValueError):
        performance.save({"build_cores": True})
    monkeypatch.setenv(performance.CORES_ENV, "2")
    assert performance.usable_cpus() == 2
    assert performance.describe()["cores_override"] is True


def test_one_core_still_builds(machine):
    performance.save({"build_cores": 1})
    assert performance.usable_cpus() == 1
    assert performance.plate_workers() == 1
    assert generation_performance.kernel_threads(4) == 1


def test_saving_one_setting_keeps_the_others(machine):
    performance.save({"memory_allowance_gb": None, "build_cores": 6})
    performance.save({"build_priority": "background"})
    saved = performance.read()
    assert saved["build_cores"] == 6 and saved["build_priority"] == "background"
    with pytest.raises(ValueError):
        performance.save({"build_priority": "realtime"})
    with pytest.raises(ValueError):
        performance.save({"threads": 3})


def test_recommendation_cannot_overwrite_a_newer_author_choice(machine):
    performance.save({"build_cores": 6})
    with pytest.raises(ValueError, match="changed after review"):
        performance.save({"build_cores": 2, "build_priority": "background", "expected": {"build_cores": None}})
    assert performance.read()["build_cores"] == 6
    assert performance.read()["build_priority"] == "normal"
    result = performance.save({"build_cores": 2, "build_priority": "background", "expected": {"build_cores": 6}})
    assert result["build_cores"] == 2
    assert result["build_priority"] == "background"


def test_a_damaged_file_reads_as_automatic(machine):
    (machine / performance.FILENAME).write_text('{"build_cores": "lots", "build_priority": 7}')
    saved = performance.read()
    assert saved["build_cores"] is None and saved["build_priority"] == "normal"
    assert performance.usable_cpus() == 12


def test_background_lowers_the_server_once_and_says_so(machine, monkeypatch):
    lowered = []
    monkeypatch.setattr(os, "nice", lambda step: lowered.append(step) or step, raising=False)
    monkeypatch.setattr(os, "name", "posix")
    assert performance.apply_build_priority() == "normal"
    assert lowered == []
    performance.save({"build_priority": "background"})
    assert performance.apply_build_priority() == "background"
    assert performance.apply_build_priority() == "background"
    assert lowered == [performance.BACKGROUND_NICE]
    assert performance.describe()["priority_in_effect"] == "background"


def test_a_priority_the_system_refuses_leaves_the_server_running(machine, monkeypatch):
    def refuse(step):
        raise OSError("not permitted")

    monkeypatch.setattr(os, "nice", refuse, raising=False)
    monkeypatch.setattr(os, "name", "posix")
    performance.save({"build_priority": "background"})
    assert performance.apply_build_priority() == "normal"
