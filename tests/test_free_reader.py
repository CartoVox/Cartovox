"""The portable reader bounds ZIPs, checks bytes and stays inert/offline."""
import base64
import io
import json
from pathlib import Path
import shutil
import struct
import subprocess
import zipfile
import pytest
from world.free_reader import build

ROOT = Path(__file__).resolve().parents[1]


def reader(archive, operation='catalog', name=None):
    node = shutil.which('node')
    if not node: pytest.skip('Node is unavailable')
    script = """const fs=require('fs'),api=require('./web/free-reader.js');
const input=JSON.parse(fs.readFileSync(0,'utf8'));
(async()=>{try{const bytes=Buffer.from(input.bytes,'base64'),file=new File([bytes],'packet.zip');
const archive=await api.openArchive(file);let result;
if(input.operation==='read')result=Buffer.from(await archive.read(input.name)).toString('base64');
else result=await api.catalog(archive);process.stdout.write(JSON.stringify({result}));
}catch(error){process.stdout.write(JSON.stringify({error:error.message}));}})();"""
    data = dict(bytes=base64.b64encode(archive).decode(),operation=operation,name=name)
    result = subprocess.run([node,'-e',script],input=json.dumps(data),cwd=ROOT,
                            capture_output=True,text=True,check=True,timeout=15)
    return json.loads(result.stdout)


def packet(files, compression=zipfile.ZIP_DEFLATED):
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w',compression=compression) as archive:
        for name,text in files.items(): archive.writestr(name,text)
    return stream.getvalue()


def test_packet_and_world_catalogs_read_only_eligible_members():
    raw=packet({'A/Companion.md':'# A\n[[Westreach]]','A/Realms/Westreach.md':'A realm','A/Map.png':b'map','A/active.html':'<script>bad()</script>'})
    result=reader(raw)['result']
    assert result['kind']=='packet' and len(result['pages'])==2 and len(result['maps'])==1
    assert base64.b64decode(reader(raw,'read','A/Realms/Westreach.md')['result'])==b'A realm'
    raw=packet({'atlas-project.json':json.dumps(dict(format='cartovox-project-backup',schema_version=1,project_name='My World')),
                'project/world.json':'{}','project/world_summary.json':'{}','project/world_data.npz':b'not interpreted',
                'project/codex/Author Notes.md':'private','project/WORLDBOOK.md':'# Book','project/01_relief.png':b'map',
                'project/.sync-preserved/current.md':'retained','project/revisions/old.md':'revision'})
    result=reader(raw)['result']
    assert result['kind']=='world' and result['title']=='My World'
    assert [row['path'] for row in result['pages']]==['codex/Author Notes.md','WORLDBOOK.md']


@pytest.mark.parametrize('path',['../secret.md','A/../../secret.md','A//secret.md','/absolute.md','C:/secret.md','A\\secret.md'])
def test_unsafe_member_paths_refused_before_catalog(path):
    assert 'unsafe' in reader(packet({'A/Companion.md':'A',path:'no'}))['error']


def test_symlink_encryption_duplicate_and_crc_corruption_are_rejected():
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as archive:
        info=zipfile.ZipInfo('A/link.md');info.create_system=3;info.external_attr=0o120777<<16
        archive.writestr(info,'outside');archive.writestr('A/Companion.md','A')
    assert 'special' in reader(stream.getvalue())['error']
    with pytest.warns(UserWarning):
        stream=io.BytesIO()
        with zipfile.ZipFile(stream,'w') as archive:
            archive.writestr('A/Companion.md','one');archive.writestr('A/Companion.md','two')
    assert 'duplicate' in reader(stream.getvalue())['error']
    raw=bytearray(packet({'A/Companion.md':'original'},zipfile.ZIP_STORED))
    raw[raw.index(b'original')]=ord('X')
    assert 'checksum' in reader(raw,'read','A/Companion.md')['error']
    raw=bytearray(packet({'A/Companion.md':'A'}));central=raw.index(b'PK\x01\x02')
    struct.pack_into('<H',raw,central+8,1)
    assert 'encrypted' in reader(raw)['error']


