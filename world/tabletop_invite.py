"""Players at the table from their own devices: one invitation, in memory.

The game master opens an invitation for one table (scene, map and floor). A
player who holds its link joins with a name and a colour and then reads the
table through `view`, which wraps the very projection the local player window
reads (`tabletop.read(..., player=True)`), so the online view can never show
more. What a player may do goes through `act`, under the game master's
grants (`GRANTS`, for everyone or for one player): roll dice (shared or for
the game master alone), move their own token, pin notes, propose a journey
(campaign maps) and read their own sheet. Pinging the map is always allowed.
Every action is checked against the grants and the same projection (the fog
included) before any save, runs in the order it arrived, and is written to
the recap. Nothing here is written to disk except through `tabletop.save`,
and nothing survives the process: the invitation ends with the app.

The network side (the separate listener on the local network) lives in
studio_routes/tabletop_lan.py; docs/online-tabletop.md has the design and
the security review.
"""
from collections import defaultdict, deque
import hashlib
import hmac
import io
import json
import re
import secrets
import threading
import time

from . import tabletop
from .map_documents import DocumentConflict

MAX_PLAYERS = 12
#: How long the game master's desk may go quiet before the invitation ends.
DESK_TIMEOUT = 45
PING_SECONDS = 6
MOVES = ('never', 'turn', 'any')
NAME = re.compile(r'[^\x00-\x1f\x7f]{1,40}')
COLOR = re.compile(r'#[0-9a-fA-F]{6}')
PLAYER_ID = re.compile(r'[0-9a-f]{32}')
FOG = (11, 12, 15)  # web/scene-fog-paint.js FOG, the local player window's fog
#: What the game master may let players do: move their own token, pin notes
#: (and pins) on the map, roll dice, propose a journey, read their own sheet.
GRANTS = ('move', 'mark', 'roll', 'journey', 'sheet')
#: Notes one player may keep pinned at a time.
MAX_PLAYER_NOTES = 10
#: What players did, kept for the game master's invitation panel.
MAX_ACTIVITY = 40
#: A player's own rolls for the game master only, kept for their own screen.
MAX_PRIVATE_ROLLS = 6
#: How close a token must still be to where the player saw it (percent of
#: the map) for their move to stand; farther, the game master moved it.
SAME_PLACE = 0.5


class Refused(ValueError):
    """A player request the table refuses, with an HTTP status."""

    def __init__(self, message, status=400, code=None):
        super().__init__(message)
        self.status = status
        # A word the player page can act on whatever language it reads in.
        self.code = code


class Limiter:
    """Sliding-window counts per key: `allow` is False once a key is over."""

    def __init__(self):
        self._hits = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, key, limit, window):
        now = time.monotonic()
        with self._lock:
            hits = self._hits[key]
            while hits and hits[0] <= now - window:
                hits.popleft()
            if len(hits) >= limit:
                return False
            hits.append(now)
            if len(self._hits) > 4096:  # Forget idle keys rather than grow.
                for stale in [k for k, v in self._hits.items() if not v]:
                    del self._hits[stale]
            return True


def fog_steps(table):
    """The fog the players' picture shows: web/tabletop.js `fogSteps`."""
    if table['state']['visibility'] == 'party':
        return [dict(op='reveal', points=points) for points in table['vision'] if len(points) >= 3]
    return table['state']['fog']


def picture_key(table):
    """What the players' picture is drawn from: the map, its fog, and the
    areas and pen strokes drawn under the fog."""
    state = table['state']
    return json.dumps([table['render_key'], fog_steps(table), state['templates'], state['drawings']], sort_keys=True)


