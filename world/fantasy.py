"""
The impossible layer.

Everything up to this point is derived: plates make mountains, mountains make
rain shadows, rain makes rivers. This module adds the things that physics will
never produce — blighted wastes, fungal forests, floating isles, a maelstrom —
but it does not scatter them at random. Each kind knows what it wants to sit on:

    blight      spreads downwind from its origin, and prefers good country,
                because a blight nobody lives near is not a threat
    ashland     lies downwind of the volcanic highlands
    fungal wood grows where it is hot, wet, dark and badly drained
    silverwood  wants deep old forest far from any hearth
    frostbound  anchors on ground that is already cold
    firelands   sit directly on young volcanic rock
    glass waste burns into an existing desert
    drowned     ruins lie on the shallow shelf, on land the sea took
    skylands    float over broken, uplifted crust
    maelstrom   turns in deep water away from every shore

So a reader who asks "why is the blight *here*" gets an answer, the same way
they do for the deserts. The magic is arbitrary; its placement is not.

Every draw a place took (its themes, its site, its size and the two noise
offsets of its shape) is recorded in :attr:`Fantasy.layout`, saved in the
summary as ``impossible_layer``. A local rebuild (world/local_peoples.py)
hands it back as ``held``: a place whose site lies outside the area around the
edit is drawn again from its own record, cell for cell as it was, and only a
place sited inside that area (or anchored on a seat that moved) is sited
again, by its own score, inside the area first.
"""

import numpy as np

from .sphere import smoothstep, jump_flood_distance, Noise3D
from .biomes import BIOME_INDEX, BIOME_NAMES


# key, display name, paint colour, is_marine
FANTASY_TYPES = [
    ("blightland", "Blighted waste",   (116, 104, 112), False),
    ("ashland",    "Ashlands",         (104,  98,  96), False),
    ("fungal",     "Fungal forest",    (140,  92, 148), False),
    ("feywood",    "Silverwood",       (150, 194, 184), False),
    ("frostbound", "Frostbound reach", (208, 226, 238), False),
    ("firelands",  "Firelands",        (140,  62,  44), False),
    ("glasswaste", "Glass waste",      (200, 202, 216), False),
    ("skyland",    "Floating isles",   (186, 174, 208), False),
    ("sunken",     "Drowned ruins",    (108, 142, 152), True),
    ("maelstrom",  "The Maelstrom",    ( 66,  94, 120), True),
]

FANTASY_INDEX = {k: i + 1 for i, (k, _, _, _) in enumerate(FANTASY_TYPES)}   # 0 = none
FANTASY_NAME = {i + 1: n for i, (_, n, _, _) in enumerate(FANTASY_TYPES)}
FANTASY_COLOR = {i + 1: c for i, (_, _, c, _) in enumerate(FANTASY_TYPES)}


