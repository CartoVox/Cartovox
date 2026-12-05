"""Single-file Linux packaging keeps the frozen onedir relocatable and self-contained."""
import hashlib

import pytest

from desktop.build import linux_appimage as appimage
from desktop.build.release_checksums import desktop_matrix_names, linux_appimage_name
from desktop.build.release_orchestrator import current_platform_asset_names
from desktop.linux_update import detect_install
from desktop.updates import platform_asset
from scripts.verify_installer import VerificationError, verify_linux_appimage


def test_appdir_launches_from_any_directory_and_forwards_project(tmp_path):
    import subprocess
    frozen = tmp_path / "frozen"
    frozen.mkdir()
    program = frozen / "CartoVox"
    program.write_text('#!/bin/sh\nprintf "%s" "$1"\n')
    program.chmod(0o755)
    (frozen / "link").symlink_to("CartoVox")
    appdir = tmp_path / "A path with spaces.AppDir"
    appimage.stage(frozen, appdir)
    entry = appdir / "AppRun"
    assert (entry.resolve().parent / "link").is_symlink()
    assert (appdir / ".DirIcon").resolve().read_bytes().startswith(b"\x89PNG")
    assert "Exec=cartovox %F" in (appdir / "cartovox.desktop").read_text()
    assert subprocess.check_output([entry, "My World.cartovox"], cwd=tmp_path) == b"My World.cartovox"
    assert detect_install(entry.resolve(), frozen=True) is None
    assert platform_asset("linux", "x86_64", executable=entry.resolve()) is None


def test_inputs_and_release_matrix(tmp_path, monkeypatch):
    tool = tmp_path / "tool"
    tool.write_bytes(b"pinned")
    monkeypatch.setenv("TOOL", str(tool))
    assert appimage._input("TOOL", hashlib.sha256(b"pinned").hexdigest()) == tool
    with pytest.raises(RuntimeError, match="SHA-256"):
        appimage._input("TOOL", "0" * 64)
    assert linux_appimage_name("1.1") not in desktop_matrix_names("1.1")
    assert current_platform_asset_names("1.1.1", system="Linux", machine="x86_64", appimage=True) == [
        linux_appimage_name("1.1.1")]
    tool.chmod(0o755)
    with pytest.raises(VerificationError, match="type-2"):
        verify_linux_appimage(tool, scratch=tmp_path)


@pytest.fixture
def linux_packaging(tmp_path, monkeypatch):
    import os
    from pathlib import Path
    import shutil
    import sys

    if os.name == 'nt':
        pytest.skip('the Linux packaging scripts need a POSIX shell')
    from desktop.build.release_checksums import portable_linux_name
    from desktop.version import installer_stem

    root = Path(__file__).resolve().parents[1]
    scripts = tmp_path / 'scripts'
    scripts.mkdir()
    for name in ('build_linux_portable.sh', 'build_linux_deb.sh'):
        shutil.copy2(root / 'scripts' / name, scripts / name)
    stub = tmp_path / 'stub'
    stub.mkdir()
    out = tmp_path / 'desktop/dist/installers'
    out.mkdir(parents=True)
    fake_shell = {
        'uname': 'printf "%s\\n" "$TEST_PACKAGING_ARCH"\n',
        'python3': """case "$*" in
  *--check-release-tag*) printf '%s\\n' "$*" >> "$TEST_PACKAGING_TAGS" ;;
  *portable_linux_name*) printf '%s\\n' "$TEST_PORTABLE_NAME" ;;
  *installer_stem*) printf '%s\\n' "$TEST_DEB_NAME" ;;
  *) exit 5 ;;
esac
""",
        'git': 'if [ "$1" = rev-parse ]; then printf "%s\\n" demo-source; fi\n',
        'docker': f"""#!{sys.executable}
import json
import os
from pathlib import Path
import sys
with open(os.environ['TEST_PACKAGING_CALLS'], 'a') as calls:
    calls.write(json.dumps(sys.argv[1:]) + '\\n')
if sys.argv[1] == 'run':
    command = sys.argv[-1]
    if '--linux-portable --skip-freeze' in command:
        frozen = Path('desktop/dist/app/CartoVox/CartoVox')
        frozen.parent.mkdir(parents=True)
        frozen.write_bytes(b'one freeze')
        frozen.chmod(0o755)
        Path('desktop/dist/installers', os.environ['TEST_PORTABLE_NAME']).touch()
    if '--installer --skip-freeze' in command:
        assert Path('desktop/dist/app/CartoVox/CartoVox').read_bytes() == b'one freeze'
        Path('desktop/dist/installers', os.environ['TEST_DEB_NAME']).touch()
""",
    }
    for name, body in fake_shell.items():
        path = stub / name
        path.write_text(body if body.startswith('#!') else '#!/bin/sh\n' + body)
        path.chmod(0o755)
    monkeypatch.setenv('PATH', str(stub) + os.pathsep + os.environ['PATH'])
    monkeypatch.setenv('TEST_PACKAGING_CALLS', str(tmp_path / 'docker-calls'))
    monkeypatch.setenv('TEST_PACKAGING_TAGS', str(tmp_path / 'tag-checks'))
    monkeypatch.setenv('TEST_PORTABLE_NAME', portable_linux_name())
    monkeypatch.setenv('TEST_DEB_NAME', f'{installer_stem()}-Linux-x64.deb')
    monkeypatch.setenv('CARTOVOX_APPIMAGETOOL', str(tmp_path / 'tool'))
    monkeypatch.setenv('CARTOVOX_APPIMAGE_RUNTIME', str(tmp_path / 'runtime'))
    monkeypatch.delenv('CARTOVOX_APPIMAGE_EMULATOR', raising=False)
    return scripts / 'build_linux_portable.sh'


