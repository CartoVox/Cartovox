import json
from pathlib import Path

import pytest

import desktop.build.build_provenance as provenance
from desktop.build.build import verify_frozen_build_provenance
from desktop.version import APP_VERSION, installer_stem


class FakeFile:
    def __init__(self, path, digest="sha256=recorded", size=12):
        self.path = path
        self.hash = digest
        self.size = size

    def __str__(self):
        return self.path


class FakeDistribution:
    def __init__(self, name, version, requires=()):
        self.metadata = {"Name": name}
        self.version = version
        self.requires = list(requires)
        self.files = [FakeFile(f"{name}/__init__.py")]


def test_dependency_inventory_resolves_closure_and_promotes_runtime_scope(
    monkeypatch,
):
    distributions = {
        "runtime": FakeDistribution(
            "Runtime", "1.0", ["Shared>=2", "LinuxOnly; sys_platform == 'linux'"]
        ),
        "builder": FakeDistribution("Builder", "3.0", ["Shared>=2"]),
        "shared": FakeDistribution("Shared", "2.0"),
        "linuxonly": FakeDistribution("LinuxOnly", "4.0"),
    }

    def distribution(name):
        try:
            return distributions[provenance._normalized_name(name)]
        except KeyError as exc:
            raise provenance.metadata.PackageNotFoundError(name) from exc

    monkeypatch.setattr(provenance, "DEPENDENCIES", (
        ("Runtime", "runtime"), ("Builder", "build"),
    ))
    monkeypatch.setattr(provenance.metadata, "distribution", distribution)

    records = provenance.dependency_inventory(
        system="Linux", require_installed=True)
    by_name = {row["normalized_name"]: row for row in records}

    assert set(by_name) == {"runtime", "builder", "shared", "linuxonly"}
    assert by_name["runtime"]["direct"] is True
    assert by_name["builder"]["scope"] == "build"
    assert by_name["shared"]["scope"] == "runtime"
    assert by_name["shared"]["direct"] is False
    assert by_name["shared"]["required_by"] == ["builder", "runtime"]
    assert by_name["shared"]["content_fingerprint"]["file_count"] == 1

    darwin = provenance.dependency_inventory(
        system="Darwin", require_installed=True)
    assert "linuxonly" not in {row["normalized_name"] for row in darwin}


def test_missing_release_dependency_fails_closed(monkeypatch):
    monkeypatch.setattr(provenance, "DEPENDENCIES", (("Absent", "runtime"),))

    def missing(_name):
        raise provenance.metadata.PackageNotFoundError("Absent")

    monkeypatch.setattr(provenance.metadata, "distribution", missing)
    with pytest.raises(RuntimeError, match="missing: Absent"):
        provenance.dependency_inventory(require_installed=True)


def _deterministic_sources(monkeypatch):
    dependencies = [{
        "name": "Runtime", "normalized_name": "runtime", "version": "1.2.3",
        "scope": "runtime", "direct": True, "required_by": ["cartovox"],
        "requires": [],
        "content_fingerprint": {
            "algorithm": "SHA-256", "value": "a" * 64,
            "basis": "sorted installed wheel RECORD identities", "file_count": 2,
        },
    }]
    monkeypatch.setattr(provenance, "dependency_inventory", lambda **_kwargs: dependencies)
    monkeypatch.setattr(provenance, "_source_commit", lambda: "1" * 40)
    monkeypatch.setattr(provenance, "_source_tree", lambda _commit: "2" * 40)
    monkeypatch.setattr(provenance, "_source_dirty", lambda: False)
    monkeypatch.setattr(provenance, "_build_timestamp", lambda _commit: (
        1_700_000_000, "2023-11-14T22:13:20Z"))
    monkeypatch.setattr(provenance, "_node_version", lambda: "v24.0.0")


