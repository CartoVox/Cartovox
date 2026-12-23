"""A live Campaign handout behind the shared player-only listener.

The players read the campaign's player handout (world/player_handout.py) in
an isolated frame, and, as the game master grants (world/tabletop_invite.py
GRANTS), act on it from their own devices: roll dice, move the campaign token
the game master gave them, pin notes, propose a journey and read their own
token's sheet. Every action is checked against the grants and against what
the handout shows (the campaign's fog and its known places) before it is
saved through world/campaign.py, and each is kept in the campaign's player
log for the session recap. A journey the game master accepts opens Travel at
the desk: the journey itself is planned and saved there, as any other.
"""
from collections import deque
import hashlib
import math
from pathlib import Path
import secrets
import time

from . import tabletop, tabletop_invite
from .tabletop_invite import Refused, player_text

#: Seconds a checked snapshot is served before the world folder is looked at
#: again. Every player's poll and stream asks for it, and checking stats every
#: saved file in the folder.
RECHECK_SECONDS = 1.0
#: The rolls every player sees, newest last.
MAX_ROLLS = 30
#: Journey proposals kept for the game master's panel, newest last.
MAX_PROPOSALS = 30
#: The handout's groups a journey can be proposed to: Travel's endpoints.
JOURNEY_GROUPS = ('capitals', 'ports', 'settlements')
#: How far from the party a known place may be to count as where it stands.
FROM_KM = 150.0
#: How close (degrees) a token must still be to where the player saw it.
SAME_PLACE_DEGREES = 0.05


def scope(world_id, campaign_id):
    return f'campaign:{world_id}:{campaign_id}'


def catchup_key(player_id):
    # Distinguish same-name players without keeping a live invitation cookie.
    return hashlib.sha256(f'campaign-catchup:{player_id}'.encode()).hexdigest()


