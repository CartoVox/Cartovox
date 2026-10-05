"""Missing/partial credentials and failed signing cannot become acceptance."""
import json
from pathlib import Path
import plistlib
from types import SimpleNamespace
import pytest
from desktop.build import signing


def test_unsigned_defaults_and_partial_configuration_are_explicit(monkeypatch):
    assert signing.mac_config({}) is None
    assert signing.windows_config({}) is None
    for env in ({signing.IDENTITY:'-'},{signing.IDENTITY:'Developer ID Application: Example'}, {signing.PROFILE:'stored'}):
        with pytest.raises(ValueError):signing.mac_config(env)
    for env in ({signing.CERT:'A'*40},{signing.CERT:'A'*40,signing.TIMESTAMP:'http://example.org'},{signing.CERT:'bad',signing.TIMESTAMP:'https://example.org'}):
        with pytest.raises(ValueError):signing.windows_config(env)
    assert plistlib.loads(signing.ENTITLEMENTS.read_bytes())=={}


def mac(monkeypatch):
    monkeypatch.setattr(signing.sys,'platform','darwin')
    monkeypatch.setenv(signing.IDENTITY,'Developer ID Application: Example (TEAM)')
    monkeypatch.setenv(signing.PROFILE,'stored-profile')


@pytest.mark.parametrize('status',['Invalid','Rejected','In Progress'])
def test_notary_rejection_never_staples(monkeypatch,tmp_path,status):
    mac(monkeypatch);artifact=tmp_path/'app.dmg';artifact.write_bytes(b'fixture');calls=[]
    def run(command,**kwargs):
        calls.append(command);return SimpleNamespace(stdout=json.dumps({'status':status,'id':'submission'}))
    with pytest.raises(RuntimeError,match='not Accepted'):signing.notarize_macos(artifact,run=run)
    assert not any('stapler' in command for command in calls)


def test_accepted_notary_requires_stapling_and_signature_verification(monkeypatch,tmp_path):
    mac(monkeypatch);artifact=tmp_path/'app.dmg';artifact.write_bytes(b'fixture');calls=[]
    def run(command,**kwargs):
        calls.append(command);return SimpleNamespace(stdout=json.dumps({'status':'Accepted','id':'submission'}))
    assert signing.notarize_macos(artifact,run=run)=={'status':'Accepted','submission_id':'submission','stapled':True}
    assert calls[-3:]==[['xcrun','stapler','staple',str(artifact)],['xcrun','stapler','validate',str(artifact)],['codesign','--verify','--strict','--verbose=2',str(artifact)]]


def test_windows_signs_selected_certificate_and_verifies_timestamped_result(monkeypatch,tmp_path):
    monkeypatch.setattr(signing.sys,'platform','win32')
    monkeypatch.setenv(signing.CERT,'A'*40);monkeypatch.setenv(signing.TIMESTAMP,'https://timestamp.example.org')
    monkeypatch.setenv('ATLAS_WINDOWS_SIGNTOOL','signtool.exe')
    artifact=tmp_path/"author's app.exe";artifact.write_bytes(b'fixture');calls=[]
    assert signing.sign_windows(artifact,run=calls.append)
    assert calls[0][1:9]==['sign','/sha1','A'*40,'/fd','SHA256','/tr','https://timestamp.example.org','/td']
    signing.verify_windows_signature(artifact,'A'*40,run=calls.append)
    assert "author''s app.exe" in calls[-1][-1]
    assert 'TimeStamperCertificate' in calls[-1][-1] and 'SignerCertificate.Thumbprint' in calls[-1][-1]


def test_configured_signing_refuses_the_wrong_native_platform(monkeypatch,tmp_path):
    mac(monkeypatch);monkeypatch.setattr(signing.sys,'platform','linux')
    with pytest.raises(RuntimeError,match='native macOS'):signing.notarize_macos(tmp_path/'unused')
