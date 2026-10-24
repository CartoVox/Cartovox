"""Wire-level checks for download headers and desktop API credentials."""
import http.client
import threading
import unicodedata

import pytest

import studio


@pytest.fixture
def server(monkeypatch, tmp_path):
    monkeypatch.setenv(studio.WINDOW_KEY_ENV, "launch-secret")
    payload = tmp_path / "payload.txt"
    payload.write_bytes(b"download bytes")
    original = studio.StudioHandler._dispatch_get

    def dispatch(handler):
        if handler.path.startswith('/download?'):
            name = studio.urllib.parse.parse_qs(
                studio.urllib.parse.urlparse(handler.path).query)['name'][0]
            return handler._send_file(str(payload), download_name=name)
        return original(handler)

    monkeypatch.setattr(studio.StudioHandler, '_dispatch_get', dispatch)
    instance, port = studio.create_server(0, '127.0.0.1')
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    yield instance, port
    instance.shutdown()
    instance.server_close()
    thread.join(timeout=5)


def request(server, path, *, method='GET', headers=None):
    _, port = server
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response, body


@pytest.mark.parametrize('name', [
    'report.txt\r\nX-Injected: yes', 'report.txt\nX-Injected: yes',
    '../report".txt', 'folder\\report.txt', '\x00\x01\x7f', '世界.txt',
])
def test_download_filename_cannot_add_response_headers(server, name):
    response, body = request(server, '/download?name=' + studio.urllib.parse.quote(name))
    assert response.status == 200
    assert body == b'download bytes'
    assert response.getheader('X-Injected') is None
    disposition = response.getheader('Content-Disposition')
    assert disposition.startswith('attachment; filename="')
    fallback, extended = disposition.split('; filename*=', 1)
    filename = fallback.removeprefix('attachment; filename="')[:-1]
    assert extended.startswith("UTF-8''")
    decoded = studio.urllib.parse.unquote(extended.removeprefix("UTF-8''"))
    assert all(unicodedata.category(char) not in {'Cc', 'Cf', 'Cs'} for char in decoded)
    assert filename
    assert all(32 <= ord(char) < 127 and char not in '"\\' for char in filename)
    assert '/' not in filename


@pytest.mark.parametrize('path', ['/api/worlds', '/api/worlds/missing/export/project_backup', '/api/storage', '/api/app-info'])
def test_application_reads_require_window_credential(server, path, monkeypatch):
    def unexpected_folder_access(*args, **kwargs):
        raise AssertionError("Denied request accessed the world library")

    monkeypatch.setattr(studio.StudioHandler, "_resolve_world_dir", unexpected_folder_access)
    response, _ = request(server, path)
    assert response.status == 403
    response, _ = request(server, path, headers={studio.WINDOW_HEADER: 'wrong'})
    assert response.status == 403


def test_native_probes_launch_cookie_and_authenticated_reads(server):
    for path in studio.WINDOW_PUBLIC_GET_PATHS:
        response, _ = request(server, path)
        assert response.status == 200
    response, _ = request(server, '/?cvx-launch=launch-secret')
    assert response.status == 302
    cookie = response.getheader('Set-Cookie').split(';', 1)[0]
    for headers in [{'Cookie': cookie}, {studio.WINDOW_HEADER: 'launch-secret'}]:
        response, _ = request(server, '/api/app-info', headers=headers)
        assert response.status == 200
    response, _ = request(server, '/api/health', headers={'Origin': 'https://example.com'})
    assert response.status == 403


@pytest.mark.parametrize('method', ['POST', 'PATCH', 'DELETE'])
def test_window_key_is_additional_to_mutation_token(server, method):
    instance, _ = server
    for headers in [
        {studio.SESSION_HEADER: instance.atlas_session_token},
        {studio.WINDOW_HEADER: 'launch-secret'},
        {studio.SESSION_HEADER: instance.atlas_session_token,
         studio.WINDOW_HEADER: 'launch-secret', 'Origin': 'https://example.com'},
    ]:
        response, _ = request(server, '/api/no-such-action', method=method, headers=headers)
        assert response.status == 403
    response, _ = request(server, '/api/no-such-action', method=method, headers={
        studio.SESSION_HEADER: instance.atlas_session_token,
        studio.WINDOW_HEADER: 'launch-secret',
    })
    assert response.status != 403


def test_download_preserves_international_name_after_removing_controls(server):
    name = 'folder\\世界-café-章\r\n\x00\x1f\x7f\x85\u202e.txt'
    response, body = request(server, '/download?name=' + studio.urllib.parse.quote(name))
    assert response.status == 200
    assert body == b'download bytes'
    disposition = response.getheader('Content-Disposition')
    fallback, extended = disposition.split('; filename*=', 1)
    assert fallback == 'attachment; filename="-caf-.txt"'
    assert studio.urllib.parse.unquote(extended.removeprefix("UTF-8''")) == '世界-café-章.txt'
    assert '%0A' not in extended and '%0D' not in extended