class Fantasy:
    def __init__(self, grid, cfg, elev, land, climate, hydro, biome_id, canopy,
                 aridity, civ, rng, tec=None, held=None):
        self.g = grid
        self.cfg = cfg
        self.elev = elev
        self.land = land
        self.clim = climate
        self.hyd = hydro
        self.biome = biome_id
        self.canopy = canopy
        self.aridity = aridity
        self.civ = civ
        self.rng = rng
        self.tec = tec
        self.noise = Noise3D(cfg.seed + 7717)
        # (region mask, saved layout) of a local rebuild, or None.
        self.held = held

    # ------------------------------------------------------------------

    def _blob(self, anchor_xyz, radius_km, warp_km=420.0, wind=None, stretch=1.0,
              offset_km=0.0, octaves=4, freq=3.0, noise_offset=None):
        """
        A noise-warped region on the sphere.

        Domain-warping the distance is what stops these reading as circles. When
        a wind vector is supplied the blob is stretched along it and its centre
        pushed downwind, which is how an airborne blight or an ash fall actually
        lies on the ground.
        """
        g = self.g
        if getattr(g, "plane", False):
            return self._sheet_blob(anchor_xyz, radius_km, warp_km, wind, stretch, offset_km,
                                    octaves, freq, noise_offset)
        e_hat = np.array([-anchor_xyz[1], anchor_xyz[0], 0.0])
        if np.linalg.norm(e_hat) < 1e-9:
            e_hat = np.array([1.0, 0.0, 0.0])
        e_hat /= np.linalg.norm(e_hat)
        n_hat = np.cross(anchor_xyz, e_hat)

        centre = anchor_xyz
        if wind is not None and offset_km > 0:
            wdir = wind[0] * e_hat + wind[1] * n_hat
            if np.linalg.norm(wdir) > 1e-9:
                wdir /= np.linalg.norm(wdir)
                ang = offset_km / g.radius_km
                centre = anchor_xyz * np.cos(ang) + wdir * np.sin(ang)
                centre /= np.linalg.norm(centre)

        # Local tangent offsets, km
        delta = g.xyz - centre
        de = np.einsum("ijk,k->ij", delta, e_hat) * g.radius_km
        dn = np.einsum("ijk,k->ij", delta, n_hat) * g.radius_km

        if wind is not None and stretch != 1.0:
            wn = np.hypot(wind[0], wind[1])
            if wn > 1e-9:
                ux, uy = wind[0] / wn, wind[1] / wn
                along = de * ux + dn * uy
                across = -de * uy + dn * ux
                de, dn = along / stretch, across

        # The tangent plane's offsets read the far side of the planet as near
        # the centre too: every place drew a second, ghost blob at its
        # antipode (a Fungal forest on another continent, which a local
        # rebuild that re-sited the place then moved).
        behind = np.einsum("ijk,k->ij", g.xyz, centre) <= 0.0
        dist = np.where(behind, np.inf, np.hypot(de, dn))
        return self._warped_blob(dist, radius_km, warp_km, octaves, freq, noise_offset)

    def _sheet_blob(self, anchor_xyz, radius_km, warp_km, wind, stretch, offset_km,
                    octaves, freq, noise_offset):
        """:meth:`_blob` on a flat world's sheet: offsets in straight km from
        the anchor (``anchor_xyz`` is its noise coordinate,
        world/planar_grid.py ``points``), pushed downwind and stretched along
        the wind as on a globe, with no far side to fold a ghost onto."""
        g = self.g
        x_km = float(anchor_xyz[0]) * g.noise_scale_km
        y_km = float(anchor_xyz[1]) * g.noise_scale_km
        wn = np.hypot(wind[0], wind[1]) if wind is not None else 0.0
        if wn > 1e-9 and offset_km > 0:
            x_km += wind[0] / wn * offset_km
            y_km += wind[1] / wn * offset_km
        de, dn = g.offsets_km(x_km, y_km)
        if wn > 1e-9 and stretch != 1.0:
            ux, uy = wind[0] / wn, wind[1] / wn
            de, dn = (de * ux + dn * uy) / stretch, -de * uy + dn * ux
        dist = np.hypot(de, dn)
        return self._warped_blob(dist, radius_km, warp_km, octaves, freq, noise_offset)

    def _warped_blob(self, dist, radius_km, warp_km, octaves, freq, noise_offset):
        if noise_offset is None:
            noise_offset = self.rng.uniform(0, 500)
        # Noise3D has two unit components per corner gradient. A corner
        # dot product is bounded by 2, interpolation is convex and the
        # gain is 1.4. The weighted octave mean has the same bound (2.8).
        # Outside this conservative halo even the largest warp gives zero.
        dist = np.asarray(dist, dtype=float)
        near = dist <= radius_km + 3 * abs(warp_km)
        if near.any():
            xyz = self.g.xyz[near][:, None, :]
            warp = self.noise.fbm(xyz, octaves, freq, 2.0, 0.55, offset=noise_offset)
            dist[near] += warp[:, 0] * warp_km
        return smoothstep(radius_km, radius_km * 0.35, dist)

    def _wind_at(self, j, i):
        return (float(self.clim.wind_u_annual[j, i]), float(self.clim.wind_v_annual[j, i]))

    def _pick(self, score, exclude_radius_km=0.0, taken=None, rng=None, within=None):
        """Choose a site by sampling the score field, not by taking its maximum.

        ``within`` (a mask) is tried first, the whole field after it.
        """
        g = self.g
        s = np.where(np.isfinite(score), np.maximum(score, 0.0), 0.0)
        if taken is not None:
            s = s * taken
        if within is not None and (s * within).sum() > 1e-9:
            s = s * within
        tot = s.sum()
        if tot <= 1e-9:
            return None
        flat = (s / tot).reshape(-1)
        idx = int((rng if rng is not None else self.rng).choice(flat.size, p=flat))
        j, i = divmod(idx, g.w)
        return j, i

    # ------------------------------------------------------------------

    def run(self):
        """
        Place a few *themes*, not N of every kind.

        Placing each kind independently gives every continent a blight, some
        ash, a silverwood and a floating isle -- a catalogue of biomes rather
        than a setting. Middle-earth has one Mordor and one Mirkwood. So this
        builds a handful of linked stories, each anchored somewhere the physical
        world justifies, and leaves most of the planet ordinary.
        """
        cfg, g = self.cfg, self.g
        L = self.land
        elev, canopy, arid = self.elev, self.canopy, self.aridity
        t_ann = self.clim.temp_annual
        precip = self.clim.precip_annual
        slope = self.hyd.max_slope
        B = self.biome

        sea_dist, _ = jump_flood_distance(g, L)

        # Real volcanic ground: arc and subduction seams, not "anything high".
        from .tectonics import ARC, SUBDUCT
        volc_seam = np.isin(self.tec.btype, (ARC, SUBDUCT)) if self.tec is not None \
            else (L & (elev > 1800.0))
        d_volc, _ = jump_flood_distance(g, volc_seam) if volc_seam.any() else (
            np.full(L.shape, 1e6), None)

        hearth = np.zeros(L.shape, bool)
        for c in (self.civ.cradles + self.civ.secondary):
            hearth[c["row"], c["col"]] = True
        d_hearth, _ = jump_flood_distance(g, hearth) if hearth.any() else (
            np.full(L.shape, 1e6), None)

        idx = np.zeros(L.shape, np.int16)
        inten = np.zeros(L.shape, np.float32)
        self.regions = []
        self.themes = []
        free_land = L.astype(float)
        free_sea = (~L).astype(float)
        # Every draw, kind by kind (each kind is placed at most once), so a
        # local rebuild can place each again as it was.
        self.layout = {"schema_version": 1, "themes": [], "places": {}, "blight_cradle": None}
        held_region = held_places = None
        if self.held is not None:
            held_region = np.asarray(self.held[0], dtype=bool)
            held_places = dict(self.held[1].get("places") or {})
        self.resited = []

        def emit(key, score, radius, *, wind_stretch=1.0, offset=0.0,
                 marine=False, warp=None, note="", theme=None, at=None):
            nonlocal idx, inten, free_land, free_sea
            fid = FANTASY_INDEX[key]
            rng = self.rng
            saved = None
            if held_places is not None:
                saved = held_places.get(key)
                anchor = tuple(saved["anchor"]) if saved and saved.get("anchor") else None
                if saved is not None and anchor is None:
                    return None  # no site anywhere the last time; nothing to hold
                if (saved is None or held_region[anchor]
                        or (at is not None and tuple(int(v) for v in at) != anchor)):
                    # Sited again by its own draws, inside the area first.
                    saved = None
                    rng = np.random.default_rng([int(self.cfg.seed), 4242, fid])
                    self.resited.append(key)
            record = {"anchor": None, "radius_km": None, "offsets": [None, None]}
            self.layout["places"][key] = record
            if saved is not None:
                j, i = (int(v) for v in saved["anchor"])
            elif at is None:
                pick = self._pick(score, taken=(free_sea if marine else free_land), rng=rng,
                                  within=held_region)
                if pick is None:
                    return None
                j, i = pick
            else:
                j, i = at
            record["anchor"] = [int(j), int(i)]
            wind = self._wind_at(j, i) if (wind_stretch != 1.0 or offset) else None
            r = (float(saved["radius_km"]) if saved is not None
                 else radius * rng.uniform(0.78, 1.28))
            first = saved["offsets"][0] if saved is not None else rng.uniform(0, 500)
            record["radius_km"], record["offsets"][0] = float(r), float(first)
            blob = self._blob(g.xyz[j, i], r, warp_km=(warp if warp else r * 0.55),
                              wind=wind, stretch=wind_stretch, offset_km=offset,
                              noise_offset=first)
            mask = (blob > 0.30) & (~L if marine else L)
            if mask.sum() < 4:
                return None
            idx = np.where(mask & (blob > inten), fid, idx)
            inten = np.maximum(inten, np.where(mask, blob, 0.0))
            second = (saved["offsets"][1] if saved is not None and saved["offsets"][1] is not None
                      else rng.uniform(0, 500))
            record["offsets"][1] = float(second)
            near = self._blob(g.xyz[j, i], r * 2.0, warp_km=r * 0.4, noise_offset=second)
            if marine:
                free_sea = free_sea * (1.0 - near)
            else:
                free_land = free_land * (1.0 - near)
            self.regions.append({
                # The class id travels with the region so a legend can pair a
                # place's own name with the colour of its kind.
                "kind": key, "fantasy_id": int(fid), "name": FANTASY_NAME[fid],
                "lat": float(g.lat2d_deg[j, i]), "lon": float(g.lon2d_deg[j, i]),
                "area_km2": float(g.cell_area_km2[mask].sum()),
                "radius_km": float(r), "why": note, "theme": theme,
            })
            return (j, i)

        warm = smoothstep(4.0, 24.0, t_ann)
        wet = smoothstep(600.0, 2200.0, precip)
        flat = smoothstep(0.02, 0.002, slope)
        R = cfg.power_radius_km

        from .biome_traits import get_vocabulary
        forest = get_vocabulary(
            getattr(self.cfg, "biome_vocabulary", "terran")).mask(B, "forested")
        fey_score = forest * smoothstep(0.5, 0.95, canopy) \
            * smoothstep(500.0, 2400.0, d_hearth) * L
        volc_score = smoothstep(700.0, 40.0, d_volc) * L * (elev > 700)
        frost_score = smoothstep(0.0, -20.0, t_ann) * L
        fungal_score = warm * wet * flat * smoothstep(0.35, 0.9, canopy) * L
        ocean_score = (~L) * smoothstep(500.0, 1800.0, sea_dist) \
            * smoothstep(-1500.0, -4200.0, elev)

        # Every flag is an *offer*, not a requirement. A world that took all
        # six was a catalogue. Score each offer by how much of the physical
        # world actually supports it, then keep two or three.
        offers = []
        if cfg.theme_volcanic:
            offers.append(("volcanic", float(volc_score.sum()) + 1.0))
        if cfg.theme_blight and self.civ.cradles:
            offers.append(("blight", 80.0))
        if cfg.theme_fey:
            offers.append(("fey", float(fey_score.sum()) + 1.0))
        if cfg.theme_ocean:
            offers.append(("ocean", float(ocean_score.sum()) + 1.0))
        if cfg.theme_frost:
            offers.append(("frost", float(frost_score.sum()) + 1.0))
        if cfg.theme_fungal:
            offers.append(("fungal", float(fungal_score.sum()) + 1.0))

        n_pick = min(len(offers), max(1, int(getattr(cfg, "n_themes", 3))))
        chosen = set()
        weights = np.array([w for _, w in offers], dtype=float)
        if held_places is not None:
            # The themes are the world's, not the area's: a local rebuild keeps them.
            chosen = {theme for theme in self.held[1].get("themes") or []
                      if theme in {name for name, _ in offers}}
            n_pick = 0
        for _ in range(n_pick):
            tot = float(weights.sum())
            if tot <= 0:
                break
            pick = int(self.rng.choice(len(offers), p=weights / tot))
            chosen.add(offers[pick][0])
            weights[pick] = 0.0
        self.layout["themes"] = sorted(chosen)

        # ---- theme 1: a volcanic chain -------------------------------
        if "volcanic" in chosen:
            seat = emit("firelands", smoothstep(700.0, 40.0, d_volc) * L * (elev > 700),
                        R * 0.55, warp=R * 0.25, theme="volcanic",
                        note="open lava on the arc itself")
            if seat is not None:
                emit("ashland", None, R * 1.15, wind_stretch=2.3,
                     offset=R * 0.85, at=seat, theme="volcanic",
                     note="ash fall carried downwind off the burning chain")
                emit("glasswaste", smoothstep(0.85, 0.15, arid) * L
                     * smoothstep(2400.0, 500.0, self._dist_from(seat)),
                     R * 0.5, theme="volcanic",
                     note="desert floor fused where the chain's fire reached it")
            self.themes.append("a volcanic chain and the country it poisons")

        # ---- theme 2: a blight on a specific realm --------------------
        if "blight" in chosen and self.civ.cradles:
            saved = (self.held[1].get("blight_cradle") if held_places is not None else None)
            which = (int(saved) if saved is not None and int(saved) < len(self.civ.cradles)
                     else int(self.rng.integers(len(self.civ.cradles))))
            self.layout["blight_cradle"] = which
            c = self.civ.cradles[which]
            seat = emit("blightland", None, R * 1.05, wind_stretch=2.0,
                        offset=R * 0.7, at=(c["row"], c["col"]), theme="blight",
                        note="risen inside a settled realm and spreading downwind "
                             "across its farmland")
            if seat is not None:
                self.blight_seat = seat
            self.themes.append("a blight eating one realm's farmland")

        # ---- theme 3: a fey hinterland --------------------------------
        if "fey" in chosen:
            seat = emit("feywood", fey_score,
                        R * 0.85, theme="fey",
                        note="deep old forest, remote from any hearth")
            if seat is not None:
                emit("skyland", smoothstep(0.010, 0.05, slope)
                     * smoothstep(700.0, 2600.0, elev) * L
                     * smoothstep(1800.0, 200.0, self._dist_from(seat)),
                     R * 0.42, theme="fey", warp=R * 0.2,
                     note="hanging above the broken highland beside the wood")
            self.themes.append("a fey hinterland and the isles above it")

        # ---- theme 4: one ocean horror --------------------------------
        if "ocean" in chosen:
            seat = emit("maelstrom", ocean_score,
                        R * 0.35, marine=True, warp=R * 0.15, theme="ocean",
                        note="turning in deep water far from any shore")
            if seat is not None:
                shelf = (~L) & (elev > -240.0)
                emit("sunken", shelf * smoothstep(2200.0, 200.0, self._dist_from(seat)),
                     R * 0.45, marine=True, theme="ocean",
                     note="drowned ruins on the nearest shelf to the whirlpool")
            self.themes.append("a maelstrom and the coast it drowned")

        # ---- theme 5: a frozen reach ---------------------------------
        if "frost" in chosen:
            emit("frostbound", frost_score, R * 0.9,
                 theme="frost", note="anchored on ground already below freezing")
            self.themes.append("a frostbound reach")

        # ---- one fungal wood, if the climate offers somewhere ---------
        if "fungal" in chosen:
            emit("fungal", fungal_score,
                 R * 0.6, theme="fungal",
                 note="hot, wet, poorly drained ground under a closed canopy")
            self.themes.append("a fungal wood in the wet tropics")

        self.id_map = idx
        self.intensity = np.clip(inten, 0.0, 1.0)
        self.leylines = self._leylines()
        return self

    def _dist_from(self, at):
        j, i = at
        if getattr(self.g, "plane", False):
            return np.hypot(*self.g.offsets_km(self.g.x_km[i], self.g.y_km[j]))
        p = self.g.xyz[j, i]
        return np.arccos(np.clip(np.einsum("ijk,k->ij", self.g.xyz, p), -1, 1)) \
            * self.g.radius_km

    # ------------------------------------------------------------------

    def _leylines(self):
        """
        Connect the magical sites into a network.

        A minimum spanning tree rather than every-pair: it links the whole set
        with no redundant crossings, which is what makes a ley network read as a
        network instead of a scribble.
        """
        g = self.g
        nodes = [(r["lat"], r["lon"]) for r in self.regions]
        themes = [r.get("theme") for r in self.regions]
        if len(nodes) < 2:
            return []
        if getattr(g, "plane", False):
            return self._sheet_leylines(nodes, themes)
        pts = []
        for lat, lon in nodes:
            la, lo = np.deg2rad(lat), np.deg2rad(lon)
            pts.append([np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)])
        pts = np.array(pts)
        n = len(pts)

        d = np.arccos(np.clip(pts @ pts.T, -1, 1)) * g.radius_km
        np.fill_diagonal(d, np.inf)

        inside = [0]
        outside = list(range(1, n))
        edges = []
        while outside:
            best = None
            for a in inside:
                for b in outside:
                    if best is None or d[a, b] < best[0]:
                        best = (d[a, b], a, b)
            _, a, b = best
            edges.append((a, b))
            inside.append(b)
            outside.remove(b)

        lines = []
        for a, b in edges:
            # A leyline between unrelated themes is a graph overlay, not a myth.
            if themes[a] and themes[b] and themes[a] != themes[b]:
                continue
            if d[a, b] > self.cfg.leyline_max_km:
                continue
            # Slerp, so the line is a great-circle arc rather than a straight
            # segment in a distorted projection.
            va, vb = pts[a], pts[b]
            omega = np.arccos(np.clip(np.dot(va, vb), -1, 1))
            if omega < 1e-6:
                continue
            ts = np.linspace(0, 1, 48)
            arc = (np.sin((1 - ts)[:, None] * omega) * va
                   + np.sin(ts[:, None] * omega) * vb) / np.sin(omega)
            arc /= np.linalg.norm(arc, axis=1, keepdims=True)
            lat = np.rad2deg(np.arcsin(np.clip(arc[:, 2], -1, 1)))
            lon = np.rad2deg(np.arctan2(arc[:, 1], arc[:, 0]))
            lines.append(np.stack([lat, lon], axis=-1))
        return lines

    def _sheet_leylines(self, nodes, themes):
        """:meth:`_leylines` on a flat world's sheet: the same spanning tree,
        measured and drawn straight. Frame degrees are a linear position on
        the sheet (world/planar_grid.py), so a straight line between two
        sites is a straight run of (lat, lon) points. A torus's lines stay
        inside the sheet rather than crossing its seam."""
        g = self.g
        x, y = g.frame_point(np.array([lat for lat, _lon in nodes]),
                             np.array([lon for _lat, lon in nodes]))
        d = np.hypot(x[:, None] - x[None, :], y[:, None] - y[None, :])
        np.fill_diagonal(d, np.inf)
        inside, outside, edges = [0], list(range(1, len(nodes))), []
        while outside:
            _, a, b = min((d[a, b], a, b) for a in inside for b in outside)
            edges.append((a, b))
            inside.append(b)
            outside.remove(b)
        lines = []
        ts = np.linspace(0, 1, 48)[:, None]
        for a, b in edges:
            if themes[a] and themes[b] and themes[a] != themes[b]:
                continue
            if d[a, b] > self.cfg.leyline_max_km:
                continue
            start, end = np.array(nodes[a], dtype=float), np.array(nodes[b], dtype=float)
            lines.append(start + (end - start) * ts)
        return lines