def _marks(picture, table):
    """The placed areas and the pen strokes, drawn on the map as the local
    player window draws them (web/tabletop.js drawTemplates, drawDrawings)."""
    from PIL import Image, ImageDraw, ImageFont
    width, height = picture.size
    state = table['state']
    layer = Image.new('RGBA', picture.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    cell = width / max(1, table['grid']['columns'])
    outline = max(2, round(width / 400))
    for row in state['templates']:
        shape = tabletop._area_outline(row, width, height, cell)
        if not shape:
            continue
        colour = tuple(int(row['color'][i:i + 2], 16) for i in (1, 3, 5))
        style = dict(fill=colour + (64,), outline=colour + (255,), width=outline)
        if shape['type'] == 'circle':
            r = shape['radius']
            draw.ellipse([shape['x'] - r, shape['y'] - r, shape['x'] + r, shape['y'] + r], **style)
        elif shape['type'] == 'rectangle':
            draw.rectangle([shape['x'], shape['y'], shape['x'] + shape['width'], shape['y'] + shape['height']], **style)
        else:
            flat = shape['points']
            draw.polygon(list(zip(flat[::2], flat[1::2])), **style)
        if row['label']:
            # Written in the middle: a circle's centre, a square's middle,
            # halfway along a cone or a line (web/tabletop.js areaMiddle).
            if shape['type'] == 'circle':
                middle = (shape['x'], shape['y'])
            elif shape['type'] == 'rectangle':
                middle = (shape['x'] + shape['width'] / 2, shape['y'] + shape['height'] / 2)
            else:
                middle = ((row['x'] + row['to_x']) / 200 * width, (row['y'] + row['to_y']) / 200 * height)
            size = max(14, round(cell / 1.8))
            try:
                font = ImageFont.load_default(size)
            except TypeError:  # an older Pillow has one size only
                font = ImageFont.load_default()
            draw.text(middle, row['label'], font=font, anchor='mm', fill=(255, 255, 255, 255),
                      stroke_width=max(2, size // 6), stroke_fill=(16, 20, 29, 255))
    for row in state['drawings']:
        colour = tuple(int(row['color'][i:i + 2], 16) for i in (1, 3, 5)) + (255,)
        pen = max(1, round(row['width'] * width / 400))
        points = [(x / 100 * width, y / 100 * height) for x, y in row['points']]
        if len(points) > 1:
            draw.line(points, fill=colour, width=pen, joint='curve')
        for x, y in (points[0], points[-1]):
            # Round ends, as the desk's pen draws them.
            draw.ellipse([x - pen / 2, y - pen / 2, x + pen / 2, y + pen / 2], fill=colour)
    return Image.alpha_composite(picture.convert('RGBA'), layer).convert('RGB')


def with_marks(png, table):
    """A picture with the table's placed areas and pen strokes drawn on it,
    as the player window draws them, with no fog: for an export that bakes
    the table's drawings into its map picture."""
    from PIL import Image
    with Image.open(io.BytesIO(png)) as source:
        picture = _marks(source.convert('RGB'), table)
    out = io.BytesIO()
    picture.save(out, 'PNG', optimize=False, compress_level=6)
    return out.getvalue()


def bake(png, steps, table=None):
    """Paint the opaque player fog into the picture itself.

    The local player window paints fog on a canvas over the full map, which is
    fine on the game master's own screen. A player's own device could lift
    that canvas, so the online picture carries the fog in its pixels. With
    ``table`` (the players' projection), its areas and pen strokes are drawn
    under that fog, so the players see them only where they have explored.
    """
    from PIL import Image, ImageDraw
    with Image.open(io.BytesIO(png)) as source:
        picture = source.convert('RGB')
    if table is not None:
        picture = _marks(picture, table)
    width, height = picture.size
    mask = Image.new('L', picture.size, 255)
    draw = ImageDraw.Draw(mask)
    for step in steps:
        points = [(x / 100 * width, y / 100 * height) for x, y in step['points']]
        if len(points) >= 3:
            draw.polygon(points, fill=0 if step['op'] == 'reveal' else 255)
    picture = Image.composite(Image.new('RGB', picture.size, FOG), picture, mask)
    out = io.BytesIO()
    picture.save(out, 'PNG', optimize=False, compress_level=6)
    return out.getvalue()


def qr_rows(text):
    """The link as QR modules ('1' dark), or None when no encoder is present."""
    try:
        import cv2
        matrix = cv2.QRCodeEncoder.create().encode(text)
    except Exception:  # The link still works; the code is a convenience.
        return None
    return [''.join('1' if value < 128 else '0' for value in row) for row in matrix]


def grant_list(value):
    """A set of grants as the game master sends it: known names, no repeats."""
    if not isinstance(value, list) or any(item not in GRANTS for item in value):
        raise ValueError('Choose what players may do')
    return set(value)


class Invitation:
    #: What everyone at a scene table may do until the game master says
    #: otherwise: roll and move their own token, as before grants.
    DEFAULT_GRANTS = ('move', 'roll')

    def __init__(self, scene, document='composition', floor=None):
        self.token = secrets.token_urlsafe(24)  # 192 random bits.
        self.scene, self.document, self.floor = scene, document, floor
        self.players = {}
        self.pings = []
        self.moves = 'turn'
        self.grants = set(self.DEFAULT_GRANTS)
        # Players the game master removed: their own device's key, and on
        # the local network its address, may not join again.
        self.revoked, self.blocked = set(), set()
        self.activity = deque(maxlen=MAX_ACTIVITY)
        self.closed = False
        self.desk_seen = time.monotonic()
        self.limiter = Limiter()
        self.lock = threading.RLock()
        # One player action at a time, in the order they arrive.
        self.act_lock = threading.Lock()
        self.streams = {}
        self.picture = (None, None)  # (picture key, PNG bytes)
        self.base = (None, None)  # (render key, unbaked PNG bytes)
        self.render_lock = threading.Lock()
        self.url = ''

    # -- the game master's side ------------------------------------------
    def token_matches(self, supplied):
        return isinstance(supplied, str) and hmac.compare_digest(supplied.encode(), self.token.encode())

    def touch_desk(self):
        self.desk_seen = time.monotonic()

    def expired(self):
        return time.monotonic() - self.desk_seen > DESK_TIMEOUT

    def follow(self, document, floor):
        with self.lock:
            self.document, self.floor = document, floor
        tabletop.notify()

    def shared_tokens(self):
        """The tokens the game master may give a player: those shared with players."""
        gm = tabletop.read(self.scene, self.document, floor=self.floor)
        return {t['id'] for t in gm['state']['tokens'] if t['visible']}

    def assign(self, player, token):
        with self.lock:
            row = self.players.get(player)
            if row is None:
                raise ValueError('That player has left the table')
            if token is not None and token not in self.shared_tokens():
                raise ValueError('Give a player a token that is shared with players')
            row['token'] = token
        tabletop.notify()

    def set_moves(self, value):
        if value not in MOVES:
            raise ValueError('Choose when players may move their tokens')
        self.moves = value
        tabletop.notify()

    def set_grants(self, player, grants):
        """What one player may do, or (``player`` None) everyone who has not
        been given their own. ``grants`` None puts a player back with everyone."""
        with self.lock:
            if player is None:
                self.grants = grant_list(grants)
            else:
                row = self.players.get(player)
                if row is None:
                    raise ValueError('That player has left the table')
                row['grants'] = None if grants is None else grant_list(grants)
        tabletop.notify()

    def kick(self, player):
        """Remove a player: their key stops working and their device may not
        join again while this invitation lasts."""
        with self.lock:
            row = self.players.pop(player, None)
            if row is None:
                raise ValueError('That player has left the table')
            self.revoked.add(row['id'])
            if row['address']:
                self.blocked.add(row['address'])
            self.streams.pop(row['id'], None)
        self.note(row, 'removed', '')
        tabletop.notify()
        return row

    def close(self):
        self.closed = True
        tabletop.notify()

    def allowed(self, row):
        return set(self.grants if row['grants'] is None else row['grants'])

    def roster(self):
        now = time.monotonic()
        with self.lock:
            return [dict(id=row['id'], name=row['name'], color=row['color'], token=row['token'],
                         grants=sorted(self.allowed(row), key=GRANTS.index), own_grants=row['grants'] is not None,
                         connected=row['id'] in self.streams or now - row['seen'] < 20)
                    for row in sorted(self.players.values(), key=lambda row: row['joined'])]

    def recent_pings(self):
        now = time.time()
        with self.lock:
            self.pings = [row for row in self.pings if now - row['at'] < PING_SECONDS]
            return [dict(row) for row in self.pings]

    def note(self, row, kind, text):
        """What a player did, for the game master's panel (newest last)."""
        with self.lock:
            self.activity.append(dict(at=time.time(), name=row['name'], color=row['color'], kind=kind, text=text))

    def desk(self):
        """What the game master's panel shows besides the players."""
        with self.lock:
            return dict(grants=sorted(self.grants, key=GRANTS.index), activity=list(self.activity))

    # -- the players' side ------------------------------------------------
    def player(self, player_id):
        if self.closed:
            raise Refused('The game master closed this table', 410)
        if isinstance(player_id, str) and player_id in self.revoked:
            raise Refused('The game master removed you from this table', 403, 'removed')
        row = self.players.get(player_id) if isinstance(player_id, str) and PLAYER_ID.fullmatch(player_id) else None
        if row is None:
            raise Refused('Join the table first', 401)
        row['seen'] = time.monotonic()
        return row

    def join(self, body, player_id=None, address=None):
        if self.closed:
            raise Refused('The game master closed this table', 410)
        if (isinstance(player_id, str) and player_id in self.revoked) or (address and address in self.blocked):
            raise Refused('The game master removed you from this table', 403, 'removed')
        name, color = body.get('name'), body.get('color')
        if not isinstance(name, str) or not NAME.fullmatch(name.strip() or '\x00'):
            raise Refused('Choose a name of up to 40 characters')
        if not isinstance(color, str) or not COLOR.fullmatch(color):
            raise Refused('Choose a colour')
        with self.lock:
            row = self.players.get(player_id) if isinstance(player_id, str) else None
            if row is None:
                if len(self.players) >= MAX_PLAYERS:
                    raise Refused('This table is full', 403)
                # A player's key is their own device's: 128 random bits, kept
                # in a cookie for this invitation's path only.
                row = dict(id=secrets.token_hex(16), token=None, joined=time.time(), grants=None,
                           seq=0, address=address, notes=set(), rolls=deque(maxlen=MAX_PRIVATE_ROLLS))
                self.players[row['id']] = row
            row.update(name=name.strip(), color=color.lower(), seen=time.monotonic())
        tabletop.notify()
        return row['id']

    def table(self):
        """The local player window's projection, exactly."""
        return tabletop.read(self.scene, self.document, player=True, floor=self.floor)

    def you(self, row, token, can_move):
        return dict(name=row['name'], color=row['color'], token=token, assigned=row['token'] is not None,
                    can_move=can_move, grants=sorted(self.allowed(row), key=GRANTS.index), seq=row['seq'],
                    pinned=sorted(row['notes']), rolls=list(row['rolls']))

    def view(self, player_id):
        row = self.player(player_id)
        table = self.table()
        if table['display']['hold']:
            # The game master is holding the screen: the players get the
            # hold and nothing of the table until it is released.
            # The table's ambience plays on under a held screen.
            return dict(hold=table['display']['hold'], ambience=table['display']['ambience'], moves=self.moves,
                        you=self.you(row, None, False),
                        players=[dict(name=p['name'], color=p['color']) for p in self.roster()])
        picture = hashlib.sha256(picture_key(table).encode()).hexdigest()[:24]
        visible = {t['id'] for t in table['state']['tokens']}
        # A note the game master took down or hid is no longer the player's.
        row['notes'] &= {pin['id'] for pin in table['state']['pins']}
        token = row['token'] if row['token'] in visible else None
        result = dict(table=table, picture=picture, moves=self.moves,
                      you=self.you(row, token, self._may_move(table, row)),
                      players=[dict(name=p['name'], color=p['color']) for p in self.roster()],
                      pings=self.recent_pings())
        if token and 'sheet' in self.allowed(row):
            result['sheet'] = self._sheet(token)
        return result

    def _sheet(self, token):
        """The player's own token as the game master's desk holds it, less
        the game master's notes and where it came from."""
        gm = tabletop.read(self.scene, self.document, floor=self.floor)
        row = next((t for t in gm['state']['tokens'] if t['id'] == token), None)
        if row is None:
            return None
        return {key: row[key] for key in ('label', 'hp', 'max_hp', 'temp_hp', 'initiative', 'initiative_bonus',
                                          'conditions', 'defeated', 'vision', 'aura', 'elevation', 'size')}

    def _may_move(self, table, row):
        token = row['token']
        if 'move' not in self.allowed(row) or token is None or token not in {t['id'] for t in table['state']['tokens']}:
            return False
        return self.moves == 'any' or (self.moves == 'turn' and table['state']['active'] == token)

    def _need(self, row, grant):
        if grant not in self.allowed(row):
            raise Refused(GRANT_REFUSALS[grant], 403)

    def _sequence(self, row, body):
        """Actions run in the order the player made them: one numbered at or
        below the last one handled arrived late, or twice, and is refused."""
        seq = body.get('seq')
        if seq is None:
            return
        if type(seq) is not int or not 0 < seq < 2 ** 53:
            raise Refused('Invalid action number')
        if seq <= row['seq']:
            raise Refused('That action arrived after a newer one', 409)
        row['seq'] = seq

    def act(self, player_id, body):
        with self.act_lock:
            row = self.player(player_id)
            self._sequence(row, body)
            return self._act(row, body)

    def _seen(self, table, x, y):
        state = table['state']
        return (any(tabletop._inside((x, y), p) for p in table['vision']) if state['visibility'] == 'party'
                else tabletop._shown((x, y), state['fog']))

    def _act(self, row, body):
        action = body.get('action')
        if action == 'ping':
            x, y = (tabletop._number(body.get(key), 0, 100) for key in ('x', 'y'))
            with self.lock:
                self.pings = [p for p in self.pings if time.time() - p['at'] < PING_SECONDS][-20:]
                self.pings.append(dict(id=secrets.token_hex(8), x=round(x, 3), y=round(y, 3),
                                       name=row['name'], color=row['color'], at=time.time()))
            tabletop.notify()
            return dict(ok=True)
        if action == 'roll':
            self._need(row, 'roll')
            expression, public = body.get('expression'), body.get('public', True)
            tabletop.dice_spec(expression)
            if type(public) is not bool:
                raise Refused('Choose whether the roll is shared')
            saved = self._save(dict(action='roll', expression=expression, public=public, by=row['name']))
            rolled = {key: saved['state']['log'][-1][key] for key in ('id', 'at', 'expression', 'values', 'modifier', 'total', 'public', 'by')}
            if not public:
                row['rolls'].append(rolled)
            self.note(row, 'roll', f"{rolled['expression']}: {rolled['total']}")
            return dict(ok=True, roll=rolled)
        if action == 'move':
            table = self.table()
            if 'move' not in self.allowed(row):
                raise Refused(GRANT_REFUSALS['move'], 403)
            if not self._may_move(table, row):
                raise Refused('You can move your token when the game master allows it', 403)
            x, y = (tabletop._number(body.get(key), 0, 100) for key in ('x', 'y'))
            if not self._seen(table, x, y):
                raise Refused('Move your token to a place the party can see', 403)
            mine = next(t for t in table['state']['tokens'] if t['id'] == row['token'])
            self._unmoved(mine, body.get('from'), ('x', 'y'))
            self._save(dict(action='move', id=row['token'], x=x, y=y, by=row['name']))
            self.note(row, 'move', mine['label'])
            return dict(ok=True)
        if action == 'note':
            self._need(row, 'mark')
            table = self.table()
            x, y = (tabletop._number(body.get(key), 0, 100) for key in ('x', 'y'))
            if not self._seen(table, x, y):
                raise Refused('Pin your note where the party can see', 403)
            row['notes'] &= {pin['id'] for pin in table['state']['pins']}
            if len(row['notes']) >= MAX_PLAYER_NOTES:
                raise Refused(f'You can keep up to {MAX_PLAYER_NOTES} notes on the map; remove one first', 403)
            pin = dict(id=secrets.token_hex(16), x=x, y=y, title=player_text(body.get('title'), 80, 'Give your note a title'),
                       text=player_text(body.get('text', ''), 600, 'Keep your note under 600 characters', empty=True),
                       shown=True, by=row['name'])
            self._save(dict(action='pin', pin=pin))
            row['notes'].add(pin['id'])
            self.note(row, 'note', pin['title'])
            return dict(ok=True, note=pin['id'])
        if action == 'note-remove':
            self._need(row, 'mark')
            note = body.get('id')
            if note not in row['notes']:
                raise Refused('You can remove only the notes you pinned', 403)
            self._save(dict(action='pin-remove', id=note))
            row['notes'].discard(note)
            return dict(ok=True)
        if action == 'journey':
            raise Refused('Propose journeys on the campaign map', 403)
        # Authoring actions (tokens, fog, doors, turns, options, restore) have
        # no player form at all; asking for one is refused, never forwarded.
        raise Refused('Players can roll dice, ping the map, move their own token and pin notes')

    @staticmethod
    def _unmoved(token, seen, keys, tolerance=SAME_PLACE):
        """The game master's own edits win: a token moved at the desk since
        the player last saw it stays where the game master put it."""
        if seen is None:
            return
        if not isinstance(seen, list) or len(seen) != 2 or any(type(v) not in (int, float) for v in seen):
            raise Refused('Invalid starting place')
        if any(abs(float(token[key]) - float(value)) > tolerance for key, value in zip(keys, seen)):
            raise Refused('The game master moved your token; it stays where they put it', 409)

    def _save(self, command):
        for attempt in range(3):
            current = tabletop.read(self.scene, self.document, floor=self.floor)
            try:
                return tabletop.save(self.scene, {key: current[key] for key in ('revision', 'document', 'map_revision', 'floor')} | command)
            except DocumentConflict:
                if attempt == 2:
                    raise Refused('The table changed; try again', 409)


#: What a player is told when the game master has not granted something.
GRANT_REFUSALS = {
    'move': 'The game master has not let you move tokens',
    'mark': 'The game master has not let you pin notes',
    'roll': 'The game master has not let you roll dice here',
    'journey': 'The game master has not let you propose journeys',
    'sheet': 'The game master has not shared your sheet',
}


def player_text(value, limit, message, *, empty=False):
    """A player's own words: one string within its limit, no control characters."""
    if not isinstance(value, str) or len(value) > limit or (not empty and not value.strip()) \
            or any(ord(c) < 32 and c not in '\n' for c in value):
        raise Refused(message)
    return value.strip()
