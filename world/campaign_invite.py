"""Read-only live Campaign handout behind the shared player-only listener."""
import hashlib
from pathlib import Path
import time

from . import tabletop_invite

#: Seconds a checked snapshot is served before the world folder is looked at
#: again. Every player's poll and stream asks for it, and checking stats every
#: saved file in the folder.
RECHECK_SECONDS = 1.0


def scope(world_id, campaign_id):
    return f'campaign:{world_id}:{campaign_id}'


class Invitation(tabletop_invite.Invitation):
    kind = 'campaign'

    def __init__(self, world_root, world_id, campaign_id):
        super().__init__(scope(world_id, campaign_id), 'campaign', None)
        self.world_root, self.world_id, self.campaign_id = str(world_root), world_id, campaign_id
        self.moves = 'never'
        self._snapshot = None
        self._checked = float('-inf')  # When the snapshot last matched its folder.
        self.snapshot()  # Refuse missing/unsupported maps before replacing a live invitation.

    def _folder(self):
        from studio_routes.request import resolve_world_directory
        folder, error = resolve_world_directory(self.world_root, self.world_id)
        if error:
            raise tabletop_invite.Refused('The shared world is not available', 410)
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
        except tabletop_invite.Refused:
            raise
        except (OSError, KeyError, ValueError, TypeError):
            raise tabletop_invite.Refused('The shared player map is not available', 503) from None

    def _snapshot_checked(self):
        import math
        from .player_handout import build, _campaign
        with self.render_lock:
            if self._snapshot and time.monotonic() - self._checked < RECHECK_SECONDS:
                return self._snapshot[1:]
            for _ in range(3):
                folder = self._folder()
                stamp = self._stamp(folder)
                if self._snapshot and self._snapshot[0] == stamp:
                    self._checked = time.monotonic()
                    return self._snapshot[1:]
                try:
                    campaign = _campaign(str(folder), self.campaign_id)
                    steps = (campaign.get('fog') or {}).get('steps', []) if (campaign.get('fog') or {}).get('enabled') else []
                    work = sum(3 * len(s['points']) if s['kind'] == 'area' else
                               8 * max(1, len(s['points']) - 1) if s['kind'] == 'path' else 1 for s in steps)
                    width = min(1440, int(math.sqrt(60_000_000 / max(1, work))))
                    if width < 360:
                        raise tabletop_invite.Refused('This fog is too complex for a live player map. Export a player handout instead.', 503)
                    page = build(str(folder), self.campaign_id, max_width=width)['html'].encode('utf-8')
                except tabletop_invite.Refused:
                    raise
                except (OSError, KeyError, ValueError, TypeError):
                    raise tabletop_invite.Refused('The shared player map is not available', 503) from None
                if stamp != self._stamp(folder):
                    continue
                version = hashlib.sha256(page).hexdigest()
                self._snapshot = (stamp, version, page)
                self._checked = time.monotonic()
                return version, page
        raise tabletop_invite.Refused('The player map is being updated; try again', 503)

    def view(self, player_id):
        self.player(player_id)
        version, _ = self.snapshot()
        return {'kind': 'campaign', 'version': version}

    def act(self, player_id, body):
        self.player(player_id)
        raise tabletop_invite.Refused('This shared campaign map is read-only', 403)