@pytest.mark.parametrize('architecture', ['arm64', 'aarch64'])
def test_arm_appimage_build_requires_the_emulator_before_starting_docker(
        linux_packaging, architecture, tmp_path, monkeypatch):
    import subprocess

    monkeypatch.setenv('TEST_PACKAGING_ARCH', architecture)
    result = subprocess.run(['bash', str(linux_packaging), '--appimage'],
                            capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert 'CARTOVOX_APPIMAGE_EMULATOR' in result.stderr and 'qemu-x86_64-static' in result.stderr
    assert not (tmp_path / 'docker-calls').exists()


@pytest.mark.parametrize('skip_verify', [False, True])
def test_all_linux_formats_use_one_freeze(linux_packaging, skip_verify, tmp_path, monkeypatch):
    import json
    import subprocess

    monkeypatch.setenv('TEST_PACKAGING_ARCH', 'arm64')
    emulator = tmp_path / 'emulator with spaces'
    emulator.touch(mode=0o755)
    monkeypatch.setenv('CARTOVOX_APPIMAGE_EMULATOR', str(emulator))
    args = ['bash', str(linux_packaging), '--appimage', '--deb', '--tag', 'v1.1.3']
    if skip_verify:
        args.append('--skip-verify')
    result = subprocess.run(args, capture_output=True, text=True, check=False)
    assert result.returncode == 0, result.stderr
    commands = [json.loads(line) for line in (tmp_path / 'docker-calls').read_text().splitlines()]
    runs = [command for command in commands if command[0] == 'run']
    assert len(runs) == (2 if skip_verify else 3)
    freeze = runs[0][-1]
    assert freeze.count('"$VENV/bin/python" desktop/build/build.py\n') == 1
    assert '--linux-portable --skip-freeze' in freeze and '--linux-appimage --skip-freeze' in freeze
    assert f'{emulator}:/tools/emulator:ro' in runs[0]
    assert '--installer --skip-freeze' in runs[-1][-1]
    if not skip_verify:
        assert 'verify_installer.py --portable' in runs[1][-1]
        assert 'verify_installer.py "$IMAGE"' in runs[1][-1]
        assert f'{emulator}:/tools/emulator:ro' in runs[1]
    assert (tmp_path / 'tag-checks').read_text().splitlines() == [
        'desktop/build/build.py --check-release-tag v1.1.3',
        'desktop/build/build.py --check-release-tag v1.1.3',
    ]
