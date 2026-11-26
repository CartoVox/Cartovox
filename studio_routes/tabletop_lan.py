"""The player-only listener, open only while invited.

The studio server stays on loopback and keeps every authoring route behind
its session token and window key. Inviting players starts a second, separate
listener on this machine's local-network address (or loopback behind the
game master's explicit HTTPS reverse proxy) and an ephemeral port, which
knows nine paths under ``/t/<invitation token>/`` and nothing else: the
player page and its files, join, the table, its picture, a live stream and
one action route. What a player may do through that route is the game
master's grants (world/tabletop_invite.py GRANTS), checked there. Revoking the invitation, closing the table or quitting the
app closes the listener. world/tabletop_invite.py holds the table logic;
docs/online-tabletop.md the design and the security review.
"""
import base64
from collections import Counter
from collections.abc import Callable, Mapping
import contextvars
from http.cookies import CookieError, SimpleCookie
from functools import wraps
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import ipaddress
import json
import os
import re
import socket
import socketserver
import threading
import time
from typing import Any, ParamSpec, TypeVar
import urllib.parse

from world import tabletop, tabletop_invite as invite
from world.web_assets import WebAssets

HOST_ENV, PORT_ENV = 'CARTOVOX_TABLE_HOST', 'CARTOVOX_TABLE_PORT'
COOKIE = 'cvx_table'
ROUTE = re.compile(r'/t/([A-Za-z0-9_-]{32})/(.*)')
ASSETS = {'table-player.js': 'application/javascript; charset=utf-8',
          'tabletop-marks.js': 'application/javascript; charset=utf-8',
          'tabletop-ambience.js': 'application/javascript; charset=utf-8',
          'campaign-player.js': 'application/javascript; charset=utf-8',
          'campaign-player.css': 'text/css; charset=utf-8',
          'table-player.css': 'text/css; charset=utf-8',
          'styles.css': 'text/css; charset=utf-8',
          'design-system.css': 'text/css; charset=utf-8',
          'tabletop.css': 'text/css; charset=utf-8'}
FONT = re.compile(r'vendor/fonts/[A-Za-z0-9-]{1,60}\.(woff2|ttf)')
LANGUAGES = ('en', 'de', 'fr', 'es', 'pt', 'pl')
PAGE_POLICY = ("default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
               "img-src 'self' data: blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; "
               "frame-ancestors 'none'")
MAX_BODY = 4096
MAX_CONNECTIONS = 48
#: Open connections one local-network address may hold: a player's stream
#: and a page load's parallel requests, with room for a second tab.
PER_ADDRESS = 12
#: Seconds a connection may wait for its request line and headers, and then
#: for its body and the answer to be read.
HEADER_TIMEOUT, REQUEST_TIMEOUT = 5, 30
STREAM_BEAT = 15
#: (actions, seconds) one player may make: pings, notes and journey
#: proposals have their own, smaller allowances beside the dice and moves.
ACTION_LIMITS = {'ping': (6, 5), 'note': (6, 60), 'note-remove': (12, 60), 'journey': (3, 60),
                 'journey-cancel': (6, 60), 'act': (20, 10)}

_lock = threading.Lock()
_lifecycle = threading.RLock()
_current = None  # (Invitation, server) while players are invited
_assets = None
_P = ParamSpec('_P')
_R = TypeVar('_R')


def _serialized(function: Callable[_P, _R]) -> Callable[_P, _R]:
    @wraps(function)
    def guarded(*args: _P.args, **kwargs: _P.kwargs) -> _R:
        with _lifecycle:
            return function(*args, **kwargs)
    return guarded


def lan_address() -> str | None:
    """This machine's address on the local network, or None.

    Asking the operating system which interface would carry a datagram to a
    documentation address (192.0.2.1, TEST-NET-1) sends nothing: a UDP
    connect only chooses a route. A public internet address is refused, so
    an invitation can only ever open on a private or link-local network.
    """
    override = os.environ.get(HOST_ENV, '').strip()
    try:
        if override:
            address = ipaddress.ip_address(override)
        else:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect(('192.0.2.1', 9))
                address = ipaddress.ip_address(probe.getsockname()[0])
    except (OSError, ValueError):
        return None
    # Loopback serves only this computer; it is allowed when asked for, which
    # is how the tests and a same-machine trial run.
    if address.is_unspecified or address.is_multicast or address.is_global \
            or (address.is_loopback and not override):
        return None
    return str(address)