def _km(radius, a, b):
    """Great-circle distance between two (lat, lon) places."""
    lat1, lon1, lat2, lon2 = (math.radians(v) for v in (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * radius * math.asin(min(1.0, math.sqrt(h)))


class Invitation(tabletop_invite.Invitation):
    kind = 'campaign'
    #: A shared campaign map starts with the dice; the game master grants the rest.
    DEFAULT_GRANTS = ('roll',)

    def __init__(self, world_root, world_id, campaign_id):
        super().__init__(scope(world_id, campaign_id), 'campaign', None)
        self.world_root, self.world_id, self.campaign_id = str(world_root), world_id, campaign_id
        self.moves = 'never'
        self.rolls = deque(maxlen=MAX_ROLLS)
        self.proposals = deque(maxlen=MAX_PROPOSALS)
        self._snapshot = None
        self._checked = float('-inf')  # When the snapshot last matched its folder.
        self.snapshot()  # Refuse missing/unsupported maps before replacing a live invitation.

    def _folder(self):
        from studio_routes.request import resolve_world_directory
        folder, error = resolve_world_directory(self.world_root, self.world_id)
        if error:
            raise Refused('The shared world is not available', 410)
        return Path(folder)

    @staticmethod
    def _stamp(folder):
        paths = sorted(folder.glob('*.json')) + sorted(folder.glob('*.npz'))
        paths += sorted((folder / 'projection_sources').glob('*.png'))
        def identity(path):
            stat = path.stat()
            return (str(path.relative_to(folder)), stat.st_size, stat.st_mtime_ns,
                    stat.st_ctime_ns, stat.st_ino)
        return str(folder), tuple(identity(p) for p in paths)

    def snapshot(self):
        try:
            return self._snapshot_checked()
        except Refused:
            raise
        except (OSError, KeyError, ValueError, TypeError):
            raise Refused('The shared player map is not available', 503) from None

    def facts(self):
        """What the players' actions are checked against, read with the
        handout it belongs to: its known places, the shared tokens, the fog."""
        self.snapshot()
        return self._snapshot[3]

    def _snapshot_checked(self):
        from .campaign import _radius_km
        from .player_handout import build, _campaign
        from .region_worlds import home_peoples_file
        with self.render_lock:
            if self._snapshot and time.monotonic() - self._checked < RECHECK_SECONDS:
                return self._snapshot[1:3]
            for _ in range(3):
                folder = self._folder()
                stamp = self._stamp(folder)
                if self._snapshot and self._snapshot[0] == stamp:
                    self._checked = time.monotonic()
                    return self._snapshot[1:3]
                try:
                    campaign = _campaign(str(folder), self.campaign_id)
                    steps = (campaign.get('fog') or {}).get('steps', []) if (campaign.get('fog') or {}).get('enabled') else []
                    work = sum(3 * len(s['points']) if s['kind'] == 'area' else
                               8 * max(1, len(s['points']) - 1) if s['kind'] == 'path' else 1 for s in steps)
                    # A region world's sheet opens on the part the party has
                    # seen, so it is drawn finer than a planet's.
                    most = 2160 if home_peoples_file(str(folder)) else 1440
                    width = min(most, int(math.sqrt(60_000_000 / max(1, work))))
                    if width < 360:
                        raise Refused('This fog is too complex for a live player map. Export a player handout instead.', 503)
                    built = build(str(folder), self.campaign_id, max_width=width)
                    page = _with_point_script(built['html']).encode('utf-8')
                    facts = dict(
                        known=[row for row in built['known'] if row['group'] in JOURNEY_GROUPS],
                        tokens={row['id']: row for row in campaign.get('tokens') or [] if row.get('player_visible', True)},
                        fog=campaign.get('fog'), radius=_radius_km(str(folder)),
                        notes=list(campaign.get('player_notes') or []))
                except Refused:
                    raise
                except (OSError, KeyError, ValueError, TypeError):
                    raise Refused('The shared player map is not available', 503) from None
                if stamp != self._stamp(folder):
                    continue
                version = hashlib.sha256(page).hexdigest()
                self._snapshot = (stamp, version, page, facts)
                self._checked = time.monotonic()
                return version, page
        raise Refused('The player map is being updated; try again', 503)

    # -- the game master's side ------------------------------------------
    def shared_tokens(self):
        return set(self.facts()['tokens'])

    def desk(self):
        try:
            facts = self.facts()
        except Refused:  # The map cannot be shared just now; the panel still shows the people.
            facts = dict(tokens={}, notes=[])
        with self.lock:
            return {**super().desk(),
                    'tokens': [dict(id=row['id'], name=row['name']) for row in facts['tokens'].values()],
                    'notes': [{k: row[k] for k in ('id', 'title', 'text', 'by', 'lat', 'lon')} for row in facts['notes']],
                    'proposals': [dict(row) for row in self.proposals]}

    def decide(self, proposal_id, accept):
        """Accept or decline a journey a player proposed. An accepted one is
        planned in Travel at the desk; the answer reaches the player."""
        if type(accept) is not bool:
            raise ValueError('Accept or decline the journey')
        with self.lock:
            row = next((row for row in self.proposals if row['id'] == proposal_id), None)
            if row is None or row['status'] != 'waiting':
                raise ValueError('That journey is no longer waiting for an answer')
            row['status'] = 'accepted' if accept else 'declined'
        self._record(dict(id=row['player'], name=row['by'], color=row['color']),
                     'accepted' if accept else 'declined', row['to']['name'], feature_id=row['to']['id'])
        tabletop.notify()
        return dict(row)

    def kick(self, player):
        row = super().kick(player)
        self._campaign_command(dict(action='player_action',
                                    player_log=dict(by=row['name'], kind='removed', text='')))
        return row

    def remove_note(self, note_id):
        self._campaign_command(dict(action='delete_player_note', note_id=note_id))

    # -- the players' side ------------------------------------------------
    def view(self, player_id):
        row = self.player(player_id)
        version, _ = self.snapshot()
        facts = self.facts()
        allowed = self.allowed(row)
        token = facts['tokens'].get(row['token'])
        result = {'kind': 'campaign', 'version': version,
                  'you': {**self.you(row, token['id'] if token else None, bool(token) and 'move' in allowed),
                          'pinned': [dict(id=note['id'], title=note['title']) for note in facts['notes']
                                     if note['id'] in row['notes']]},
                  'players': [dict(name=p['name'], color=p['color']) for p in self.roster()],
                  'rolls': [dict(roll) for roll in self.rolls],
                  'proposals': [{k: p[k] for k in ('id', 'to', 'note', 'status')} for p in self.proposals
                                if p['player'] == row['id']][-5:]}
        if token:
            result['token'] = dict(id=token['id'], name=token['name'], lat=token['lat'], lon=token['lon'])
        if 'journey' in allowed:
            result['places'] = [{k: p[k] for k in ('id', 'name', 'lat', 'lon')} for p in facts['known']]
        if token and 'sheet' in allowed:
            result['sheet'] = self._sheet(token)
        return result

    @staticmethod
    def _sheet(token):
        """The player's own campaign token, less the game master's notes."""
        return dict(name=token['name'], kind=token['kind'], supplies_days=token.get('supplies_days'),
                    water_days=token.get('water_days'), reveal_km=token.get('reveal_km'),
                    days_on_the_road=len({step['day'] for step in token.get('trail') or []}))

    def _shown(self, facts, lat, lon):
        from .campaign_fog import visible
        return visible(facts['fog'], lon, lat, facts['radius'])

    @staticmethod
    def _place(body):
        from . import annotations as anno
        try:
            return anno.latitude(body.get('lat')), anno.longitude(body.get('lon'))
        except (TypeError, ValueError):
            raise Refused('Choose a place on the map') from None

    def _act(self, row, body):
        action = body.get('action')
        if action == 'roll':
            self._need(row, 'roll')
            expression, public = body.get('expression'), body.get('public', True)
            if type(public) is not bool:
                raise Refused('Choose whether the roll is shared')
            rolled = tabletop._roll(expression, public)
            rolled['by'] = row['name']
            if public:
                self.rolls.append(rolled)
            else:
                row['rolls'].append(rolled)
            self._record(row, 'roll', f"{rolled['expression']}: {rolled['total']}", private=not public)
            tabletop.notify()
            return dict(ok=True, roll=rolled)
        facts = self.facts()
        if action == 'move':
            self._need(row, 'move')
            token = facts['tokens'].get(row['token'])
            if token is None:
                raise Refused('The game master has not given you a token on this map', 403)
            lat, lon = self._place(body)
            if not self._shown(facts, lat, lon):
                raise Refused('Move your token to a place the party can see', 403)
            seen = body.get('from')
            if seen is not None:
                self._unmoved(token, seen, ('lat', 'lon'), SAME_PLACE_DEGREES)
            self._campaign_command(dict(action='move_token', token_id=token['id'], lat=lat, lon=lon,
                                        player_log=dict(by=row['name'], kind='move', text=token['name'],
                                                        player_key=catchup_key(row['id']))))
            self.note(row, 'move', token['name'])
            return dict(ok=True)
        if action == 'note':
            self._need(row, 'mark')
            lat, lon = self._place(body)
            if not self._shown(facts, lat, lon):
                raise Refused('Pin your note where the party can see', 403)
            row['notes'] &= {note['id'] for note in facts['notes']}
            if len(row['notes']) >= tabletop_invite.MAX_PLAYER_NOTES:
                raise Refused('You can keep up to 10 notes on the map; remove one first', 403)
            note = dict(id='note-' + secrets.token_hex(8), lat=lat, lon=lon, by=row['name'], colour=row['color'],
                        title=player_text(body.get('title'), 80, 'Give your note a title'),
                        text=player_text(body.get('text', ''), 600, 'Keep your note under 600 characters', empty=True))
            self._campaign_command(dict(action='save_player_note', note=note,
                                        player_log=dict(by=row['name'], kind='note', text=note['title'],
                                                        player_key=catchup_key(row['id']))))
            row['notes'].add(note['id'])
            self.note(row, 'note', note['title'])
            return dict(ok=True, note=note['id'])
        if action == 'note-remove':
            self._need(row, 'mark')
            note = body.get('id')
            if note not in row['notes']:
                raise Refused('You can remove only the notes you pinned', 403)
            self._campaign_command(dict(action='delete_player_note', note_id=note))
            row['notes'].discard(note)
            return dict(ok=True)
        if action == 'journey':
            self._need(row, 'journey')
            to = next((p for p in facts['known'] if p['id'] == body.get('to')), None)
            if to is None:
                raise Refused('Propose a journey to a place the party knows', 403)
            with self.lock:
                if any(p['player'] == row['id'] and p['status'] == 'waiting' for p in self.proposals):
                    raise Refused('Your last journey is still waiting for the game master', 409)
                proposal = dict(id=secrets.token_hex(8), player=row['id'], by=row['name'], color=row['color'],
                                at=time.time(), status='waiting',
                                to={k: to[k] for k in ('id', 'name', 'lat', 'lon')},
                                start=self._start(facts, row),
                                note=player_text(body.get('note', ''), 240, 'Keep your note under 240 characters', empty=True))
                self.proposals.append(proposal)
            self._record(row, 'journey', to['name'], feature_id=to['id'])
            tabletop.notify()
            return dict(ok=True, proposal=proposal['id'])
        if action == 'journey-cancel':
            with self.lock:
                proposal = next((p for p in self.proposals if p['id'] == body.get('id') and p['player'] == row['id']), None)
                if proposal is None or proposal['status'] != 'waiting':
                    raise Refused('That journey is no longer waiting for an answer', 409)
                self.proposals.remove(proposal)
            tabletop.notify()
            return dict(ok=True)
        raise Refused('Players can roll dice, move their own token, pin notes and propose journeys here', 403)

    def _start(self, facts, row):
        """The known place the party stands at, if one is close: where Travel
        sets out from when the game master accepts."""
        token = facts['tokens'].get(row['token']) or next(
            (t for t in facts['tokens'].values() if t.get('kind') == 'party'), None)
        if token is None or not facts['known']:
            return None
        here = (float(token['lat']), float(token['lon']))
        best = min(facts['known'], key=lambda p: _km(facts['radius'], here, (p['lat'], p['lon'])))
        if _km(facts['radius'], here, (best['lat'], best['lon'])) > FROM_KM:
            return None
        return {k: best[k] for k in ('id', 'name', 'lat', 'lon')}

    def _record(self, row, kind, text, *, private=False, feature_id=''):
        """Keep a player's action in the campaign's player log (the session
        recap) and on the game master's panel."""
        self.note(row, kind, text)
        self._campaign_command(dict(action='player_action',
                                    player_log=dict(by=row['name'], kind=kind, text=text, private=private,
                                                    player_key=catchup_key(row['id']), feature_id=feature_id)))

    def _campaign_command(self, command):
        from .campaign import update_campaigns
        try:
            update_campaigns(str(self._folder()), dict(command, campaign_id=self.campaign_id))
        except KeyError:
            raise Refused('That token is no longer on the map', 409) from None
        except ValueError as error:
            raise Refused(str(error)) from None
        self._checked = float('-inf')  # Read the change back at once.
        tabletop.notify()


#: Lets the live handout's map tell the player shell where a player tapped,
#: and show the shell's pending actions, through postMessage only: the frame
#: keeps connect-src 'none' and its opaque origin.
POINT_SCRIPT = """<script>
(function () {
  'use strict';
  var sheet = document.getElementById('sheet'), layer = document.getElementById('layer');
  var picking = false, marks = [], frame = null;
  try { frame = JSON.parse(document.getElementById('places').textContent).frame || null; } catch (e) { frame = null; }
{{FRAME_JS}}
  if (!sheet || !layer || window.parent === window) return;
  window.addEventListener('message', function (event) {
    if (event.source !== window.parent || !event.data || typeof event.data !== 'object') return;
    if (event.data.type === 'cvx-pick') { picking = Boolean(event.data.on); document.body.classList.toggle('cvx-picking', picking); }
    if (event.data.type === 'cvx-pending') {
      marks.forEach(function (mark) { mark.remove(); }); marks = [];
      (event.data.marks || []).slice(0, 20).forEach(function (row) {
        var lat = Number(row.lat), lon = Number(row.lon);
        if (!isFinite(lat) || !isFinite(lon)) return;
        var mark = document.createElement('span');
        mark.className = 'cvx-pending';
        mark.style.cssText = 'position:absolute;width:calc(14px * var(--pin, 1));height:calc(14px * var(--pin, 1));' +
          'margin:calc(-7px * var(--pin, 1));border:calc(2px * var(--pin, 1)) dashed #f6ce74;border-radius:50%;pointer-events:none;' +
          'left:' + (cvxAt(lon, lat, frame)[0] * sheet.width) + 'px;top:' + (cvxAt(lon, lat, frame)[1] * sheet.height) + 'px';
        layer.appendChild(mark); marks.push(mark);
      });
    }
  });
  var down = null, stage = document.getElementById('stage');
  stage.addEventListener('pointerdown', function (event) { down = {x: event.clientX, y: event.clientY}; }, true);
  stage.addEventListener('click', function (event) {
    // A drag pans the map; only a tap picks a place.
    if (!picking || !down || Math.abs(event.clientX - down.x) + Math.abs(event.clientY - down.y) > 6) return;
    var box = sheet.getBoundingClientRect();
    if (!box.width || !box.height) return;
    var x = (event.clientX - box.left) / box.width, y = (event.clientY - box.top) / box.height;
    if (x < 0 || x > 1 || y < 0 || y > 1) return;
    var at = cvxFrom(x, y, frame);
    window.parent.postMessage({type: 'cvx-point', lat: at[1], lon: at[0]}, '*');
  });
}());
</script>"""


def _with_point_script(page):
    from .region_share import FRAME_JS
    return page.replace('</body>', POINT_SCRIPT.replace('{{FRAME_JS}}', FRAME_JS) + '\n</body>', 1)
