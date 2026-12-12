"""A sparse local sample around the home system, in the sky catalogue's frame.

Distances are in light years. Only the optional night-sky overlay reads these
edits. Existing sky products, build inputs and constellation ids stay intact.
"""
from collections import Counter
import json
import math
from pathlib import Path
import random
import re

import numpy as np

from . import sky_observatory as sky
from .freshness import digest, input_stamp
from .manifest import atomic_write_json

FILE = "stellar_neighbourhood.json"
RADIUS = 50
DENSITY = .1
SAMPLE = 1 / 1000
PARSEC_LY = 3.26156
LIMIT = 6.5
MAX_ADDED = 32
# Fictional population weights and representative absolute visual magnitudes.
# D is a cooling white dwarf, L a brown dwarf. Unresolved pairs combine flux.
CLASSES = {"M": (70, 12.1), "K": (13, 6.8), "G": (7, 4.8), "F": (3, 3.4),
           "A": (1, 1.2), "D": (5, 12.8), "L": (1, 19.)}
BINARY_RATE = .26
WORDS = ("amber", "winter", "river", "summer", "gold", "stone", "silver", "sky",
         "forest", "storm", "snow", "mountain", "night", "sea", "sun", "wind")


def apparent(absolute, ly):
    """Distance modulus without extinction. Absolute magnitude is at 10 pc."""
    return absolute + 5 * math.log10(ly / (10 * PARSEC_LY))


def combined(first, second):
    return first - 2.5 * math.log10(1 + 10**(.4 * (first - second)))


def population(seed):
    """Uniform by volume. Count systems once and both components as stars."""
    rng = random.Random(f"neighbours:{seed}")
    expected = DENSITY * SAMPLE * 4 * math.pi / 3 * RADIUS**3 / (1+BINARY_RATE)
    count = round(expected) + rng.randint(-7, 7)
    for i in range(count):
        kind = rng.choices(tuple(CLASSES), [v[0] for v in CLASSES.values()])[0]
        absolute = CLASSES[kind][1] + rng.uniform(-.8, .8)
        companion = None
        if rng.random() < BINARY_RATE:
            companion = rng.choices(("M", "K", "G", "D"), (79, 12, 5, 4))[0]
            absolute = combined(absolute, CLASSES[companion][1])
        yield dict(id=f"s{i}", kind=kind, companion=companion, absolute=absolute,
                   ly=RADIUS * rng.uniform(.00005, 1)**(1/3), ra=rng.uniform(0, 360),
                   dec=math.degrees(math.asin(rng.uniform(-1, 1))))


def _align(rows, catalogue):
    """Give visible systems real catalogue directions, never a second star
    near the first. Preserve distance and infer absolute brightness from the
    nearest available apparent magnitude. Anchor one luminous neighbour to
    an existing named bright star when possible, adjusting its distance."""
    ids = range(len(catalogue["vectors"]))
    available = set(ids)
    mags = catalogue["magnitudes"]
    named = [i for i in sorted(available) if ids[i] in catalogue["named"]]
    from .sky_constellations import radec
    ra, dec = radec(catalogue["vectors"])
    brightest = min(rows, key=lambda r: apparent(r["absolute"], r["ly"]))
    for row in sorted(rows, key=lambda r: apparent(r["absolute"], r["ly"])):
        m = apparent(row["absolute"], row["ly"])
        if m > LIMIT or not available:
            continue
        i = min(available, key=lambda i: (abs(mags[i]-m), i))
        if row is brightest and named:
            anchor = min(named, key=lambda k: abs(mags[k]-m))
            ly = row["ly"] * 10**((mags[anchor]-m)/5)
            if 2 <= ly <= RADIUS:
                i = anchor
                row["ly"] = float(ly)
                m = mags[i]
        # Never force a very close or exceptional neighbour onto a poor
        # match. It will appear as an extra point in the opt-in layer.
        if abs(mags[i]-m) > .25:
            continue
        available.remove(i)
        row.update(catalogue_id=ids[i], ra=float(ra[i]), dec=float(dec[i]),
                   absolute=float(row["absolute"] + mags[i]-m))


