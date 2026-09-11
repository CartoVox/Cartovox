import json
from pathlib import Path

import pytest

import desktop.build.build_provenance as provenance
from desktop.build.build import verify_frozen_build_provenance
from desktop.version import APP_VERSION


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
        "scope": "runtime", "direct": True, "required_by": ["atlas-studio"],
        "requires": [],
        "content_fingerprint": {
            "algorithm": "SHA-256", "value": "a" * 64,
            "basis": "sorted installed wheel RECORD identities", "file_count": 2,
        },
    }]
    monkeypatch.setattr(provenance, "dependency_inventory", lambda **_kwargs: dependencies)
    monkeypatch.setattr(provenance, "_source_commit", lambda: "1" * 40)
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
    assert record["source"] == {"commit": "1" * 40, "dirty": False}
    assert record["builder"]["node"] == "v24.0.0"
    assert record["expected_artifacts"] == [
        f"Atlas-Studio-{APP_VERSION}-Windows-Setup.exe"]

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
    executable = tmp_path / "Atlas Studio" / "Atlas Studio.exe"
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
    constraints = (root / "desktop/build/constraints-py312.txt").read_text()
    dependabot = (root / ".github/dependabot.yml").read_text()
    spec = (root / "desktop/build/atlas_studio.spec").read_text()
    desktop_workflow = (root / ".github/workflows/build-desktop.yml").read_text()
    portable_workflow = (
        root / ".github/workflows/build-linux-portable.yml").read_text()
    readme = (root / "README.md").read_text()

    assert "-c constraints-py312.txt" in requirements
    assert any(line.startswith("pypdf")
               for line in runtime_requirements.splitlines())
    assert ("pypdf", "runtime") in provenance.DEPENDENCIES
    for dependency in (
        "certifi", "matplotlib", "numpy", "Pillow", "pypdf", "pywebview",
        "PyInstaller", "PyQt6", "PyQt6-WebEngine",
    ):
        assert any(line.startswith(f"{dependency}==")
                   for line in constraints.splitlines())
    assert "interval: weekly" in dependabot
    assert "atlas-python-release" in dependabot
    assert '"build-provenance"' in spec
    assert desktop_workflow.count("from desktop.build.build_provenance import") == 3
    assert portable_workflow.count(
        "from desktop.build.build_provenance import") == 1
    # The release-dependency review policy lives in the installing reference,
    # which is where install and build detail moved when the README was cut
    # back to a product front door. The user-facing half of the same promise
    # stays in the README: Atlas reports updates and never applies one itself.
    installing = (root / "docs/reference/installing.md").read_text()
    assert "never updated silently" in installing
    assert "urgent security fix" in installing
    assert "never silently replaces itself" in readme