#: Tailscale's own resolver: a route to it shows this computer's address on
#: the tailnet. As with the local-network probe, nothing is sent.
TAILSCALE_PROBE = '100.100.100.100'
#: The shared address space (RFC 6598) Tailscale gives each device.
CGNAT = ipaddress.ip_network('100.64.0.0/10')


def vpn_address(value: object = None) -> str:
    """This computer's address on the game master's own VPN.

    Playing over the internet without a relay of ours: the game master and
    the players join one private network (Tailscale, ZeroTier, WireGuard)
    and the invitation listens on this computer's address there, which only
    that network can reach. Left empty, Tailscale's address is found;
    otherwise the game master types it. A public internet address, loopback
    and the local network's own wildcard are refused, as for the local network.
    """
    text = value.strip() if isinstance(value, str) else ''
    if not text:
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
                probe.connect((TAILSCALE_PROBE, 9))
                found = ipaddress.ip_address(probe.getsockname()[0])
        except (OSError, ValueError):
            found = None
        if found is None or found not in CGNAT:
            raise ValueError('CartoVox could not find Tailscale on this computer. Start Tailscale, or enter this computer\'s address on your VPN.')
        return str(found)
    try:
        address = ipaddress.ip_address(text.strip('[]'))
    except ValueError:
        raise ValueError('Enter this computer\'s address on your VPN, such as 100.101.102.103') from None
    if address.is_global or address.is_loopback or address.is_unspecified or address.is_multicast:
        raise ValueError('Enter this computer\'s private address on your VPN, not a public one')
    return str(address)


def _port():
    try:
        value = int(os.environ.get(PORT_ENV, '') or 0)
    except ValueError:
        return 0
    return value if 1024 <= value <= 65535 else 0


def current(scene: str | None = None) -> 'invite.Invitation | None':
    with _lock:
        entry = _current
    if entry is None or entry[0].closed or (scene and entry[0].scene != scene):
        return None
    if entry[0].expired():
        close(expected=entry[0])
        return None
    return entry[0]


@_serialized
def close(*, expected: 'invite.Invitation | None' = None) -> None:
    global _current
    with _lock:
        if expected is not None and (_current is None or _current[0] is not expected):
            return
        entry, _current = _current, None
    if entry is None:
        return
    invitation, server = entry
    invitation.close()
    # Proxy upstreams often use a fixed port. Finish their shutdown before
    # returning so the next invitation can reuse it immediately. GM commands
    # and the watchdog run outside the player listener's serving thread.
    def stop() -> None:
        server.shutdown()
        server.server_close()
    if server.secure:
        stop()
    else:
        threading.Thread(target=stop, name='cartovox-table-close', daemon=True).start()


def _watch(invitation):
    # Ends the invitation when the game master's desk stops asking after it:
    # a closed window, a different table or a lost connection.
    while not invitation.closed:
        time.sleep(5)
        if invitation.expired():
            with _lock:
                mine = _current is not None and _current[0] is invitation
            if mine:
                close(expected=invitation)
            else:
                invitation.close()