def _names(world_dir, seed, rows, catalogue):
    from .calendar_designer import _Namer, cultures
    spoken = Counter(c["language"] for c in cultures(world_dir) if c.get("language"))
    language = spoken.most_common(1)[0][0] if spoken else None
    with _Namer(world_dir, language, ("nearby", seed)) as namer:
        namer.used.update(s["name"].lower() for s in catalogue["named"].values())
        for i, row in enumerate(rows):
            known = catalogue["named"].get(row.get("catalogue_id"))
            if known:
                row["name"] = known["name"]
            elif apparent(row["absolute"], row["ly"]) <= LIMIT:
                words = [WORDS[i % len(WORDS)], ("star", "light", "eye", "fire")[i // len(WORDS)]]
                row["name"] = namer.word(words, " ".join(words).title())["name"]
            else:
                row["name"] = f"NS {i+1:02}"


def _text(value, length, required=False):
    if not isinstance(value, str) or len(value) > length or (required and not value.strip()) or any(
            ord(c) < 32 and (required or c != "\n") for c in value):
        raise ValueError("Check the star name and note.")
    return value.strip()


def _properties(row):
    if not isinstance(row.get("inhabited", False), bool):
        raise ValueError("Check the star name and note.")
    return {"name":_text(row["name"], 80, True), "note":_text(row.get("note", ""), 1000),
            "inhabited":row.get("inhabited", False)}


def clean(edits):
    """Only author overrides travel with a world. A removed neighbour never
    deletes a point from the independent constellation catalogue."""
    if not isinstance(edits, dict) or len(edits) > 60 + MAX_ADDED:
        raise ValueError("Check the star list.")
    out = {}
    added = 0
    for key, row in edits.items():
        if not isinstance(key, str) or not re.fullmatch(r"[sa][0-9]{1,8}", key):
            raise ValueError("Check the star list.")
        if row is None and key.startswith("s"):
            out[key] = None
            continue
        if not isinstance(row, dict) or "name" not in row:
            raise ValueError("Check the star list.")
        entry = _properties(row)
        if key.startswith("a"):
            added += 1
            if added > MAX_ADDED or row.get("kind") not in tuple(CLASSES) or row.get("companion") not in (None, *CLASSES):
                raise ValueError("Check the star list.")
            entry.update(kind=row["kind"], companion=row.get("companion"),
                         ly=sky.number(row.get("ly"), .1, RADIUS, "ly"),
                         ra=sky.number(row.get("ra"), 0, 360, "ra"),
                         dec=sky.number(row.get("dec"), -90, 90, "dec"))
        if set(row) - set(entry):
            raise ValueError("Check the star list.")
        out[key] = entry
    return out


def revision(world_dir):
    return digest((sky.revision(world_dir), input_stamp(world_dir, (FILE, "world_names.generated.json"))))


def systems(world_dir, cfg, setup, catalogue, edits):
    rows = list(population(cfg.seed))
    # Pick identities before any constellation edits. Moving a sky point
    # then moves its system, never all neighbours to the next nearest point.
    generated = sky.generated_sky(cfg, setup)
    _align(rows, generated)
    _names(world_dir, cfg.seed, rows, generated)
    from .sky_constellations import radec
    ra, dec = radec(catalogue["vectors"])
    indices = {ref:i for i,ref in enumerate(catalogue["ids"])}
    found = []
    for row in rows:
        if "catalogue_id" in row:
            index = indices.get(row["catalogue_id"])
            if index is None:
                continue
            if catalogue["edited"][index]:
                m = float(catalogue["magnitudes"][index])
                row.update(ra=float(ra[index]), dec=float(dec[index]), absolute=m-apparent(0, row["ly"]))
        change = edits.get(row["id"], {})
        if change is not None:
            found.append({**row, "note":"", "inhabited":False, **change})
    for key, entry in sorted(edits.items()):
        if key.startswith("a"):
            absolute = CLASSES[entry["kind"]][1]
            if entry["companion"]:
                absolute = combined(absolute, CLASSES[entry["companion"]][1])
            found.append(dict(entry, id=key, absolute=absolute))
    for row in found:
        m = apparent(row["absolute"], row["ly"])
        row.update(magnitude=round(m, 2), visible=m <= LIMIT)
    return found


def _read(world_dir):
    path = Path(world_dir) / FILE
    return clean(json.loads(path.read_text(encoding="utf8"))) if path.exists() else {}


def read(world_dir):
    from .orrery_editor import proposed_setup
    from .orbit import spectral_class
    from .sky_constellations import read as read_figures
    stamp = revision(world_dir)
    cfg, setup = sky._saved_sky(world_dir)
    if cfg.world_shape != "globe":
        raise ValueError("Only a globe has an orrery: its sun does not circle a plane or a disc.")
    named = sky.named_setup(world_dir, cfg, setup)
    catalogue = sky.authored_sky(cfg, named, read_figures(world_dir))
    model = proposed_setup(cfg, setup)["system"]
    first, second = model["primary"], model.get("companion")
    home = dict(id="home", name=first["name"], kind=spectral_class(first["temperature_k"]),
                companion=spectral_class(second["temperature_k"]) if second else None, ly=0, ra=0, dec=0)
    edits = _read(world_dir)
    rows = systems(world_dir, cfg, named, catalogue, edits)
    if stamp != revision(world_dir):
        raise sky.StaleSky("Sky inputs changed; reopen the explorer before saving")
    return dict(revision=stamp, home=home, systems=rows, edits=edits, radius=RADIUS,
                classes={k:v[1] for k,v in CLASSES.items()}, parsec=PARSEC_LY, limit=LIMIT, max_added=MAX_ADDED)


def save(world_dir, body):
    if not isinstance(body, dict) or "edits" not in body:
        raise ValueError("Check the star list.")
    edits = clean(body["edits"])
    # Validate the target and any existing sidecar before replacing it.
    current = read(world_dir)
    valid = set(current["edits"]) | {row["id"] for row in current["systems"]}
    if any(k.startswith("s") and k not in valid for k in edits):
        raise ValueError("Check the star list.")
    if revision(world_dir) != body.get("revision"):
        raise sky.StaleSky("Sky inputs changed; reopen the explorer before saving")
    path = Path(world_dir) / FILE
    if edits:
        atomic_write_json(str(path), edits)
    else:
        path.unlink(missing_ok=True)
    return read(world_dir)


def overlay(world_dir, cfg, setup, catalogue):
    """Apply labels to this transient read only, before precession and the
    horizon transform. Added visible points use the same coordinate frame."""
    rows = systems(world_dir, cfg, setup, catalogue, _read(world_dir))
    extras = []
    for row in rows:
        if not row["visible"]:
            continue
        key = row.get("catalogue_id")
        if key is None:
            key = "near-" + row["id"]
            extras.append(sky.unit(row["dec"], row["ra"]))
            catalogue["ids"].append(key)
            catalogue["colours"].append(None)
            catalogue["magnitudes"] = np.append(catalogue["magnitudes"], row["magnitude"])
        catalogue["named"][key] = dict(name=row["name"], meaning="", nearby=True)
    if extras:
        catalogue["vectors"] = np.concatenate((catalogue["vectors"], extras))
