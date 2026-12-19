"""Real HTTP transport checks for source/packed assets and buffered JSON."""
import gzip
import http.client
import json
import threading

import pytest

import studio
from desktop.build.web_pack import build_pack
from studio_routes.transport import cached_gzip, encoding_preferences
from world.web_assets import WebAssets


@pytest.fixture(params=['source', 'packed'])
def transport_server(request, monkeypatch, tmp_path):
    web = tmp_path / 'web'
    web.mkdir()
    (web / 'app.js').write_bytes(b'const message = "textual static asset";\n' * 400)
    (web / 'styles.css').write_bytes(b'.card { color: red; padding: 4px; }\n' * 400)
    (web / 'image.png').write_bytes(b'PNG fixture' * 400)
    (web / 'image.svg').write_bytes(b'<svg><!-- media fixture --></svg>' * 400)
    pack = None
    if request.param == 'packed':
        pack = str(tmp_path / 'web.pack')
        build_pack(web, pack)
    assets = WebAssets(str(web), pack)
    monkeypatch.setattr(studio, 'WEB_ASSETS', assets)
    monkeypatch.delenv(studio.WINDOW_KEY_ENV, raising=False)
    # These checks are of the encoding itself: a loopback client is answered
    # without it unless asked (test_loopback_answers_are_not_compressed).
    monkeypatch.setattr(studio, 'GZIP_ON_LOOPBACK', not request.node.name.startswith('test_loopback'))
    original = studio.StudioHandler._dispatch_get

    def dispatch(handler):
        if handler.path == '/api/compression-fixture':
            return handler._send_json({'text': 'international 世界 ' * 500}, body_etag=True)
        if handler.path == '/small-fixture':
            return handler._send_bytes(b'small', 'text/plain')
        if handler.path == '/incompressible-fixture':
            # Deterministic bytes with little redundancy exercise the savings gate.
            import random
            return handler._send_bytes(random.Random(7).randbytes(4096), 'text/plain')
        if handler.path == '/api/non-finite-fixture':
            return handler._send_json({'rows': [1.5, float('nan'), (2, float('inf'))],
                                       'nested': {'low': float('-inf'), 'ok': 3}})
        if handler.path == '/api/error-fixture':
            return handler._send_json({'error': 'bounded diagnostic ' * 400}, 400)
        if handler.path == '/csp-fixture':
            return handler._send_bytes(b'html ' * 600, 'text/html', extra_headers={
                'Content-Security-Policy': 'sandbox', 'Vary': 'Origin'})
        if handler.path == '/range-fixture':
            return handler._send_bytes(b'partial ' * 600, 'text/plain', 206,
                                       extra_headers={'Content-Range': 'bytes 0-4799/5000'})
        if handler.path == '/file-fixture':
            return handler._send_file(str(web / 'styles.css'), download_name='styles.css', sandboxed=True)
        return original(handler)

    monkeypatch.setattr(studio.StudioHandler, '_dispatch_get', dispatch)
    instance, port = studio.create_server(0, '127.0.0.1')
    thread = threading.Thread(target=instance.serve_forever, daemon=True)
    thread.start()
    yield port, assets
    instance.shutdown()
    instance.server_close()
    thread.join(timeout=5)


def get(server, path, headers=None, method='GET'):
    connection = http.client.HTTPConnection('127.0.0.1', server[0], timeout=10)
    connection.request(method, path, headers=headers or {})
    response = connection.getresponse()
    body = response.read()
    connection.close()
    return response, body


@pytest.mark.parametrize('path', ['/app.js', '/styles.css', '/api/compression-fixture'])
def test_identity_and_gzip_have_exact_lengths_and_revalidate(transport_server, path):
    identity, decoded = get(transport_server, path)
    compressed, wire = get(transport_server, path, {'Accept-Encoding': 'gzip'})
    assert identity.status == compressed.status == 200
    assert identity.getheader('Content-Encoding') is None
    assert compressed.getheader('Content-Encoding') == 'gzip'
    assert gzip.decompress(wire) == decoded
    assert int(identity.getheader('Content-Length')) == len(decoded)
    assert int(compressed.getheader('Content-Length')) == len(wire) < len(decoded)
    assert identity.getheader('Vary') == compressed.getheader('Vary') == 'Accept-Encoding'
    assert compressed.getheader('ETag') == 'W/' + identity.getheader('ETag')
    for accepts, validator in [('gzip', compressed.getheader('ETag')), ('identity', compressed.getheader('ETag'))]:
        response, body = get(transport_server, path, {'Accept-Encoding': accepts, 'If-None-Match': validator})
        assert response.status == 304 and body == b''
        assert response.getheader('Vary') == 'Accept-Encoding'
    if path.endswith('.js'):
        assert decoded == transport_server[1].read('app.js')[0]
    if path.startswith('/api/'):
        assert json.loads(decoded)['text'].startswith('international 世界')


def test_a_non_finite_number_is_sent_as_null(transport_server):
    # The common answer is written as it is; one holding NaN or an infinity
    # is copied with them as null, so JSON.parse never meets a bare NaN.
    response, body = get(transport_server, '/api/non-finite-fixture')
    assert response.status == 200
    assert json.loads(body) == {'rows': [1.5, None, [2, None]],
                                'nested': {'low': None, 'ok': 3}}
    assert b'NaN' not in body and b'Infinity' not in body


@pytest.mark.parametrize('accepts, expected', [
    ('gzip;q=0', None), ('br', None), ('*;q=0, gzip;q=1', 'gzip'),
    ('gzip;q=0, *;q=1', None), ('gzip;q=bogus', None),
    ('gzip;q=.2, identity;q=1', None), ('GZIP; q=1', 'gzip'),
])
def test_encoding_negotiation_on_wire(transport_server, accepts, expected):
    response, _ = get(transport_server, '/app.js', {'Accept-Encoding': accepts})
    assert response.status == 200
    assert response.getheader('Content-Encoding') == expected