def test_build_documents_are_deterministic_and_link_the_complete_sbom(monkeypatch):
    _deterministic_sources(monkeypatch)

    first = provenance.build_documents(system="Windows", machine="AMD64")
    second = provenance.build_documents(system="Windows", machine="AMD64")
    assert first == second
    sbom, record = first

    assert sbom["bomFormat"] == "CycloneDX"
    assert sbom["specVersion"] == "1.5"
    assert sbom["components"][0]["version"] == "1.2.3"
    assert record["source"] == {
        "commit": "1" * 40,
        "tree": "2" * 40,
        "dirty": False,
    }
    assert record["builder"]["node"] == "v24.0.0"
    assert record["expected_artifacts"] == [
        f"{installer_stem()}-Windows-Setup.exe"]

    encoded = (json.dumps(
        sbom, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()
    import hashlib
    assert record["sbom"]["sha256"] == hashlib.sha256(encoded).hexdigest()


def test_written_provenance_verifies_and_detects_tampering(tmp_path, monkeypatch):
    _deterministic_sources(monkeypatch)
    sbom_path, record_path = provenance.write_build_provenance(tmp_path)

    verified = provenance.verify_build_provenance(tmp_path)
    assert verified["record"]["application"]["version"] == APP_VERSION
    assert sbom_path.name == provenance.SBOM_FILENAME
    assert record_path.name == provenance.BUILD_RECORD_FILENAME

    sbom_path.write_bytes(sbom_path.read_bytes() + b" ")
    with pytest.raises(RuntimeError, match="digest does not match"):
        provenance.verify_build_provenance(tmp_path)


def test_provenance_survives_windows_default_text_newlines(tmp_path, monkeypatch):
    _deterministic_sources(monkeypatch)
    original_write_text = Path.write_text

    def windows_write_text(path, data, *args, **kwargs):
        if kwargs.get("newline") is None:
            kwargs["newline"] = "\r\n"
        return original_write_text(path, data, *args, **kwargs)

    monkeypatch.setattr(Path, "write_text", windows_write_text)
    sbom_path, record_path = provenance.write_build_provenance(tmp_path)
    provenance.verify_build_provenance(tmp_path)
    assert b"\r\n" not in sbom_path.read_bytes()
    assert b"\r\n" not in record_path.read_bytes()


def test_frozen_provenance_is_byte_exact(tmp_path, monkeypatch):
    _deterministic_sources(monkeypatch)
    source = tmp_path / "source"
    provenance.write_build_provenance(source)
    executable = tmp_path / "CartoVox" / "CartoVox.exe"
    executable.parent.mkdir(parents=True)
    executable.write_bytes(b"app")
    bundled = executable.parent / "_internal" / "build-provenance"
    bundled.mkdir(parents=True)
    for filename in (provenance.BUILD_RECORD_FILENAME, provenance.SBOM_FILENAME):
        (bundled / filename).write_bytes((source / filename).read_bytes())

    assert verify_frozen_build_provenance(executable, source) == bundled
    (bundled / provenance.BUILD_RECORD_FILENAME).write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="schema"):
        verify_frozen_build_provenance(executable, source)


def test_release_dependencies_and_provenance_are_reviewable_repo_contracts():
    root = Path(__file__).resolve().parents[1]
    requirements = (root / "desktop/build/requirements.txt").read_text()
    runtime_requirements = (root / "requirements.txt").read_text()
    constraints = (root / "desktop/build/constraints-py314.txt").read_text()
    spec = (root / "desktop/build/cartovox.spec").read_text()
    build_script = (root / "desktop/build/build.py").read_text()
    portable_script = (root / "scripts/build_linux_portable.sh").read_text()
    readme = (root / "README.md").read_text()

    assert "--require-hashes" in requirements
    assert "-r lock-py314.txt" in requirements
    assert "-c constraints-py314.txt" in (root / "desktop/build/requirements.in").read_text()
    assert any(line.startswith("pypdf")
               for line in runtime_requirements.splitlines())
    assert ("pypdf", "runtime") in provenance.DEPENDENCIES
    for dependency in (
        "matplotlib", "numpy", "Pillow", "pypdf", "pywebview",
        "PyInstaller", "PySide6", "PySide6-Addons",
        "PySide6-Essentials", "PySide6-WebEngine", "PySide6-Pdf", "shiboken6",
    ):
        assert any(line.startswith(f"{dependency}==")
                   for line in constraints.splitlines())
    assert '"build-provenance"' in spec
    # Every build path verifies the provenance record it just embedded. This
    # used to be counted across the hosted build workflows; the builds now
    # run on the machines themselves, so it is asserted of the scripts that
    # do the building. `build.py` covers the frozen bundle on each platform,
    # and `scripts/verify_installer.py` covers the copy that comes back out
    # of every artifact -- which is where the record can go missing.
    verification_script = (root / "scripts/verify_installer.py").read_text()
    assert "verify_build_provenance" in build_script
    assert "verify_build_provenance" in verification_script
    # The portable bundle is assembled in one container and unpacked in
    # another, so it is the one artifact that has to ask for its verification
    # by name. What it asks for is that same script, not a looser copy.
    assert "scripts/verify_installer.py --portable" in portable_script
    assert '"$PYTHON" -m venv --clear "$VENV"' in portable_script
    # Docker receives this as one single-quoted shell argument. An apostrophe
    # inside a comment ended that argument in an unreleased attempt and expanded $PYTHON on
    # the host before the container ever reached the freeze.
    freeze_payload = portable_script.split("/bin/bash -lc '", 1)[1].split(
        "\n  '", 1
    )[0]
    assert '"$PYTHON" -m venv --clear "$VENV"' in freeze_payload
    assert "'" not in freeze_payload
    # The release-dependency review policy lives in the installing reference,
    # which is where install and build detail moved when the README was cut
    # back to a product front door.
    installing = (root / "docs/reference/installing.md").read_text()
    assert "never updated silently" in installing
    assert "urgent security fix" in installing
    # The user-facing half of the same promise stays in the README. It used to
    # be that CartoVox reported updates and never applied one itself; retiring
    # the poll made it stronger rather than weaker, so what is pinned is the
    # stronger claim -- the application reaches the network for nothing at all.
    assert "no network request of its own" in readme
    assert "does not check for" in readme


@pytest.mark.parametrize("fields,expected", [
    ({"License-Expression": "BSD-3-Clause"}, {"expression": "BSD-3-Clause"}),
    ({"Classifier": ["License :: OSI Approved :: MIT License", "Programming Language :: Python"]},
     {"names": ["MIT License"]}),
    ({"License": "Apache 2.0"}, {"names": ["Apache 2.0"]}),
    ({"License": "Copyright (c) 2001\nPermission is hereby granted..."}, None),
    ({"License": "UNKNOWN"}, None),
    ({}, None),
])
def test_declared_licences_reach_the_inventory_and_nothing_is_guessed(fields, expected):
    distribution = FakeDistribution("Pkg", "1.0")
    distribution.metadata.update(fields)
    assert provenance._licence(distribution) == expected


def test_the_sbom_carries_each_component_licence(monkeypatch):
    rows = [
        {"name": "Alpha", "normalized_name": "alpha", "version": "1.0", "scope": "runtime",
         "direct": True, "required_by": ["cartovox"], "requires": [],
         "license": {"expression": "MIT"},
         "content_fingerprint": {"algorithm": "SHA-256", "value": "0" * 64,
                                 "basis": "sorted installed wheel RECORD identities", "file_count": 1}},
        {"name": "Beta", "normalized_name": "beta", "version": "2.0", "scope": "runtime",
         "direct": True, "required_by": ["cartovox"], "requires": [],
         "license": None,
         "content_fingerprint": {"algorithm": "SHA-256", "value": "1" * 64,
                                 "basis": "sorted installed wheel RECORD identities", "file_count": 1}},
    ]
    monkeypatch.setattr(provenance, "dependency_inventory", lambda **_: rows)
    sbom, _record = provenance.build_documents(system="Darwin", machine="arm64")
    by_name = {component["name"]: component for component in sbom["components"]}
    assert by_name["Alpha"]["licenses"] == [{"expression": "MIT"}]
    assert "licenses" not in by_name["Beta"]


def _platform_environment(sys_platform):
    from packaging.markers import default_environment
    environment = dict(default_environment())
    environment.update({"sys_platform": sys_platform, "python_version": "3.14",
                        "python_full_version": "3.14.8",
                        "implementation_name": "cpython",
                        "platform_system": {"darwin": "Darwin", "win32": "Windows",
                                            "linux": "Linux"}[sys_platform]})
    return environment


@pytest.mark.parametrize("sys_platform", ["darwin", "win32", "linux"])
def test_the_lock_holds_every_reviewed_pin_on_every_platform(sys_platform):
    from packaging.requirements import Requirement
    root = Path(__file__).resolve().parents[1]
    environment = _platform_environment(sys_platform)
    locked = provenance.locked_versions(environment=environment)
    constraints = (root / "desktop/build/constraints-py314.txt").read_text()
    reviewed = 0
    for raw in constraints.splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        requirement = Requirement(line)
        if requirement.marker and not requirement.marker.evaluate(environment):
            continue
        (pin,) = requirement.specifier
        name = provenance._normalized_name(requirement.name)
        assert locked.get(name) == pin.version, (name, locked.get(name), pin.version)
        reviewed += 1
    assert reviewed >= 7
    # The platform's own shell reaches the lock: pyobjc on macOS, pythonnet on
    # Windows, Qt on Linux -- and never another platform's.
    own = {"darwin": "pyobjc-core", "win32": "pythonnet", "linux": "pyside6"}
    for platform_name, package in own.items():
        assert (package in locked) == (platform_name == sys_platform), package


def test_a_build_refuses_an_environment_that_differs_from_the_lock(tmp_path):
    from importlib import metadata
    installed = metadata.version("pytest")
    lock = tmp_path / "lock-py314.txt"
    lock.write_text(f"pytest=={installed}\n", encoding="utf-8")
    assert provenance.verify_locked_environment(lock) == {"pytest": installed}

    lock.write_text("pytest==0.0.1\nnot-a-real-package-cartovox==1.0\n", encoding="utf-8")
    with pytest.raises(RuntimeError) as refused:
        provenance.verify_locked_environment(lock)
    assert f"pytest {installed} (lock: 0.0.1)" in str(refused.value)
    assert "not-a-real-package-cartovox is not installed" in str(refused.value)
    assert "pip install -r desktop/build/requirements.txt" in str(refused.value)

    lock.write_text("pytest>=8\n", encoding="utf-8")
    with pytest.raises(RuntimeError, match="must pin exactly"):
        provenance.locked_versions(lock)


def test_every_freeze_checks_the_lock_before_recording_provenance():
    import inspect
    from desktop.build import build as desktop_build
    source = inspect.getsource(desktop_build.freeze)
    assert source.index("verify_locked_environment()") < source.index("write_build_provenance(")
    root = Path(__file__).resolve().parents[1]
    assert "-r lock-py314.txt" in (root / "desktop/build/requirements.txt").read_text()