def test_actual_expansion_cannot_exceed_the_declared_size():
    raw=bytearray(packet({'A/Companion.md':'A'*10000}));central=raw.index(b'PK\x01\x02')
    struct.pack_into('<I',raw,central+24,20)
    assert 'declared size' in reader(raw,'read','A/Companion.md')['error']


def test_generic_and_incomplete_archives_have_clear_errors():
    assert 'reader companion' in reader(packet({'notes.md':'ordinary'}))['error']
    raw=packet({'atlas-project.json':json.dumps(dict(format='cartovox-project-backup',schema_version=1))})
    assert 'incomplete' in reader(raw)['error']
    assert 'complete ZIP' in reader(packet({'A/Companion.md':'A'})[:-10])['error']


def test_a_world_backup_lists_and_sizes_its_webp_plates():
    # Plates and city plans are kept as lossless WebP inside a world folder.
    from PIL import Image
    from world.sheet_files import WEBP_OPTIONS
    node = shutil.which('node')
    if not node: pytest.skip('Node is unavailable')
    buffer = io.BytesIO()
    Image.new('RGB', (321, 123), (20, 40, 60)).save(buffer, **WEBP_OPTIONS)
    webp = buffer.getvalue()
    raw = packet({'atlas-project.json': json.dumps(dict(format='cartovox-project-backup', schema_version=1, project_name='W')),
                  'project/world.json': '{}', 'project/world_summary.json': '{}', 'project/world_data.npz': b'x',
                  'project/plates/00-world.webp': webp})
    assert [row['path'] for row in reader(raw)['result']['maps']] == ['plates/00-world.webp']
    script = ("const api=require('./web/free-reader.js');const b=Buffer.from(process.argv[1],'base64');"
              "process.stdout.write(JSON.stringify(api.pngSize(new Uint8Array(b))));")
    sized = subprocess.run([node, '-e', script, base64.b64encode(webp).decode()], cwd=ROOT,
                           capture_output=True, text=True, check=True, timeout=15)
    assert json.loads(sized.stdout) == {'width': 321, 'height': 123}


def test_a_png_map_is_still_sized():
    # Telling WebP from PNG must not run a PNG's first byte (0x89) through
    # the strict UTF-8 decoder, which throws: a packet's Map.png would not open.
    from PIL import Image
    node = shutil.which('node')
    if not node: pytest.skip('Node is unavailable')
    buffer = io.BytesIO()
    Image.new('RGB', (77, 41), (20, 40, 60)).save(buffer, format='PNG')
    script = ("const api=require('./web/free-reader.js');const b=Buffer.from(process.argv[1],'base64');"
              "process.stdout.write(JSON.stringify(api.pngSize(new Uint8Array(b))));")
    sized = subprocess.run([node, '-e', script, base64.b64encode(buffer.getvalue()).decode()],
                           cwd=ROOT, capture_output=True, text=True, check=True, timeout=15)
    assert json.loads(sized.stdout) == {'width': 77, 'height': 41}


def test_standalone_bundle_has_hashed_script_and_no_external_dependency(tmp_path):
    data=build().decode()
    assert 'script-src \'sha256-' in data and 'src="free-reader.js"' not in data
    assert "connect-src 'none'" in data and "img-src blob:" in data
    assert 'fetch(' not in data and 'XMLHttpRequest' not in data and 'innerHTML' not in data
    assert 'addEventListener(\'DOMContentLoaded\'' in data
    assert 'use and share this unmodified standalone reader free of charge' in data


def test_reader_build_uses_minified_packed_assets(tmp_path,monkeypatch):
    from desktop.build.web_pack import build_pack
    from world.web_assets import WebAssets
    from world import free_reader
    web=tmp_path/'web';web.mkdir()
    for name in ('free-reader.html','free-reader.js'):
        shutil.copyfile(ROOT/'web'/name,web/name)
    pack=tmp_path/'web.pack';build_pack(web,pack)
    assets=WebAssets(str(tmp_path/'absent'),str(pack))
    monkeypatch.setattr(free_reader.WebAssets,'default',lambda:assets)
    bundled=free_reader.build().decode()
    assert 'src="free-reader.js"' not in bundled
    assert "script-src 'sha256-" in bundled
    assert 'CartoVox Reader' in bundled