def test_explicit_encoding_exclusions_return_406(transport_server):
    response, _ = get(transport_server, '/app.js', {'Accept-Encoding': 'gzip;q=0, identity;q=0'})
    assert response.status == 406


@pytest.mark.parametrize('path, headers', [
    ('/image.png', {}), ('/image.svg', {}), ('/file-fixture', {}), ('/range-fixture', {}),
    ('/styles.css', {'Range': 'bytes=0-3'}),
])
def test_media_files_and_ranges_keep_identity(transport_server, path, headers):
    response, wire = get(transport_server, path, {'Accept-Encoding': 'gzip', **headers})
    assert response.getheader('Content-Encoding') is None
    assert int(response.getheader('Content-Length')) == len(wire)
    if path == '/file-fixture':
        assert response.getheader('Content-Security-Policy') == 'sandbox'
        assert response.getheader('Content-Disposition')


def test_csp_vary_and_json_error_survive_compression(transport_server):
    response, wire = get(transport_server, '/csp-fixture', {'Accept-Encoding': 'gzip'})
    assert response.getheader('Content-Security-Policy') == 'sandbox'
    assert response.getheader('Vary') == 'Origin, Accept-Encoding'
    assert gzip.decompress(wire) == b'html ' * 600
    response, wire = get(transport_server, '/api/error-fixture', {'Accept-Encoding': 'gzip'})
    assert response.status == 400
    assert json.loads(gzip.decompress(wire))['error'].startswith('bounded diagnostic')
    response, _ = get(transport_server, '/app.js', {'Accept-Encoding': 'gzip'}, method='HEAD')
    assert response.status == 501  # HEAD remains explicitly unsupported.


def test_static_compression_reuses_bounded_cache(transport_server):
    cached_gzip.cache_clear()
    get(transport_server, '/app.js', {'Accept-Encoding': 'gzip'})
    first = cached_gzip.cache_info()
    get(transport_server, '/app.js', {'Accept-Encoding': 'gzip'})
    second = cached_gzip.cache_info()
    assert first.misses == 1 and second.hits == 1 and second.maxsize == 32


@pytest.mark.parametrize('header', ['gzip;q=NaN', 'gzip;q=inf', 'gzip;q=2', 'gzip;q=-1'])
def test_invalid_quality_does_not_enable_gzip(header):
    assert encoding_preferences(header)[0] is False


@pytest.mark.parametrize('path', ['/small-fixture', '/incompressible-fixture'])
def test_identity_is_used_when_compression_would_not_help(transport_server, path):
    response, body = get(transport_server, path, {'Accept-Encoding': 'gzip'})
    assert response.status == 200
    assert response.getheader('Content-Encoding') is None
    assert int(response.getheader('Content-Length')) == len(body)
    assert response.getheader('Vary') == 'Accept-Encoding'


def test_body_cache_does_not_reuse_old_asset_bytes():
    cached_gzip.cache_clear()
    old = b'old static asset ' * 200
    new = b'new static asset ' * 200
    assert gzip.decompress(cached_gzip(old)) == old
    assert gzip.decompress(cached_gzip(new)) == new
    assert cached_gzip.cache_info().misses == 2


def test_loopback_answers_are_not_compressed_unless_identity_is_refused(transport_server):
    plain, body = get(transport_server, '/app.js', {'Accept-Encoding': 'gzip'})
    assert plain.status == 200 and plain.getheader('Content-Encoding') is None
    assert int(plain.getheader('Content-Length')) == len(body)
    refused, wire = get(transport_server, '/app.js', {'Accept-Encoding': 'gzip, identity;q=0'})
    assert refused.getheader('Content-Encoding') == 'gzip'
    assert gzip.decompress(wire) == body


def test_one_connection_carries_many_requests(transport_server):
    connection = http.client.HTTPConnection('127.0.0.1', transport_server[0], timeout=10)
    try:
        for path in ['/app.js', '/styles.css', '/api/compression-fixture', '/image.png',
                     '/file-fixture', '/small-fixture']:
            connection.request('GET', path, headers={'Accept-Encoding': 'gzip'})
            response = connection.getresponse()
            body = response.read()
            assert response.status == 200, path
            assert response.version == 11 and not response.will_close, path
            assert int(response.getheader('Content-Length')) == len(body), path
        # A revalidation answers 304 with no body and keeps the connection.
        connection.request('GET', '/app.js')
        first = connection.getresponse()
        first.read()
        connection.request('GET', '/app.js', headers={'If-None-Match': first.getheader('ETag')})
        again = connection.getresponse()
        assert again.status == 304 and again.read() == b'' and not again.will_close
        # A missing file is a closing error.
        connection.request('GET', '/missing-file.js')
        missing = connection.getresponse()
        missing.read()
        assert missing.status == 404 and missing.will_close
    finally:
        connection.close()


def test_a_request_with_a_body_closes_after_its_answer(transport_server):
    connection = http.client.HTTPConnection('127.0.0.1', transport_server[0], timeout=10)
    try:
        # Refused before its body is read: the body must not be read as a request.
        connection.request('POST', '/api/worlds/none/rename', body=b'{"name": "x"}' * 50,
                           headers={'Content-Type': 'application/json'})
        response = connection.getresponse()
        response.read()
        assert response.will_close
        assert response.getheader('Connection', '').lower() == 'close'
    finally:
        connection.close()