def public_origin(value: object) -> str:
    """One HTTPS root origin, supplied explicitly by the game master.

    No DNS lookup or proxy headers are trusted here. The external proxy must
    preserve this exact Host, and must run on this computer: its upstream is
    always loopback, never the Studio listener.
    """
    if not isinstance(value, str) or len(value) > 300 or any(c.isspace() for c in value):
        raise ValueError('Enter the HTTPS origin of your player-only reverse proxy')
    try:
        parts = urllib.parse.urlsplit(value)
        host, port = parts.hostname, parts.port
    except ValueError:
        raise ValueError('Enter the HTTPS origin of your player-only reverse proxy') from None
    if (parts.scheme != 'https' or not host or parts.username is not None or parts.password is not None
            or parts.path not in ('', '/') or parts.query or parts.fragment
            or parts.netloc.endswith(':') or not 1 <= (port or 443) <= 65535 or port == 0):
        raise ValueError('Use an HTTPS root origin without a path, credentials, query or fragment')
    labels = host.split('.')
    if (len(host) > 253 or len(labels) < 2 or host.endswith(('.localhost', '.local'))
            or any(not re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?', label) for label in labels)):
        raise ValueError('Use the public DNS name of your HTTPS player proxy')
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError('Use the public DNS name of your HTTPS player proxy')
    return 'https://' + host + (f':{port}' if port and port != 443 else '')


@_serialized
def _open(scene, document, floor, *, transport='lan', origin=None, address=None):
    if transport not in TRANSPORTS:
        raise ValueError('Choose local network, your VPN or HTTPS reverse proxy')
    origin = public_origin(origin) if transport == 'proxy' else None
    host = vpn_address(address) if transport == 'vpn' else None
    tabletop.read(scene, document, player=True, floor=floor)  # The table exists.
    return _listen(invite.Invitation(scene, document, floor), transport, origin, host)


TRANSPORTS = ('lan', 'vpn', 'proxy')


@_serialized
def _listen(invitation, transport, origin, host=None):
    global _current
    host = '127.0.0.1' if origin else host or lan_address()
    if host is None:
        raise ValueError('CartoVox could not find a local network on this computer. Connect to Wi-Fi or a wired network, then invite players again.')
    close()
    family = socket.AF_INET6 if ':' in host else socket.AF_INET
    try:
        server = TableServer((host, _port()), TableHandler, family, reuse_address=bool(origin))
    except OSError as error:
        if transport != 'vpn':
            raise
        raise ValueError(f'{host} is not an address of this computer. Check the address your VPN shows for it.') from error
    server.invitation = invitation
    port = server.server_address[1]
    authority = f'[{host}]:{port}' if family == socket.AF_INET6 else f'{host}:{port}'
    server.origin = origin or f'http://{authority}'
    server.authority = urllib.parse.urlsplit(server.origin).netloc
    server.secure = origin is not None
    invitation.transport = transport
    invitation.backend = f'http://{authority}' if origin else None
    invitation.url = f'{server.origin}/t/{invitation.token}/'
    with _lock:
        _current = (invitation, server)
    worker = threading.Thread(target=server.serve_forever, name='cartovox-table', daemon=True)
    try:
        worker.start()
        threading.Thread(target=_watch, args=(invitation,), name='cartovox-table-watch', daemon=True).start()
    except BaseException:
        invitation.close()
        if worker.is_alive():
            server.shutdown()
        server.server_close()
        with _lock:
            if _current is not None and _current[0] is invitation:
                _current = None
        raise
    return invitation


def status(scene: str) -> dict:
    invitation = current(scene)
    if invitation is None:
        return dict(open=False)
    invitation.touch_desk()
    return dict(open=True, url=invitation.url, transport=invitation.transport, backend=invitation.backend,
                qr=invitation_qr(invitation), document=invitation.document,
                floor=invitation.floor, moves=invitation.moves, players=invitation.roster(),
                pings=invitation.recent_pings(), **invitation.desk())


def _people(invitation: 'invite.Invitation', action: object, body: Mapping[str, Any]) -> bool:
    """The game master's say over who is at the table and what they may do."""
    if action == 'assign':
        invitation.assign(body.get('player'), body.get('token'))
    elif action == 'grants':
        invitation.set_grants(body.get('player'), body.get('grants'))
    elif action == 'kick':
        invitation.kick(body.get('player'))
    else:
        return False
    return True


def invitation_qr(invitation: 'invite.Invitation') -> list | None:
    if not hasattr(invitation, 'qr'):
        invitation.qr = invite.qr_rows(invitation.url)
    return invitation.qr


def command(scene: str, body: dict) -> dict:
    action = body.get('action')
    document = body.get('document', 'composition')
    floor = body.get('floor')
    if floor is not None and (type(floor) is not int or not -5 <= floor <= 10):
        raise ValueError('Choose a floor from -5 to 10')
    if action == 'open':
        _open(scene, document, floor, transport=body.get('transport', 'lan'), origin=body.get('origin'),
              address=body.get('address'))
        return status(scene)
    if action == 'close':
        prior = current(scene)
        if prior is not None:
            close(expected=prior)
        return dict(open=False)
    invitation = current(scene)
    if invitation is None:
        raise ValueError('Invite players first')
    invitation.touch_desk()
    if action == 'follow':
        tabletop.read(scene, document, player=True, floor=floor)
        invitation.follow(document, floor)
    elif _people(invitation, action, body):
        pass
    elif action == 'moves':
        invitation.set_moves(body.get('moves'))
    else:
        raise ValueError('Unknown invitation action')
    return status(scene)


def campaign_status(world_id: str, campaign_id: str) -> dict[str, Any]:
    from world.campaign_invite import scope
    return status(scope(world_id, campaign_id))


@_serialized
def campaign_command(world_id: str, world_dir: str,
                     body: Mapping[str, Any]) -> dict[str, Any]:
    from world.campaign_invite import Invitation, scope
    campaign_id = body.get('campaign')
    if not isinstance(campaign_id, str) or not campaign_id or len(campaign_id) > 100:
        raise ValueError('Choose a saved campaign first')
    target = scope(world_id, campaign_id)
    if body.get('action') == 'close':
        prior = current(target)
        if prior is not None and (not body.get('url') or body['url'] == prior.url):
            close(expected=prior)
        return dict(open=False)
    if body.get('action') != 'open':
        invitation = current(target)
        if invitation is None:
            raise ValueError('Invite players first')
        invitation.touch_desk()
        action = body.get('action')
        if action == 'journey':
            invitation.decide(body.get('proposal'), body.get('accept'))
        elif action == 'remove-note':
            invitation.remove_note(body.get('note'))
        elif not _people(invitation, action, body):
            raise ValueError('Unknown invitation action')
        return status(target)
    transport = body.get('transport', 'lan')
    if transport not in TRANSPORTS:
        raise ValueError('Choose local network, your VPN or HTTPS reverse proxy')
    origin = public_origin(body.get('origin')) if transport == 'proxy' else None
    host = vpn_address(body.get('address')) if transport == 'vpn' else None
    invitation = Invitation(os.path.dirname(world_dir), world_id, campaign_id)
    _listen(invitation, transport, origin, host)
    return status(target)


class TableServer(socketserver.ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    secure = False  # True behind the game master's HTTPS proxy.

    def __init__(self, address, handler, family, *, reuse_address=False):
        self.address_family = family
        self.allow_reuse_address = reuse_address
        self._held = Counter()  # Open connections per client address.
        self._held_lock = threading.Lock()
        super().__init__(address, handler)

    def server_bind(self) -> None:
        # HTTPServer.server_bind looks the address up in DNS; a local
        # network address can take seconds to answer, and nothing needs it.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def process_request(self, request: socket.socket, client_address: tuple) -> None:
        # A bounded number of players' connections, and on the local network
        # only a share of them from any one address, so one device holding
        # sockets open cannot crowd out the others. The rest are dropped
        # rather than queued behind streams that never end. Behind the proxy
        # every connection comes from 127.0.0.1, so only the total applies.
        address = client_address[0]
        with self._held_lock:
            if sum(self._held.values()) >= MAX_CONNECTIONS or (
                    not self.secure and self._held[address] >= PER_ADDRESS):
                self.shutdown_request(request)
                return
            self._held[address] += 1
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._release(address)
            raise

    def process_request_thread(self, request: socket.socket, client_address: tuple) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._release(client_address[0])

    def _release(self, address: str) -> None:
        with self._held_lock:
            self._held[address] -= 1
            if self._held[address] <= 0:
                del self._held[address]


def _web():
    global _assets
    if _assets is None:
        _assets = WebAssets.default()
    return _assets


class TableHandler(BaseHTTPRequestHandler):
    server_version = 'CartoVox-table'
    sys_version = ''
    timeout = HEADER_TIMEOUT

    def log_message(self, format: str, *args: object) -> None:
        pass

    def handle_one_request(self) -> None:
        # Each request in a context of its own, as on the studio's server:
        # the shared world's biomes (world/custom_biomes.py) end with it.
        contextvars.copy_context().run(super().handle_one_request)

    def parse_request(self) -> bool:
        # An idle socket gets the short wait; a request that has arrived
        # gets the longer one for its body and its answer.
        if not super().parse_request():
            return False
        self.connection.settimeout(REQUEST_TIMEOUT)
        return True

    # -- plumbing ---------------------------------------------------------
    def _send(self, status, body=b'', content_type='application/json; charset=utf-8', headers=None):
        try:
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            # The link carries the invitation; never hand it to another site.
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('X-Frame-Options', (headers or {}).get('X-Frame-Options', 'DENY'))
            self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
            for key, value in (headers or {}).items():
                if key == 'X-Frame-Options':
                    continue
                self.send_header(key, value)
            self.end_headers()
            if self.command != 'HEAD':
                self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def _json(self, value, status=200, headers=None):
        self._send(status, json.dumps(value, allow_nan=False).encode('utf-8'), headers=headers)

    def _refuse(self, message, status, code=None):
        self._json({'error': message, **({'code': code} if code else {})}, status)

    def _client(self):
        return self.client_address[0]

    def _same_origin(self, navigation=False):
        """Host names this listener; a browser says the page itself asked."""
        if self.headers.get_all('Host') != [self.server.authority]:
            return False
        if self.server.secure and len(self.headers.get_all('Origin', [])) > 1:
            return False
        site = (self.headers.get('Sec-Fetch-Site') or '').lower()
        if not navigation and site and site not in ('same-origin', 'none'):
            return False
        origin = self.headers.get('Origin')
        if origin and origin != self.server.origin and not (navigation and origin == 'null'):
            return False
        if self.server.secure and self.command == 'POST' and origin != self.server.origin:
            return False
        return True

    def _player_cookie(self):
        try:
            morsel = SimpleCookie(self.headers.get('Cookie', '') or '').get(COOKIE)
        except CookieError:
            return None
        return morsel.value if morsel is not None else None

    def _requester(self, invitation):
        """Whose allowance a request that holds the link draws on."""
        if not self.server.secure:
            return ('ip', self._client())
        # Behind the proxy every request comes from 127.0.0.1: a joined
        # player is told apart by their cookie, and everyone not yet joined
        # shares one allowance.
        player = self._player_cookie()
        return ('player', player) if player in invitation.players else ('guest',)

    def _route(self):
        """(invitation, rest) for a live invitation's own path, else None.

        The token is checked first, so a wrong guess is charged only to the
        miss limit and never uses up an invited player's allowance.
        """
        invitation = self.server.invitation
        match = ROUTE.fullmatch(urllib.parse.urlsplit(self.path).path)
        if not match or not invitation.token_matches(match[1]):
            # Count misses so guessing costs time as well as luck.
            if not invitation.limiter.allow(('miss', self._client()), 30, 60):
                self._refuse('Too many requests; wait a moment', 429)
            else:
                self._send(404, b'Not found', 'text/plain; charset=utf-8')
            return None
        if not invitation.limiter.allow(self._requester(invitation), 600, 60):
            self._refuse('Too many requests; wait a moment', 429)
            return None
        if invitation.closed or invitation.expired():
            self._refuse('The game master closed this table', 410)
            return None
        return invitation, match[2]

    # -- verbs ------------------------------------------------------------
    def do_OPTIONS(self) -> None:
        # No cross-origin access, so no preflight is ever granted.
        self._send(403, b'', 'text/plain; charset=utf-8')

    do_PUT = do_DELETE = do_PATCH = do_OPTIONS

    def do_GET(self) -> None:
        routed = self._route()
        if routed is None:
            return
        invitation, rest = routed
        if not self._same_origin(navigation=rest == ''):
            return self._refuse('This request did not come from the player page', 403)
        try:
            if rest == '':
                return self._page()
            if rest in ASSETS or FONT.fullmatch(rest):
                return self._asset(rest)
            if rest == 'locale.json':
                return self._locale()
            player = self._player_cookie()
            if rest == 'state':
                return self._json(invitation.view(player))
            if getattr(invitation, 'kind', '') == 'campaign':
                if rest == 'events':
                    return self._events(invitation, player)
                if rest == 'handout':
                    invitation.player(player)
                    _, page = invitation.snapshot()
                    scripts = re.findall(rb'<script(?:\s[^>]*)?>(.*?)</script>', page, re.S)
                    hashes = ' '.join("'sha256-" + base64.b64encode(hashlib.sha256(s).digest()).decode() + "'" for s in scripts)
                    policy = ("sandbox allow-scripts; default-src 'none'; img-src data:; style-src 'unsafe-inline'; "
                              f"script-src {hashes}; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'self'")
                    return self._send(200, page, 'text/html; charset=utf-8',
                        {'Content-Security-Policy': policy, 'X-Frame-Options': 'SAMEORIGIN'})
                return self._send(404, b'Not found', 'text/plain; charset=utf-8')
            if rest == 'map.png':
                return self._picture(invitation, player)
            if rest == 'hold.png':
                invitation.player(player)
                held = tabletop.hold_picture(invitation.scene, invitation.document, invitation.floor)
                if held is None:
                    return self._send(404, b'Not found', 'text/plain; charset=utf-8')
                return self._send(200, held[0], held[1])
            if rest == 'events':
                return self._events(invitation, player)
        except invite.Refused as error:
            return self._refuse(str(error), error.status, error.code)
        except (ValueError, KeyError, TypeError, OSError) as error:
            return self._refuse(str(error), 400)
        self._send(404, b'Not found', 'text/plain; charset=utf-8')

    def do_POST(self) -> None:
        routed = self._route()
        if routed is None:
            return
        invitation, rest = routed
        if not self._same_origin() or self.headers.get('Content-Type', '').split(';')[0].strip() != 'application/json':
            return self._refuse('This request did not come from the player page', 403)
        try:
            length = int(self.headers.get('Content-Length', '0'))
        except ValueError:
            return self._refuse('Content-Length must be a number', 400)
        if not 0 < length <= MAX_BODY:
            return self._refuse('Request is too large', 413)
        try:
            body = json.loads(self.rfile.read(length).decode('utf-8'))
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._refuse('Request body is not valid JSON', 400)
        try:
            if rest == 'join':
                # Behind the proxy all joins share one address, so the limit
                # is the invitation's and leaves room for a full table.
                key, limit = ((('join',), 2 * invite.MAX_PLAYERS) if self.server.secure
                              else (('join', self._client()), 10))
                if not invitation.limiter.allow(key, limit, 60):
                    return self._refuse('Too many requests; wait a moment', 429)
                # On the local network a removed player's device is known by
                # its address too; behind the proxy every player shares one.
                player = invitation.join(body, self._player_cookie(), None if self.server.secure else self._client())
                cookie = f'{COOKIE}={player}; Path=/t/{invitation.token}/; HttpOnly; SameSite=Strict'
                if self.server.secure:
                    cookie += '; Secure'
                return self._json({'ok': True}, headers={'Set-Cookie': cookie})
            if rest == 'act':
                player = self._player_cookie()
                invitation.player(player)
                kind = body.get('action') if body.get('action') in ACTION_LIMITS else 'act'
                if not invitation.limiter.allow(('act', player, kind), *ACTION_LIMITS[kind]):
                    return self._refuse('Too many requests; wait a moment', 429)
                return self._json(invitation.act(player, body))
        except invite.Refused as error:
            return self._refuse(str(error), error.status, error.code)
        except tabletop_errors() as error:
            return self._refuse(str(error), 409)
        except (ValueError, KeyError, TypeError, OSError) as error:
            return self._refuse(str(error), 400)
        self._send(404, b'Not found', 'text/plain; charset=utf-8')

    # -- responses --------------------------------------------------------
    def _page(self):
        campaign = getattr(self.server.invitation, 'kind', '') == 'campaign'
        asset = _web().read('campaign-player.html' if campaign else 'table-player.html')
        if asset is None:
            return self._send(404, b'Not found', 'text/plain; charset=utf-8')
        # The first-paint theme bootstrap is the page's one inline script;
        # the policy allows exactly that text, by its hash, and nothing else.
        source = asset[0].decode('utf-8')
        start = source.index('>', source.index('<script data-atlas-theme-bootstrap>')) + 1
        inline = source[start:source.index('</script>', start)]
        digest = base64.b64encode(hashlib.sha256(inline.encode('utf-8')).digest()).decode()
        policy = PAGE_POLICY.replace("script-src 'self'", f"script-src 'self' 'sha256-{digest}'")
        if campaign:
            policy += "; frame-src 'self'"
        self._send(200, asset[0], 'text/html; charset=utf-8', {'Content-Security-Policy': policy})

    def _asset(self, name):
        asset = _web().read(name)
        if asset is None:
            return self._send(404, b'Not found', 'text/plain; charset=utf-8')
        kind = ASSETS.get(name) or ('font/woff2' if name.endswith('.woff2') else 'font/ttf')
        self._send(200, asset[0], kind)

    def _locale(self):
        wanted = [part.split(';')[0].strip().lower()[:2] for part in self.headers.get('Accept-Language', '').split(',')]
        language = next((code for code in wanted if code in LANGUAGES), 'en')
        asset = _web().read(f'locales/{language}.json')
        if asset is None:
            return self._json({'locale': 'en', 'messages': {}})
        self._send(200, asset[0])

    def _picture(self, invitation, player):
        invitation.player(player)
        table = invitation.table()
        if table['display']['hold']:
            # A held screen hides the table, the picture too.
            return self._refuse('The game master is holding the screen', 409)
        steps = invite.fog_steps(table)
        key = invite.picture_key(table)
        with invitation.render_lock:
            if invitation.picture[0] != key:
                if invitation.base[0] != table['render_key']:
                    from .scenes import tabletop_picture
                    from .parsers import BinaryResponse
                    response = tabletop_picture(invitation.scene, invitation.document, table['floor'])
                    if not isinstance(response, BinaryResponse):
                        return self._refuse('The map could not be drawn', 503)
                    invitation.base = (table['render_key'], response.body)
                invitation.picture = (key, invite.bake(invitation.base[1], steps, table))
            body = invitation.picture[1]
        self._send(200, body, 'image/png')

    def _events(self, invitation, player):
        """Server-sent events: the player's view whenever the table changes."""
        invitation.player(player)
        stream = object()
        with invitation.lock:
            invitation.streams[player] = stream  # A newer stream replaces this one.
        try:
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream; charset=utf-8')
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Accel-Buffering', 'no')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.end_headers()
            last, beat = None, time.monotonic()
            while True:
                with tabletop.CHANGED:
                    seen = tabletop.changes
                if invitation.closed or invitation.expired() or invitation.streams.get(player) is not stream:
                    self.wfile.write(b'event: closed\ndata: {}\n\n')
                    return
                try:
                    payload = json.dumps(invitation.view(player), allow_nan=False)
                except invite.Refused:
                    self.wfile.write(b'event: closed\ndata: {}\n\n')
                    return
                except (ValueError, KeyError, TypeError, OSError) as error:
                    payload = json.dumps({'error': str(error)})
                if payload != last:
                    self.wfile.write(b'data: ' + payload.encode('utf-8') + b'\n\n')
                    last, beat = payload, time.monotonic()
                elif time.monotonic() - beat >= STREAM_BEAT:
                    self.wfile.write(b': still here\n\n')
                    beat = time.monotonic()
                with tabletop.CHANGED:
                    tabletop.CHANGED.wait_for(lambda: tabletop.changes != seen, timeout=STREAM_BEAT)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, socket.timeout, OSError):
            return
        finally:
            with invitation.lock:
                if invitation.streams.get(player) is stream:
                    del invitation.streams[player]


def tabletop_errors() -> tuple:
    from world.map_documents import DocumentConflict
    from world.document_lock import DocumentBusy
    return (DocumentConflict, DocumentBusy)
