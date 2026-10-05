"""Optional native release signing; missing credentials never imply acceptance.

macOS uses a Keychain notary profile, Windows a certificate-store thumbprint.
No certificate passwords or private keys travel in command arguments.
"""
from __future__ import annotations
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from urllib.parse import urlsplit

IDENTITY='ATLAS_MACOS_CODESIGN_IDENTITY'
PROFILE='ATLAS_MACOS_NOTARY_PROFILE'
CERT='ATLAS_WINDOWS_CERT_THUMBPRINT'
TIMESTAMP='ATLAS_WINDOWS_TIMESTAMP_URL'
ENTITLEMENTS=Path(__file__).with_name('macos-entitlements.plist')


def mac_config(environ=None):
    env=os.environ if environ is None else environ
    identity=env.get(IDENTITY,'').strip();profile=env.get(PROFILE,'').strip()
    if not identity and not profile:return None
    if not identity.startswith('Developer ID Application:') or not profile:
        raise ValueError('Signed macOS builds require a Developer ID Application identity and ATLAS_MACOS_NOTARY_PROFILE.')
    return identity,profile


def windows_config(environ=None):
    env=os.environ if environ is None else environ
    cert=env.get(CERT,'').strip();timestamp=env.get(TIMESTAMP,'').strip()
    if not cert and not timestamp:return None
    url=urlsplit(timestamp)
    if not re.fullmatch(r'[0-9a-fA-F]{40}',cert) or url.scheme!='https' or not url.hostname or url.username or url.password or url.fragment:
        raise ValueError('Signed Windows builds require a 40-hex certificate-store thumbprint and an HTTPS timestamp URL without credentials.')
    tool=env.get('ATLAS_WINDOWS_SIGNTOOL','').strip() or shutil.which('signtool')
    if not tool:raise ValueError('Windows signing requires the SDK signtool or ATLAS_WINDOWS_SIGNTOOL.')
    return tool,cert,timestamp


def validate_native_configuration():
    if sys.platform=='darwin':mac_config()
    elif sys.platform.startswith('win'):windows_config()


def sign_windows(path: Path, *, run=None):
    config=windows_config()
    if config is None:return False
    if not sys.platform.startswith('win'):raise RuntimeError('Authenticode signing requires native Windows.')
    if not Path(path).is_file():raise FileNotFoundError(path)
    tool,cert,timestamp=config
    invoke=run or (lambda command:subprocess.run(command,check=True))
    invoke([tool,'sign','/sha1',cert,'/fd','SHA256','/tr',timestamp,'/td','SHA256',str(path)])
    invoke([tool,'verify','/pa','/all','/v',str(path)])
    return True


def verify_windows_signature(path: Path, cert: str, *, run=None):
    """Require a valid expected publisher and timestamp, including odd paths."""
    if not re.fullmatch(r'[0-9a-fA-F]{40}',cert):raise ValueError('Invalid certificate thumbprint')
    # Literal PS quoting doubles apostrophes; path is never a script fragment.
    quoted=str(Path(path).resolve()).replace("'","''")
    script=("$s=Get-AuthenticodeSignature -LiteralPath '"+quoted+"'; "
            "if ($s.Status -ne 'Valid' -or $s.SignerCertificate.Thumbprint -ne '"+cert+
            "' -or $null -eq $s.TimeStamperCertificate) {exit 1}")
    (run or (lambda command:subprocess.run(command,check=True)))(['powershell','-NoProfile','-NonInteractive','-Command',script])


def notarize_macos(path: Path, *, run=None):
    config=mac_config()
    if config is None:return None
    if sys.platform!='darwin':raise RuntimeError('Notarization requires native macOS.')
    if not Path(path).is_file():raise FileNotFoundError(path)
    identity,profile=config
    invoke=run or subprocess.run
    invoke(['codesign','--force','--timestamp','--sign',identity,str(path)],check=True)
    result=invoke(['xcrun','notarytool','submit',str(path),'--keychain-profile',profile,'--wait','--output-format','json'],check=True,capture_output=True,text=True)
    receipt=json.loads(result.stdout)
    # Keep the submission ID even on rejection, for the native notary log.
    Path(str(path)+'.notarization.json').write_text(json.dumps(receipt,indent=2)+'\n', encoding='utf-8')
    if receipt.get('status')!='Accepted' or not receipt.get('id'):
        raise RuntimeError('Apple notarization was not Accepted; retain the submission ID and review its notary log.')
    invoke(['xcrun','stapler','staple',str(path)],check=True)
    invoke(['xcrun','stapler','validate',str(path)],check=True)
    invoke(['codesign','--verify','--strict','--verbose=2',str(path)],check=True)
    return {'status':'Accepted','submission_id':receipt['id'],'stapled':True}
