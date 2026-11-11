"""Release pins retain markers; pip rejects changed or unhashed archives."""
import hashlib
from pathlib import Path
import subprocess
import sys
import zipfile

import pytest
from packaging.markers import default_environment

from desktop.build.build_provenance import locked_requirements, locked_versions

ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize('platform', ['darwin', 'win32', 'linux'])
def test_hash_lock_and_source_constraints_have_same_platform_pins(platform):
    environment = dict(default_environment(), sys_platform=platform,
                       python_version='3.14', python_full_version='3.14.8')
    build = ROOT / 'desktop/build'
    assert locked_versions(build/'lock-py314.txt', environment=environment) == locked_versions(
        build/'versions-py314.txt', environment=environment)
    records = locked_requirements(build/'lock-py314.txt')
    assert records and all(hashes for _requirement, hashes in records)
    assert all(len(h) == 64 for _requirement, hashes in records for h in hashes)


def test_continued_hash_records_retain_markers_and_legacy_pins(tmp_path):
    lock = tmp_path/'lock.txt'
    lock.write_text('a==1 ; sys_platform == "win32" \\\n --hash=sha256:'+'a'*64+' \\\n --hash=sha256:'+'b'*64+'\n# next record\nb==2\n')
    records = locked_requirements(lock)
    assert records[0][1] == ('a'*64, 'b'*64)
    assert locked_versions(lock, environment=dict(default_environment(), sys_platform='linux')) == {'b':'2'}


@pytest.mark.parametrize('record', [
    'a==1 \\\n --hash=sha256:bad\n',
    'a==1 \\\n', 'a==1.*\n', 'a>=1\n', '--find-links=https://example.invalid\n',
])
def test_malformed_hashes_and_unbounded_locks_are_refused(tmp_path, record):
    lock = tmp_path/'lock.txt'; lock.write_text(record)
    with pytest.raises(RuntimeError):
        locked_requirements(lock)


def test_conflicting_active_pins_are_refused(tmp_path):
    lock = tmp_path/'lock.txt'; lock.write_text('a==1\na==2\n')
    with pytest.raises(RuntimeError, match='conflicting pins'):
        locked_versions(lock)


def test_release_entrypoint_enforces_hashes_and_resolver_keeps_reviewed_inputs():
    build = ROOT/'desktop/build'
    lines = [s.strip() for s in (build/'requirements.txt').read_text().splitlines()
             if s.strip() and not s.lstrip().startswith('#')]
    assert lines == ['--require-hashes', '-r lock-py314.txt']
    assert '-c constraints-py314.txt' in (build/'requirements.in').read_text()
    script = (ROOT/'scripts/lock_release_dependencies.sh').read_text()
    assert '--generate-hashes' in script and 'requirements.in' in script


def test_every_release_script_installs_the_hashed_lock_with_require_hashes():
    """Each pip install a build runs downloads only archives the lock hashes."""
    import re
    scripts = ['scripts/build_linux_deb.sh', 'scripts/build_linux_portable.sh',
               'docs/python-upgrade-2026-10-15.md']
    for name in scripts:
        text = (ROOT/name).read_text().replace('\\\n', ' ')
        if name.endswith('.md'):
            # Only the current (3.14) Windows steps; the 3.13 section is history.
            text = text[text.index('release-venv-py314'):]
        installs = [line for line in text.splitlines()
                    if re.search(r'-m pip install', line) and 'requirements-test.txt' not in line]
        assert installs, name
        if name.endswith('.sh'):
            # The container steps sit inside one single-quoted string, where a
            # stray apostrophe in a comment ends the script early.
            checked = subprocess.run(['bash', '-n', str(ROOT/name)], capture_output=True, text=True)
            assert checked.returncode == 0, checked.stderr
        for line in installs:
            assert '--require-hashes' in line, (name, line)
            assert re.search(r'desktop[/\\]build[/\\]requirements\.txt', line), (name, line)


def test_real_pip_accepts_expected_local_wheel_and_rejects_tampering(tmp_path):
    if subprocess.run([sys.executable, '-m', 'pip', '--version'], capture_output=True).returncode:
        pytest.skip('pip is required for the offline archive check')
    wheel = tmp_path/'cartovox_hash_fixture-1.0-py3-none-any.whl'
    dist = 'cartovox_hash_fixture-1.0.dist-info'
    with zipfile.ZipFile(wheel, 'w') as archive:
        archive.writestr('cartovox_hash_fixture.py', '# inert local hash fixture\n')
        archive.writestr(f'{dist}/METADATA', 'Metadata-Version: 2.1\nName: cartovox-hash-fixture\nVersion: 1.0\n')
        archive.writestr(f'{dist}/WHEEL', 'Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n')
        archive.writestr(f'{dist}/RECORD', '')
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    requirements = tmp_path/'requirements.txt'
    requirements.write_text(f'cartovox-hash-fixture==1.0 --hash=sha256:{digest}\n')
    command = [sys.executable, '-m', 'pip', 'download', '--no-index', '--no-cache-dir',
               '--disable-pip-version-check', '--find-links', str(tmp_path), '--require-hashes',
               '-r', str(requirements)]
    accepted = subprocess.run(command+['--dest', str(tmp_path/'accepted')], capture_output=True, text=True)
    assert accepted.returncode == 0, accepted.stdout+accepted.stderr
    wheel.write_bytes(wheel.read_bytes()+b'changed')
    refused = subprocess.run(command+['--dest', str(tmp_path/'refused')], capture_output=True, text=True)
    assert refused.returncode != 0 and 'DO NOT MATCH THE HASHES' in refused.stderr
    requirements.write_text('cartovox-hash-fixture==1.0\n')
    missing = subprocess.run(command+['--dest', str(tmp_path/'missing')], capture_output=True, text=True)
    assert missing.returncode != 0 and 'Hashes are required' in missing.stderr
