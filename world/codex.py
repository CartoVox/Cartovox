"""
Obsidian-Ready World Compendium & Vault Generator.

Takes structured lore from the Lore Forge and builds an interconnected
markdown wiki folder. The downloadable zip is packed from that folder when it
is asked for (``pack_codex_vault``), so it always carries the author's latest
notes and a world does not keep a second copy of its vault on disk.
"""

import contextlib
import json
import html
import hashlib
import io
import os
import re
import threading
import unicodedata
import zipfile
from collections import OrderedDict
from collections.abc import Mapping
from typing import Any, Dict, Tuple
from urllib.parse import quote

from .allocator import release_freed_blocks
from .analysis import (CONTINENT_MIN_AREA_KM2, ISLAND_MIN_AREA_KM2,
                       landmass_counts)
from .lore import to_the_sea
from .lore_status import ensure_lore_field_status, lore_value, field_status, trade_section
from .names import resolve_hearth_display_names
from .government_reading import markdown_lines as government_markdown_lines
from .physiography import region_details
from .political_presentation import NO_REALMS_YET, resolve_political_presentation
from .windows_safe import atomic_write_bytes, rename_path, replacing, windows_safe_name


def build_codex_vault(out_dir: str, lore: Dict[str, Any], stats: Dict[str, Any]) -> str:
    """
    Construct the Obsidian-ready vault without touching author-owned pages.

    Generated pages live under ``codex/_generated``.  Anything the author puts
    elsewhere in ``codex`` is outside the generator's ownership and survives
    every rebuild.  Older versions deleted the complete vault here, which made
    the advertised writing workflow unsafe.

    Returns the path to the vault folder (``codex/``).
    """
    lore = ensure_lore_field_status(lore)
    presentation = resolve_political_presentation(out_dir, lore, stats)
    codex_dir = os.path.join(out_dir, "codex")
    os.makedirs(codex_dir, exist_ok=True)
    generated_dir = os.path.join(codex_dir, "_generated")
    # Only the explicitly generated namespace may be replaced.  Never widen
    # this target to ``codex_dir``: that directory belongs to the author.
    # It is drawn over in place: each page is written only where its text
    # changed (``_page``), and whatever this build did not write is taken
    # away after it (``_take_away_unwritten``), which leaves the folder as
    # emptying it first did.
    # A page already on disk may include safe-name links, imported
    # paragraphs and a lore index. Compare the finished page, never expose
    # the intermediate version without those additions to a live vault.
    with _finishing_pages():
        _build.written, _build.made = set(), set()
        try:
            _draw_vault(out_dir, lore, stats, presentation, codex_dir, generated_dir)
        finally:
            _build.written = _build.made = None

        # 13b. A page filed under another name than its own (a realm called Aux
        #      is "Aux (realm)"): every link to it points at its file. Before the
        #      author's vault edits, which were made on the pages as linked.
        relink_folder(generated_dir, renamed_pages(generated_dir))

        # 14. Edits the author made to these pages in Obsidian and brought back
        #     (world/vault_sync.py), laid on the pages just drawn. Last, so every
        #     page they may touch exists.
        from .vault_sync import apply_page_edits
        apply_page_edits(out_dir)

        # 15. The author's own lore by category, and the lore of the whole world
        #     on the Overview (world/lore_scope.py). Nothing is written for a
        #     world with none, which is every world as it is generated.
        from .lore_scope import write_vault_index
        write_vault_index(out_dir)

    # 10. Save JSON database
    _write_lore(os.path.join(out_dir, "world_lore.json"), lore)
    from .obsidian_kit import document_written
    document_written(os.path.join(out_dir, "world_lore.json"), lore)

    # 11. Worlds built before the vault was packed on request kept a zipped
    #     second copy beside the folder. It is stale from here on.
    legacy_zip = os.path.join(out_dir, LEGACY_VAULT_ZIP)
    if os.path.isfile(legacy_zip):
        os.remove(legacy_zip)

    # The pages and the lore file were built as large strings, freed now; on
    # macOS they stay resident until released (world/allocator.py).
    release_freed_blocks()
    return codex_dir


#: The pages one build of the vault wrote (``_page``, ``_copy_media``) and
#: the folders it made (``_folder``), so that it can take away the rest.
_build = threading.local()

# Digests only: retaining every rendered page's text would grow with worlds.
# A file edited, replaced or removed outside the generator loses its stamp
# and is read again before deciding whether it needs to be written.
_PAGE_READS: OrderedDict = OrderedDict()
_PAGE_READS_LOCK = threading.Lock()


def _remember_page(path: str, stamp: tuple, digest: bytes) -> None:
    if stamp[0] in ("missing", "unreadable"):
        return
    with _PAGE_READS_LOCK:
        _PAGE_READS[path] = (stamp, digest)
        _PAGE_READS.move_to_end(path)
        while len(_PAGE_READS) > 16384:
            _PAGE_READS.popitem(last=False)


def _note_written(path: str) -> None:
    written = getattr(_build, "written", None)
    if written is not None:
        written.add(os.path.abspath(path))


def _folder(path: str) -> None:
    """``os.makedirs`` for a folder of the generated vault."""
    os.makedirs(path, exist_ok=True)
    made = getattr(_build, "made", None)
    if made is not None:
        made.add(os.path.abspath(path))


@contextlib.contextmanager
def _finishing_pages():
    from .manifest import atomic_write_text_if_changed
    previous = getattr(_build, "pending", None)
    _build.pending = {}
    try:
        yield
        for path, text in _build.pending.items():
            # Imported deletions and stale-page cleanup take precedence.
            if os.path.isfile(path):
                atomic_write_text_if_changed(path, text)
    finally:
        _build.pending = previous


def generated_text(path):
    pending = getattr(_build, "pending", None)
    if pending is not None and os.path.abspath(path) in pending:
        return pending[os.path.abspath(path)]
    with open(path, encoding="utf-8") as handle:
        return handle.read()


def finish_asset(path, body):
    """Existing Markdown can still receive links, binary media is final."""
    pending = getattr(_build, "pending", None)
    if pending is not None and path.endswith(".md") and os.path.isfile(path):
        pending[os.path.abspath(path)] = body.decode("utf-8")
    else:
        atomic_write_bytes(path, body)


def finish_page(path, text):
    from .manifest import atomic_write_text_if_changed
    pending = getattr(_build, "pending", None)
    if pending is not None and os.path.isfile(path):
        pending[os.path.abspath(path)] = text
    else:
        atomic_write_text_if_changed(path, text)


@contextlib.contextmanager
def _page(path: str):
    """A generated page, written only when its text is not already the file's.

    Every lore save draws the whole vault again, a thousand pages on a
    Sketch world, and nearly all come out as they were. A matching content
    digest and file stamp avoid reading those pages again; changed pages
    are compared with disk before writing. Unchanged pages keep their stamps.
    """
    buffer = io.StringIO()
    yield buffer
    text = buffer.getvalue()
    _note_written(path)
    # Read as written: "\n" is the platform's line ending in the file.
    expected = text if os.linesep == "\n" else text.replace("\n", os.linesep)
    from .freshness import stat_stamp
    key = os.path.abspath(path)
    stamp = stat_stamp(path)
    digest = hashlib.sha256(expected.encode("utf-8")).digest()
    with _PAGE_READS_LOCK:
        held = _PAGE_READS.get(key)
        if held is not None and held == (stamp, digest):
            _PAGE_READS.move_to_end(key)
            return
    try:
        with open(path, encoding="utf-8", newline="") as handle:
            if handle.read() == expected:
                if stat_stamp(path) == stamp:
                    _remember_page(key, stamp, digest)
                return
    except (OSError, UnicodeDecodeError):
        pass
    pending = getattr(_build, "pending", None)
    if pending is not None and key.endswith(".md") and os.path.isfile(path):
        pending[key] = text
    else:
        atomic_write_bytes(path, expected.encode("utf-8"))


#: The division pages (world/division_pages.py) are written and filed alike.
vault_page = _page
vault_folder = _folder


def _copy_media(source: str, target: str) -> Tuple[int, str]:
    """``shutil.copyfile`` unless ``target`` already holds those bytes;
    returns their length and SHA-256.

    A copy this process made or found equal is not read again while
    neither file's stamp has moved since (``_MEDIA``)."""
    from .freshness import stat_stamp
    _note_written(target)
    stamps = (stat_stamp(source), stat_stamp(target))
    held = _MEDIA.get(os.path.abspath(target))
    if held is not None and held[0] == stamps:
        return held[1]
    with open(source, "rb") as handle:
        data = handle.read()
    same = False
    try:
        if os.path.getsize(target) == len(data):
            with open(target, "rb") as handle:
                same = handle.read() == data
    except OSError:
        pass
    if not same:
        atomic_write_bytes(target, data)
    found = (len(data), hashlib.sha256(data).hexdigest())
    _MEDIA.pop(os.path.abspath(target), None)
    _MEDIA[os.path.abspath(target)] = ((stat_stamp(source), stat_stamp(target)), found)
    while len(_MEDIA) > 512:
        _MEDIA.pop(next(iter(_MEDIA)))
    return found


#: Vault media last copied or found equal: target -> ((source stamp,
#: target stamp), (bytes, sha256)).
_MEDIA: Dict[str, Tuple[tuple, Tuple[int, str]]] = {}


def _page_key(path: str) -> str:
    """A path as a folder that ignores case and Unicode form sees it."""
    return unicodedata.normalize("NFC", path).casefold()


def _take_away_unwritten(generated_dir: str) -> None:
    """Remove every file this build did not write and every folder it left
    empty and did not make: the folder as emptying it before the build
    left it.

    A page whose name changed only in case (a realm "Aux" written over an
    old "aux.md") is renamed rather than removed where the disk ignores
    case, since writing it went into the old file.
    """
    written, made = _build.written, _build.made
    folded = {_page_key(path): path for path in written}
    root = os.path.abspath(generated_dir)
    for base, _dirs, files in os.walk(root, topdown=False):
        present = set(files)
        for name in files:
            path = os.path.join(base, name)
            if path in written:
                continue
            twin = folded.get(_page_key(path))
            if twin is not None and os.path.dirname(twin) == base \
                    and os.path.basename(twin) not in present:
                interim = path + ".case"
                rename_path(path, interim)
                rename_path(interim, twin)
                continue
            os.remove(path)
        if base != root and base not in made and not os.listdir(base):
            os.rmdir(base)


def refresh_settlement_pages(world_dir, lore, stats):
    """Republish the city pages after a settlement edit, including imported author edits."""
    generated = os.path.join(world_dir, "codex", "_generated")
    if not os.path.isdir(generated):
        return
    presentation = resolve_political_presentation(world_dir, lore, stats)
    with _finishing_pages():
        _draw_vault(world_dir, lore, stats, presentation, os.path.dirname(generated), generated,
                    cities_only=True)
        relink_folder(os.path.join(generated, "cities"), renamed_pages(generated))
        from .vault_sync import apply_page_edits
        apply_page_edits(world_dir)


def _draw_vault(out_dir: str, lore: Dict[str, Any], stats: Dict[str, Any],
                presentation: Dict[str, Any], codex_dir: str, generated_dir: str, *, cities_only=False) -> None:
    """Every page the generator owns, under ``codex/_generated``."""
    _folder(generated_dir)

    # Subdirectories
    realms_dir = os.path.join(generated_dir, "realms")
    cultures_dir = os.path.join(generated_dir, "cultures")
    poi_dir = os.path.join(generated_dir, "places_of_power")
    geo_dir = os.path.join(generated_dir, "geography")
    cities_dir = os.path.join(generated_dir, "cities")
    lands_dir = os.path.join(generated_dir, "lands")
    novels_dir = os.path.join(generated_dir, "novels")

    for d in (realms_dir, cultures_dir, poi_dir, geo_dir, cities_dir,
              lands_dir):
        _folder(d)

    world_name = lore.get("world_name", "The Realm")
    culture_pages = _culture_page_targets(lore.get("cultures", []))
    physiography = _load_physiography(out_dir)
    natural_regions = [
        row for row in (physiography.get("regions") or [])
        if isinstance(row, dict) and row.get("id")
    ]
    land_pages = _land_page_targets(natural_regions)
    natural_region_links = stats.get("natural_region_links") or {}
    if natural_regions and not natural_region_links:
        from .handbook import load_saved_natural_region_links
        natural_region_links = load_saved_natural_region_links(
            out_dir, natural_regions, stats.get("cradles") or [],
            stats.get("secondary_centres") or [])
    settlement_lands = _settlement_land_pages(
        natural_region_links, land_pages)
    media = _collect_vault_media(out_dir, generated_dir, stats)
    # A world divided deeper than its provinces: read once, for the Overview,
    # the settlement pages and the division pages alike. Empty otherwise.
    from .division_pages import vault_divisions, write_division_pages
    divided = vault_divisions(out_dir, lore, stats)

    # 11. City stubs — one page per settlement, so every [[Capital]] link
    #     in the vault resolves to a place you can write.
    _write_city_files(
        cities_dir, lore, stats, culture_pages, settlement_lands, media,
        divided.get("chains"),
        {str(r.get("id")) for r in presentation["detailed_realms"]})

    if cities_only:
        return

    # 1. Overview.md
    _write_overview(
        generated_dir, world_name, lore, stats, culture_pages, presentation,
        land_pages, divisions=divided.get("deeper") or 0)
    if presentation["compact_realms"]:
        _write_other_polities(
            generated_dir, world_name, presentation["compact_realms"],
            culture_pages)

    # 2. Author_Questions.md — measured decisions, never generated answers.
    has_realms = bool(lore.get("realms"))
    _write_author_questions(
        generated_dir, world_name, lore.get("author_questions", []), has_realms)

    # 3. Timeline.md
    _write_timeline(generated_dir, world_name, lore.get("timeline", []))

    # 4. Religions.md
    _write_religions(generated_dir, world_name, lore.get("religions", []),
                     has_realms)

    # 5. Trade_and_Economy.md
    _write_trade(generated_dir, world_name, lore.get("trade", {}), lore.get("markets") or [],
                 cities=(stats.get("names") or {}).get("cities") or {},
                 town_specialties=lore.get("town_specialties") or {},
                 coins=_realm_coins(out_dir, lore, stats, presentation["detailed_realms"]))

    # 6. Story_Hooks.md
    _write_story_hooks(generated_dir, world_name, lore.get("story_hooks", []),
                       has_realms)

    # 6b. Diplomacy.md: the relations table, by stance.
    _write_diplomacy(generated_dir, world_name, lore,
                     bool(presentation["compact_realms"]))

    # 7. Realms files
    points = _settlement_points(stats)
    blazons = {str(row.get("id")): row.get("blazon") for row in stats.get("arms") or []}
    realm_files: set = set()
    # Resolve slug collisions by permanent identity, never by presentation
    # rank. A changed population should not exchange two pages' filenames.
    for r in sorted(presentation["detailed_realms"], key=_page_order):
        arms_path = media.get(f"arms:{r.get('id')}")
        flag_path = media.get(f"flags:{r.get('id')}")
        _write_realm_file(
            realms_dir, r, lore, culture_pages,
            _land_links_for_realm(
                r, stats, land_pages, natural_region_links),
            arms=({"path": f"../{arms_path}", "blazon": blazons.get(str(r.get("id")))}
                  if arms_path else None),
            flag=({"path": f"../{flag_path}"} if flag_path else None),
            taken=realm_files, points=points,
            aliases=_stem_aliases(r["name"], etymology_for(stats, "realms", _realm_key(r))))

    # 8. Cultures files
    realm_of_culture = {}
    for r in presentation["detailed_realms"]:
        realm_of_culture.setdefault(str(r.get("culture_id") or ""), r)
    for index, c in enumerate(lore.get("cultures", [])):
        _write_culture_file(cultures_dir, c, culture_pages["by_index"][index],
                            realm_of_culture.get(str(c.get("id") or "")), points)

    # 9. Places of Power files
    power_files: set = set()
    for p in sorted(lore.get("places_of_power", []), key=_page_order):
        _write_poi_file(poi_dir, p, power_files)

    # 10. Geography files
    _write_geography_files(geo_dir, stats, lore)

    # 10b. Tongues — what the names on the map are built from.
    _write_tongues_file(generated_dir, world_name, stats)
    from .lineages import build as build_lineages
    _write_lineages_file(generated_dir, lore.get("lineages") or build_lineages(lore, stats.get("names")))

    # 11b. Lands — one measured page per saved natural region. The generated
    #      namespace is safe to replace; author-owned notes remain outside it.
    _write_lands_index(generated_dir, world_name, natural_regions, land_pages)
    _write_land_files(
        lands_dir, natural_regions, land_pages, lore, stats, presentation,
        natural_region_links, publication_dir=out_dir)

    # 11c. Divisions — a page per province and per county, barony and so on,
    #      only in a world divided deeper than its provinces.
    write_division_pages(generated_dir, out_dir, lore, stats, divided)

    # 12. Author's own notes, if the override layer carries any.
    _write_author_notes(generated_dir, lore.get("author_notes") or {},
                        lore.get("author_questions") or [], lore.get("author_note_meta") or {})

    # 13. Novel scaffold — a starting point for the book series — and the
    #     author's own continuity log beside the generated namespace.
    _write_novel_scaffold(novels_dir, world_name, lore)
    _ensure_continuity_log(codex_dir)

    # 13a. The Obsidian kit (world/obsidian_kit.py): the Leaflet map page,
    #      Calendarium calendars and the bestiary's statblocks, kept as
    #      pages this build wrote.
    from .obsidian_kit import write_kit
    for relative in write_kit(out_dir, fresh=True)["files"]:
        _note_written(os.path.join(generated_dir, *relative.split("/")))

    # 13a'. The Sky folder (world/sky_lore.py): a page each constellation and
    #       the night sky's with its chart, kept as pages this build wrote.
    from .sky_lore import VAULT_DIR, write_vault_pages
    for name in write_vault_pages(out_dir):
        _note_written(os.path.join(generated_dir, VAULT_DIR, name))

    # 13b. What the last build wrote and this one did not.
    from .lore_scope import VAULT_INDEX
    _note_written(os.path.join(generated_dir, VAULT_INDEX))
    _take_away_unwritten(generated_dir)


def _write_lore(path: str, lore: Dict[str, Any]) -> None:
    """Replace ``world_lore.json`` whole, never truncate it in place.

    The applied lore is read by every panel while the Compendium is drawn,
    so it is written to a temporary file of its own and renamed over the
    saved one. The bytes are those ``json.dump(lore, f, indent=2)`` always
    wrote, so no world's file changes merely by being saved this way.

    A file that already holds exactly these bytes is left as it is
    (``atomic_write_text_if_changed``): a lore save writes the lore before
    the vault is drawn, and the vault wrote the same 6 MB again.
    """
    from .manifest import atomic_write_text_if_changed
    atomic_write_text_if_changed(path, json.dumps(lore, indent=2))


LEGACY_VAULT_ZIP = "codex_vault.zip"
VAULT_CACHE = os.path.join(".export-cache", "obsidian_vault.zip")


def _rebuild_generated_pages(world_dir: str) -> None:
    """Redraw ``codex/_generated`` from the saved lore when it is missing.

    The generated namespace is display cache (the storage cleaner may remove
    it); the applied lore and the world summary it was drawn from are kept.
    """
    def _read(name: str) -> Dict[str, Any]:
        try:
            with open(os.path.join(world_dir, name), encoding="utf-8") as handle:
                value = json.load(handle)
        except (OSError, ValueError):
            return {}
        return value if isinstance(value, dict) else {}

    # The lore is read, extended and written back: hold the lock an author's
    # edit saves under, so a rename cannot land between the read and the write.
    from .document_lock import document_lock
    with document_lock(world_dir):
        lore = _read("world_lore.json")
        if not lore:
            raise FileNotFoundError("This world has no saved lore to build a vault from.")
        build_codex_vault(world_dir, lore, _read("world_summary.json"))


def pack_codex_vault(world_dir: str, target: str | None = None) -> str:
    """Zip ``codex/`` as it is now and return the archive's path.

    Paths inside the archive start with ``Compendium/`` (``VAULT_FOLDER``), the
    folder the author unzips. Files are added in sorted order so two packs of
    the same folder list their pages the same way. The last entry is the
    export record (``Compendium/.cartovox/vault-export.json``): what each
    file was as it left, so an edited copy can come back
    (world/vault_sync.py). The sync's own folder stays out of the vault.
    """
    from .vault_sync import MANIFEST_IN_ZIP, VAULT_FOLDER, record_export, vault_files
    codex_dir = os.path.join(world_dir, "codex")
    from .data_sheets import ensure, available
    embedded = os.path.join(codex_dir, '_generated', 'assets')
    need = [name for name in ('01_relief.png', '02_biomes.png')
            if not os.path.isfile(os.path.join(embedded, name)) and available(world_dir, name)]
    for name in need:
        ensure(world_dir, name)
    if need or not os.path.isdir(os.path.join(codex_dir, "_generated")):
        _rebuild_generated_pages(world_dir)
    # A category or scope changed in the Compendium rebuilds nothing, so the index
    # of the author's lore is brought up to date as the vault leaves.
    from .lore_scope import write_vault_index
    write_vault_index(world_dir)
    # Calendars and creatures change without a rebuild: the kit's files
    # whose drawing changed are drawn again as the vault leaves.
    from .obsidian_kit import write_kit
    write_kit(world_dir)
    # The author's own regions, each a Lands page (world/own_regions.py).
    from .own_regions import write_vault_pages
    write_vault_pages(world_dir)
    # The constellations and the night sky, with its chart (world/sky_lore.py).
    from .sky_lore import write_vault_pages as write_sky_pages
    write_sky_pages(world_dir)
    target = target or os.path.join(world_dir, VAULT_CACHE)
    os.makedirs(os.path.dirname(target), exist_ok=True)
    with replacing(target) as temporary:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_DEFLATED) as zipf:
            for relative, full in vault_files(world_dir):
                zipf.write(full, f"{VAULT_FOLDER}/{relative}")
            zipf.writestr(MANIFEST_IN_ZIP, record_export(world_dir))
    return target


def _collect_vault_media(out_dir: str, generated_dir: str, stats: dict) -> dict:
    """Bundle only referenced core maps and city plans; never invent a link.

    Atlas plates retain their own export. The manifest describes the actual
    media in this vault, including absent/deferred maps, with file hashes.
    """
    wanted = [("relief", "01_relief.png"), ("biomes", "02_biomes.png")]
    for plan in stats.get("city_plans") or []:
        relative = str(plan.get("path") or "").replace("\\", "/")
        parts = relative.split("/")
        # Kept as WebP (world/sheet_files.py), which Obsidian shows as it is.
        if len(parts) != 2 or parts[0] != "city_plans" or not parts[1].endswith((".png", ".webp")):
            continue
        wanted.append((str(plan.get("key")), relative))
    media, records, missing = {}, [], []
    root = os.path.realpath(out_dir)
    for key, relative in wanted:
        source = os.path.realpath(os.path.join(out_dir, relative))
        if not source.startswith(root + os.sep) or not os.path.isfile(source):
            missing.append(relative)
            continue
        target_relative = "assets/" + relative
        target = os.path.join(generated_dir, target_relative)
        _folder(os.path.dirname(target))
        size, digest = _copy_media(source, target)
        media[key] = quote(target_relative, safe="/")
        records.append({"path": target_relative, "bytes": size, "sha256": digest})
    # Each realm's arms (world/heraldry.py), drawn before the vault is.
    for row in [*(stats.get("arms") or []), *(stats.get("flags") or [])]:
        relative = str(row.get("path") or "")
        source = os.path.realpath(os.path.join(out_dir, relative))
        if not relative.startswith(("arms/", "flags/")) or not source.startswith(root + os.sep) or not os.path.isfile(source):
            continue
        target_relative = "assets/" + relative
        target = os.path.join(generated_dir, target_relative)
        _folder(os.path.dirname(target))
        size, digest = _copy_media(source, target)
        media[f"{relative.split('/')[0]}:{row.get('id')}"] = quote(target_relative, safe="/")
        records.append({"path": target_relative, "bytes": size, "sha256": digest})
    with _page(os.path.join(generated_dir, "media-manifest.json")) as handle:
        json.dump({"schema_version": 1, "media": records, "not_included": missing}, handle, indent=2)
    lines = ["# Maps and city plans", "",
             "This vault includes the available relief and biome maps and the city plans linked from its city pages. "
             "Publication atlas plates are downloaded separately from CartoVox.", ""]
    for key, title in (("relief", "Physical relief"), ("biomes", "Biomes and vegetation")):
        if key in media:
            lines.extend([f"## {title}", "", f"![{title}]({media[key]})", ""])
        else:
            lines.extend([f"{title}: not yet rendered.", ""])
    if "relief" in media:
        # world/obsidian_kit.py draws it on the relief.
        lines.extend(["The [[World map]] pins every page with a location (Obsidian's Leaflet "
                      "plugin).", ""])
    lines.extend(["Media contents and checksums: [manifest](media-manifest.json).", "", "[[Overview]]"])
    with _page(os.path.join(generated_dir, "Maps.md")) as handle:
        handle.write("\n".join(lines))
    return media


def _slug(name: str) -> str:
    return "".join(c for c in name if c.isalnum() or c in (" ", "_", "-")).strip()


#: What a page is filed as when its name is one Windows keeps for a device:
#: a realm called Aux is ``realms/Aux (realm).md``, never ``Aux.md``.
KIND_WORDS = {"realms": "realm", "cities": "town", "cultures": "culture",
              "places_of_power": "place of power", "divisions": "division"}
#: The generated folders whose pages other pages link by bare name, ``[[Name]]``.
_NAME_LINKED = ("realms", "cities", "cultures", "places_of_power")
_WIKI_LINK = re.compile(r"\[\[([^\]|#\n]+)(#[^\]|\n]*)?(\|[^\]\n]*)?\]\]")


def page_stem(name: str, folder: str = "") -> str:
    """The file stem of the page for ``name`` in a generated folder: its slug,
    and the kind after a name Windows keeps for a device. Empty for a name
    with nothing a file name keeps."""
    word = KIND_WORDS.get(folder)
    return windows_safe_name(_slug(str(name or "")), f" ({word})" if word else "_")


def _unique(stem: str, taken: set) -> str:
    """``stem``, or ``stem_2`` and on where a page in the folder already has it
    in any case: Windows and macOS keep one file for ``Vel`` and ``VEL``."""
    candidate, number = stem, 2
    while candidate.casefold() in taken:
        candidate, number = f"{stem}_{number}", number + 1
    taken.add(candidate.casefold())
    return candidate


def properties_end(lines) -> int:
    """The index of the first line after a page's leading properties block
    (Obsidian's YAML front matter between two ``---`` lines), or 0 when the
    page has none. A block that never closes is not one."""
    if not lines or lines[0].lstrip("\ufeff").strip() != "---":
        return 0
    for index in range(1, len(lines)):
        if lines[index].strip() == "---":
            return index + 1
    return 0


def first_heading(text: str) -> str:
    """The name in a page's first ``# `` heading, after any properties block;
    empty when the page opens with anything else."""
    lines = text.split("\n")
    for line in lines[properties_end(lines):]:
        if line.startswith("# "):
            return line[2:].rstrip("\r").rstrip()
        if line.strip():
            return ""
    return ""


def _yaml_text(value: Any) -> str:
    """A property value as a double-quoted YAML string: a link or a name with
    a colon in it stays one value."""
    text = str(value).replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    return f'"{text}"'


def properties_lines(properties: Dict[str, Any]) -> list:
    """A page's properties block, for Obsidian's Properties, Dataview, Bases
    and the Leaflet plugin (``location: [lat, lng]``). Empty values are left
    out, and so is the block when nothing is left."""
    lines = []
    for key, value in properties.items():
        if value is None or value == "" or value == [] or value == ():
            continue
        if key == "location":
            latitude, longitude = value
            lines.append(f"location: [{round(float(latitude), 3)}, {round(float(longitude), 3)}]")
        elif isinstance(value, (list, tuple)):
            lines.append(f"{key}:")
            lines.extend(f"  - {_yaml_text(item)}" for item in value)
        else:
            lines.append(f"{key}: {_yaml_text(value)}")
    return ["---", *lines, "---"] if lines else []


#: The property naming the place a generated page is about, whatever its
#: name: the page the author's own properties go back on after a rename.
PAGE_ID = "cartovox-id"


def _page_properties(page_type: str, *, ident: Any = None, realm: Any = None,
                     culture: Any = None, aliases=(), location=None, **extra: Any) -> list:
    """The properties every generated page of one type carries: its type, a
    ``cartovox/<type>`` tag, the realm and culture it belongs to as links,
    other names it is known by, where it is, and which place it is."""
    aliases = [alias for alias in dict.fromkeys(str(item) for item in aliases if item)]
    point = None
    if location is not None:
        try:
            latitude, longitude = (float(location[0]), float(location[1]))
            point = (latitude, longitude)
        except (TypeError, ValueError, IndexError):
            point = None
    return properties_lines({
        "type": page_type, "tags": [f"cartovox/{page_type.replace(' ', '-')}"],
        "realm": realm, "culture": culture, **extra,
        "aliases": aliases, "location": point, PAGE_ID: ident,
    })


def _settlement_points(stats: Dict[str, Any]) -> Dict[str, tuple]:
    """Each named settlement's ``(latitude, longitude)``, by name: capitals
    first, so a town sharing a capital's name does not move its pin."""
    names = (stats.get("names") or {}).get("cities") or {}
    out: Dict[str, tuple] = {}
    for prefix, rows in (("C", stats.get("cradles")), ("s", stats.get("secondary_centres")),
                         ("t", stats.get("towns"))):
        for index, row in enumerate(rows or [], 1):
            name = names.get(f"{prefix}{index}")
            if name and isinstance(row, dict) and row.get("lat") is not None and row.get("lon") is not None:
                out.setdefault(str(name), (row["lat"], row["lon"]))
    return out


def _realm_key(realm: dict) -> str:
    """The ``C<n>`` a realm's name is recorded under."""
    try:
        return f"C{int((realm.get('provenance') or {}).get('realm_owner_id')) + 1}"
    except (TypeError, ValueError, OverflowError):
        return ""


def _stem_aliases(name: str, record: Any) -> list:
    """The bare word inside a decorated name, ``Mananui`` in ``Confederacy of
    Mananui``, as an alias, while the name still holds it."""
    stem = str((record or {}).get("stem") or "").strip() if isinstance(record, dict) else ""
    if stem and stem.casefold() != str(name).casefold() and stem in str(name):
        return [stem]
    return []


def renamed_pages(generated_dir: str) -> Dict[str, str]:
    """The name and file stem of each linked page not filed under its name:
    one Windows keeps for a device, or one a page in another case took first.
    Read from the pages, so the vault index drawn when the vault is packed
    links them alike. Empty in a world whose names were all safe."""
    out: Dict[str, str] = {}
    for folder in _NAME_LINKED:
        path = os.path.join(generated_dir, folder)
        try:
            files = sorted(os.listdir(path))
        except OSError:
            continue
        present = set(files)
        for entry in files:
            stem = entry[:-3]
            if not entry.endswith(".md") or not (stem.endswith(")") or re.search(r"_\d+$", stem)):
                continue
            try:
                name = first_heading(generated_text(os.path.join(path, entry))[:8192])
            except (OSError, UnicodeDecodeError):
                continue
            safe = page_stem(name, folder)
            if not name or name in out or stem == _slug(name):
                continue
            if stem == safe or (re.fullmatch(re.escape(safe) + r"_\d+", stem)
                                and safe + ".md" not in present):
                out[name] = stem
    return out


def relink_text(text: str, renamed: Dict[str, str]) -> str:
    """Point wiki links at renamed files while retaining their headings and aliases."""
    if not renamed:
        return text

    def swap(match):
        target, heading, shown = match.group(1), match.group(2) or "", match.group(3)
        if target not in renamed:
            return match.group(0)
        return f"[[{renamed[target]}{heading}{shown or '|' + target + heading}]]"

    return _WIKI_LINK.sub(swap, text)


def relink(paths, renamed: Dict[str, str]) -> None:
    """Point every ``[[Name]]`` on these pages at the file a renamed page has,
    still showing the name: ``[[Aux (realm)|Aux]]``."""
    if not renamed:
        return
    for path in paths:
        text = generated_text(path)
        changed = relink_text(text, renamed)
        if changed != text:
            finish_page(path, changed)


def relink_folder(folder: str, renamed: Dict[str, str]) -> None:
    """:func:`relink` every page under ``folder``."""
    if renamed:
        relink([os.path.join(root, name) for root, _, files in os.walk(folder)
                for name in sorted(files) if name.endswith(".md")], renamed)


def _load_physiography(out_dir: str) -> dict:
    try:
        with open(os.path.join(out_dir, "physiography.json"),
                  "r", encoding="utf-8") as handle:
            report = json.load(handle)
        return report if isinstance(report, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _land_display_name(region: dict) -> str:
    return str(region.get("name") or region.get("label") or
               region.get("id") or "Natural region")


def _wiki_alias(value: Any) -> str:
    """Keep a generated wiki alias from changing the link's structure."""
    return str(value or "").replace("|", "-").replace("]", "")


def _land_page_targets(regions: list) -> Dict[str, dict]:
    """Return stable, collision-proof Lands filenames and wiki links."""
    targets = {}
    for index, region in enumerate(regions, 1):
        identity = str(region.get("id") or f"phys_{index:04d}")
        name = _land_display_name(region)
        base = _slug(name) or "Natural Region"
        identity_slug = _slug(identity) or f"phys_{index:04d}"
        stem = f"{base} ({identity_slug})"
        targets[identity] = {
            "stem": stem,
            "filename": stem + ".md",
            "name": name,
            "wiki": f"[[lands/{stem}|{_wiki_alias(name)}]]",
        }
    return targets


def _land_links_for_realm(realm: dict, stats: dict,
                          land_pages: Dict[str, dict],
                          region_links: dict | None = None) -> list[str]:
    try:
        owner = int((realm.get("provenance") or {}).get("realm_owner_id"))
    except (TypeError, ValueError, OverflowError):
        return []
    geography = (stats.get("realm_geography") or {}).get(f"C{owner + 1}") or {}
    links = []
    for overlap in geography.get("natural_regions") or []:
        if not isinstance(overlap, dict):
            continue
        target = land_pages.get(str(overlap.get("id")))
        if target and target["wiki"] not in links:
            links.append(target["wiki"])
    if not links:
        realm_id = f"C{owner + 1}"
        for region_id, measured in (region_links or {}).items():
            if not isinstance(measured, dict):
                continue
            if any(isinstance(row, dict) and
                   str(row.get("realm_id")) == realm_id
                   for row in measured.get("realms") or []):
                target = land_pages.get(str(region_id))
                if target and target["wiki"] not in links:
                    links.append(target["wiki"])
    return links


def _settlement_land_pages(region_links: dict,
                           land_pages: Dict[str, dict]) -> Dict[str, list[str]]:
    out: Dict[str, list[str]] = {}
    for region_id, links in region_links.items():
        target = land_pages.get(str(region_id))
        if not target or not isinstance(links, dict):
            continue
        for settlement in links.get("settlements") or []:
            if not isinstance(settlement, dict) or not settlement.get("id"):
                continue
            pages = out.setdefault(str(settlement["id"]), [])
            if target["wiki"] not in pages:
                pages.append(target["wiki"])
    return out


def _page_order(record):
    return str(record.get("id") or ""), str(record.get("name") or "")


def _culture_page_targets(cultures: list) -> Dict[str, Any]:
    """Give each culture a stable, filesystem-distinct Obsidian page title."""
    base_keys = [(_slug(culture.get("name") or "") or "Culture").casefold()
                 for culture in cultures]
    counts = {key: base_keys.count(key) for key in set(base_keys)}
    used = set()
    by_index = [None] * len(cultures)
    by_id = {}
    for index, culture in sorted(enumerate(cultures, 1), key=lambda item: _page_order(item[1])):
        name = str(culture.get("name") or f"Culture {index}").strip()
        hearth = str(culture.get("primary_hearth") or "").strip()
        identity = str(culture.get("id") or f"culture_{index}")
        if counts[base_keys[index - 1]] == 1:
            candidates = [name]
        else:
            candidates = [
                f"{name} of {hearth}" if hearth else "",
                f"{name} ({identity})",
                f"{name} (Culture {index})",
            ]
        target = None
        for candidate in candidates:
            key = (_slug(candidate) or "").casefold()
            if candidate and key and key not in used:
                target = candidate
                used.add(key)
                break
        if target is None:
            # Stable IDs are the final legacy-migration fallback. They do not
            # alter the author's culture display name.
            target = f"{name} ({identity})"
            suffix = 2
            while (_slug(target) or "").casefold() in used:
                target = f"{name} ({identity}-{suffix})"
                suffix += 1
            used.add((_slug(target) or "").casefold())
        by_index[index - 1] = target
        by_id[identity] = target
    return {"by_index": by_index, "by_id": by_id}


def _culture_link(display_name: str, target: str) -> str:
    display_name = str(display_name or target or "Culture")
    target = str(target or display_name)
    if page_stem(target, "cultures") != _slug(target):
        target = page_stem(target, "cultures")
    if target == display_name:
        return f"[[{target}]]"
    return f"[[{target}|{display_name}]]"


def _stress_words(stress: Any) -> str:
    """A tongue's stress rule as the Tongues page prints it. The older rules
    read as their own names (``penultimate``); the newer ones say what they
    are."""
    return {"second": "second syllable", "weight": "weight-sensitive (Latin-style)",
            "free": "free, each word its own"}.get(stress, str(stress))


def _fmt_number(value: Any) -> str:
    """Format an optional measurement without applying numeric syntax to '—'."""
    return f"{value:,}" if isinstance(value, (int, float)) else "—"


def _write_overview(codex_dir: str, world_name: str, lore: Dict[str, Any],
                    stats: Dict[str, Any], culture_pages: Dict[str, Any],
                    presentation: Dict[str, Any] | None = None,
                    land_pages: Dict[str, dict] | None = None,
                    divisions: int = 0):
    presentation = presentation or {
        "mode": "all_realms",
        "detailed_realms": list(lore.get("realms") or []),
        "compact_realms": [],
    }
    detailed_realms = presentation["detailed_realms"]
    compact_realms = presentation["compact_realms"]
    land_pages = land_pages or {}
    realm_label = "Promoted realms" if compact_realms else "Realms & Empires"
    lines = [
        f"# {world_name} — World Compendium",
        "",
        "> Welcome to the official worldbuilding compendium and atlas documentation.",
        "",
        "## Compendium Navigation",
        "- **[[Maps]]**: included relief, biomes and city plans.",
        f"- **[[Author_Questions]]**: {len(lore.get('author_questions', []))} "
        "measured decisions awaiting the author.",
        f"- **[[Timeline]]**: Chronological history across "
        f"{len(lore.get('timeline', []))} world eras.",
        f"- **[[Lands]]**: {len(land_pages)} natural regions measured from the "
        "saved terrain.",
    ]
    # Only a world divided deeper than its provinces has division pages; the
    # Overview of any other world is as it was.
    if divisions:
        lines.append(f"- **[[Divisions]]**: every realm's provinces and the {divisions} "
                     "divisions below them, one page each.")
    if lore.get("author_notes"):
        lines.append("- **[[Author_Notes]]**: the author's private pages.")
    # A world with no realm (its realms left to the author) says so here
    # rather than leaving the heading with nothing under it.
    if detailed_realms or compact_realms:
        lines.append(f"- **{realm_label}**:")
    else:
        lines.append(f"- **{realm_label}**: {NO_REALMS_YET}")
    for r in detailed_realms:
        lines.append(f"  - [[{r['name']}]] — Capital: *{r['capital']}* ({r.get('government_type') or 'realm'})")
    if compact_realms:
        lines.append(
            f"- **[[Other_Polities|Other polities]]**: {len(compact_realms)} "
            "secondary political regions in a compact index.")

    # A culture grows from a realm's founding hearth, so a world without
    # realms has none to list either; its towns still speak the tongues.
    lines.append("- **Cultures**:" if lore.get("cultures") else
                 "- **Cultures**: none yet — each grows from a realm's founding "
                 "hearth, and this world has no realm; its towns still speak the "
                 "tongues on [[Tongues]].")
    for index, c in enumerate(lore.get("cultures", [])):
        link = _culture_link(c.get("name"), culture_pages["by_index"][index])
        archetype = lore_value(c, "archetype")
        lines.append(f"  - {link} — *{archetype}* ({c['environment']})" if archetype is not None
                     else f"  - {link} ({c['environment']})")

    lines.extend([
        "- **[[Places of Power]]** & Magical Anomalies",
        "- **[[Religions]]**: faith questions and constrained suggestions",
        "- **[[Trade_and_Economy]]**: Caravan roads, currencies, and strategic resources",
        "- **[[Diplomacy]]**: who is allied, at war, rival or vassal to whom",
        f"- **[[Story_Hooks]]**: {len(lore.get('story_hooks', []))} hooks that name places on the map",
        f"- **Cities & Settlements**: {len(stats.get('cradles', []))} capitals and "
        f"{len(stats.get('secondary_centres', []))} secondary centres, one page each."
        if stats.get("cradles") else
        f"- **Cities & Settlements**: {len(stats.get('secondary_centres', []))} "
        "secondary centres, one page each; no capitals until a realm is drawn.",
        "- **[[Novel_Series_Bible]]**: series premise, canon rules and the writing workflow.",
        f"- **[[Tongues]]**: the {len((stats.get('names') or {}).get('tongues') or {})} "
        "languages that named this map, and what every name on it means.",
        "- **[[Lineages]]**: religion origins and language families, including authored branches.",
        "",
        "> Promoted realms receive long-form pages. Secondary political regions "
        "remain in structured data and are collected in [[Other_Polities|Other polities]]."
        if compact_realms else
        "> All place names in this vault are links: every capital, culture, realm "
        "and place of power has its own page."
        if detailed_realms else
        "> All place names in this vault are links: every settlement, land and "
        "place of power has its own page.",
        "",
        "## Planetary Summary",
        f"- **Equatorial Circumference**: "
        f"{_fmt_number(stats.get('planet', {}).get('circumference_km'))} km",
        "- **Continents**: {} (plus {} islands of {:,.0f} km² or more)".format(
            *landmass_counts(lm.get("area_km2", 0)
                             for lm in stats.get("landmasses", [])),
            ISLAND_MIN_AREA_KM2),
        f"- **Promoted Realms**: {len(detailed_realms)}",
        f"- **Other Simulated Polities**: {len(compact_realms)}",
        f"- **Political Regions in Data**: {len(lore.get('realms', []))}",
        "",
        "---",
        "*Generated by CartoVox — Obsidian-ready world Compendium.*"
    ])
    with _page(os.path.join(codex_dir, "Overview.md")) as f:
        f.write("\n".join(lines))


def _write_other_polities(codex_dir: str, world_name: str, realms: list,
                          culture_pages: Dict[str, Any]) -> None:
    """Keep secondary polities discoverable without giving each a dossier."""
    culture_targets = culture_pages.get("by_id") or {}
    lines = [
        f"# Other Polities of {world_name}",
        "",
        ("> These are complete simulated political regions shown on political "
         "maps and retained in `world_lore.json`. They are summarized here so "
         "the default Compendium stays focused. Promote one in the Lore editor to "
         "give it a long-form page and handbook."),
        "",
        "| Polity | Capital | Culture | Government suggestion | Measured pressure |",
        "|---|---|---|---|---|",
    ]
    for realm in realms:
        name = str(realm.get("name") or "Unnamed polity")
        capital = str(realm.get("capital") or "Unrecorded capital")
        culture = str(realm.get("culture_name") or "Unrecorded culture")
        culture_target = culture_targets.get(str(realm.get("culture_id") or ""),
                                             culture)
        culture_link = _culture_link(culture, culture_target)
        government = str(realm.get("government_type") or "Open")
        pressure = str(realm.get("strategic_vulnerability") or
                       realm.get("strategic_strength") or "Measured frontier")
        cells = [name, f"[[{capital}]]", culture_link, government, pressure]
        cells = [cell.replace("|", "\\|").replace("\n", " ") for cell in cells]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "[[Overview]] | [[Timeline]] | [[Trade_and_Economy]]"])
    with _page(os.path.join(codex_dir, "Other_Polities.md")) as handle:
        handle.write("\n".join(lines))


def _write_author_questions(codex_dir: str, world_name: str,
                            questions: list, has_realms: bool = True) -> None:
    """Write an author-facing decision queue without suggesting answers."""
    lines = [
        f"# Questions {world_name} Raises",
        "",
        ("> These are decisions for the author. The evidence comes from the "
         "saved map; none of the questions establishes canon."),
        "",
    ]
    if not questions:
        # The questions are asked of realms, so a world without realms has
        # none. Neither it nor a world built without suggested lore is a
        # legacy world, which is what this line used to claim of both.
        lines.append(
            "No measured author questions yet: they are asked of the realms, "
            "and this world has none. " + NO_REALMS_YET
            if not has_realms else
            "No measured author questions are recorded for this world.")
    grouped: Dict[str, list] = {}
    for question in questions:
        realm = str(question.get("realm_name") or "World-wide decisions")
        grouped.setdefault(realm, []).append(question)
    for realm_name, realm_questions in grouped.items():
        lines.extend([f"## [[{realm_name}]]", ""])
        for index, question in enumerate(realm_questions, 1):
            lines.append(f"### {index}. {question.get('question') or 'What remains undecided?'}")
            lines.append("")
            why_now = str(question.get("why_now") or "").strip()
            if why_now:
                lines.append(why_now)
                lines.append("")
            evidence = question.get("measured_evidence") or []
            for suggested in (False, True):
                rows = [item for item in evidence if isinstance(item, dict)
                        and (item.get("status") == "generated_suggestion") == suggested]
                if not rows:
                    continue
                lines.append("**Suggested context**" if suggested else "**Measured evidence**")
                for item in rows:
                    label = item.get("label") or "Evidence"
                    value = item.get("value") or ""
                    lines.append(f"- **{label}:** {value}")
                lines.append("")
            context = question.get("modelled_context") or []
            if context:
                lines.append("**Modelled or authored context · not measured production**")
                lines.extend(f"- **{item.get('label') or 'Context'}:** {item.get('value') or ''}" for item in context)
                lines.append("")
            focus = question.get("map_focus") or {}
            if focus.get("name"):
                lines.append(f"- **Map focus:** [[{focus['name']}]]")
            target = question.get("override_target") or {}
            if target.get("note_slug"):
                title = _question_note_title(question)
                lines.append(
                    f"- **Answer note:** [[Author_Notes#{title}|Write or read the answer]]")
            lines.append("")
    with _page(os.path.join(codex_dir, "Author_Questions.md")) as handle:
        handle.write("\n".join(lines).rstrip() + "\n")


def _write_timeline(codex_dir: str, world_name: str, timeline: list):
    lines = [
        f"# Historical Timeline of {world_name}",
        "",
        (f"A chronicle of {len(timeline)} eras. Measured foundations are facts; "
         "proposals remain outside canon until the author accepts them."),
        ""
    ]
    for era in timeline:
        lines.append(f"## {era.get('era', 'Untitled era')}")
        if era.get("summary"):
            lines.append(f"*{era['summary']}*")
        lines.append("")
        for ev in era.get("events", []):
            status = str(ev.get("canon_status") or "legacy")
            label = {
                "generated_proposal": "Proposal · awaiting author acceptance",
                "generated_suggestion": "Suggestion · not canon",
                "measured_foundation": "Measured foundation",
                "author_canon": "Author canon",
            }.get(status)
            status_text = f" · {label}" if label else ""
            lines.append(
                f"- **{ev.get('year', 'Undated')}{status_text}**: "
                f"{ev.get('event', 'Untitled event')}")
            evidence = [row for row in ev.get("measured_evidence", [])
                        if isinstance(row, dict) and row.get("value")]
            for row in evidence:
                lines.append(
                    f"  - **{row.get('label', 'Evidence')}**: {row['value']}")
            if ev.get("author_question"):
                lines.append(
                    f"  - **Author decision:** {ev['author_question']}")
        lines.append("")
    with _page(os.path.join(codex_dir, "Timeline.md")) as f:
        f.write("\n".join(lines))


def _write_religions(codex_dir: str, world_name: str, religions: list,
                     has_realms: bool = True):
    lines = [
        "# Faith Questions and Constrained Suggestions",
        "",
        (f"Nothing on this page asserts a religion, clergy, doctrine, or sacred "
         f"law for {world_name}. Each entry is an author decision constrained "
         "by the saved brief and map."),
        ""
    ]
    if not religions and not has_realms:
        # Faith questions are asked of realms; without one the page would be
        # its introduction and nothing else.
        lines.extend(["No faith questions yet: they are asked of the realms, and "
                      "this world has none. " + NO_REALMS_YET, ""])
    if any(isinstance(rel, dict) and rel.get("canon_status") == "author_canon"
           for rel in religions):
        # Faiths the author brought with an imported map are theirs, so the
        # page stops disclaiming them.
        lines[:3] = [
            "# Religions",
            "",
            (f"The faiths of {world_name}, including the author's saved and "
             "imported faiths and any unaccepted suggestions."),
        ]
    parents = {str(r.get('id') or r.get('name')): r.get('name', '') for r in religions}
    for rel in religions:
        lines.append(f"## {rel.get('name', 'Unsettled faith question')}")
        if rel.get('parent_ids'):
            lines.append(f"- **Origins**: {', '.join(parents.get(p, p) for p in rel['parent_ids'])}")
        if rel.get('description'):
            lines.extend(["", rel['description'], ""])
        for label, field in (("Kind", "kind"), ("Form", "form"), ("Deity", "deity"),
                             ("Culture", "culture")):
            if rel.get(field):
                lines.append(f"- **{label}**: {rel[field]}")
        if rel.get("followers"):
            lines.append(f"- **Followed in**: {', '.join(rel['followers'])}")
        if rel.get("author_question"):
            lines.extend([
                "> **Author decision — awaiting acceptance:** "
                f"{rel['author_question']}",
                "",
            ])
        if rel.get("focus_suggestion"):
            lines.extend([
                f"- **Constrained focus suggestion:** {rel['focus_suggestion']}",
            ])
        basis = [row for row in rel.get("measured_basis", [])
                 if isinstance(row, dict) and row.get("value")]
        if basis:
            lines.append("- **Brief and map evidence:**")
            for row in basis:
                lines.append(
                    f"  - {row.get('label', 'Evidence')}: {row['value']}")
        for label, field in (
            ("Divine Domain", "domain"),
            ("Holy Symbol", "holy_symbol"),
            ("Priesthood Order", "clergy_title"),
            ("Core Doctrine", "primary_doctrine"),
        ):
            value = lore_value(rel, field)
            if value is not None:
                lines.append(f"- **{label}**: {value}")
        commandment = lore_value(rel, "commandment")
        if commandment is not None:
            lines.append(f"- **Sacred Law**: *\"{commandment}\"*")
        history = lore_value(rel, "history")
        if history is not None:
            lines.append(f"- **History**: {history}")
        suggestions = [row for row in rel.get("symbol_suggestions", [])
                       if isinstance(row, dict) and row.get("suggestion")]
        if lore_value(rel, "holy_symbol") is None and suggestions:
            lines.append("- **Symbol suggestions — not canon:**")
            for row in suggestions:
                lines.append(f"  - {row['suggestion']} — {row.get('basis', '')}")
        elif (lore_value(rel, "holy_symbol") is None and commandment is None
              and not rel.get("author_question")):
            lines.append(
                "> **Author prompt:** What symbol and binding practice make "
                "this faith recognisable?")
        lines.append("")
    with _page(os.path.join(codex_dir, "Religions.md")) as f:
        f.write("\n".join(lines))


#: The realms whose coins the Trade page names, at most (each is forged in its tongue).
CODEX_COIN_REALMS = 24


def _realm_coins(world_dir: str, lore: Dict[str, Any], stats: Dict[str, Any],
                 realms: list) -> list:
    """Each detailed realm's coins (world/coinage.py), highest first:
    ``[{"realm", "coins": [{"name", "metal", "of_next", "next"}]}]``."""
    from .coinage import coinage
    out = []
    for realm in realms[:CODEX_COIN_REALMS]:
        if not isinstance(realm, dict) or not realm.get("id"):
            continue
        try:
            struck = coinage(world_dir, str(realm["id"]), summary=stats, lore=lore)
        except (LookupError, OSError, ValueError, KeyError, TypeError):
            continue
        coins = struck.get("coins") or []
        out.append({"realm": realm.get("name") or realm["id"], "coins": [
            {"name": coin["name"], "metal": coin["metal"], "of_next": coin.get("of_next"),
             "next": coins[index + 1]["name"] if index + 1 < len(coins) else None}
            for index, coin in enumerate(coins)]})
    return out


def _write_trade(codex_dir: str, world_name: str, trade: dict, markets: list | None = None,
                 cities: dict | None = None, town_specialties: dict | None = None,
                 coins: list | None = None):
    lines = [f"# Trade, Resources, and Economy", ""]
    currency = lore_value(trade, "currency_system")
    if currency is not None:
        lines.extend([f"**Currency**: {currency}", ""])
    else:
        lines.extend([
            "> **Author prompt:** What medium of exchange fits this world's "
            "connections and goods?",
            "",
        ])
    # The coins each realm strikes, by name, from its own metals.
    if coins:
        lines.append("**Coins**:")
        for row in coins:
            said = " · ".join(
                f"{coin['name']} ({coin['metal']}"
                + (f", {coin['of_next']} {coin['next']}" if coin.get("of_next") and coin.get("next") else "")
                + ")" for coin in row["coins"])
            lines.append(f"- **{row['realm']}**: {said}")
        lines.append("")

    resources = trade.get("resources", [])
    if resources:
        title, explanation = trade_section(trade, "resources")
        lines.extend([
            f"## {title}", explanation, "",
            "| Resource | Category | Location | Primary Use |",
            "|---|---|---|---|",
        ])
        for resource in resources:
            lines.append(
                f"| **{resource['name']}** | {resource['category']} | "
                f"{resource['location']} | {resource['use']} |")

    routes = trade.get("routes", [])
    if routes:
        title, explanation = trade_section(trade, "routes")
        lines.extend([
            "",
            f"## {title}", explanation, "",
            "| Route | Origin | Destination | Cargo | Hazards |",
            "|---|---|---|---|---|",
        ])
        for route in routes:
            lines.append(
                f"| **{route['name']}** | [[{route['origin']}]] | "
                f"[[{route['destination']}]] | {lore_value(route, 'goods_traded') or 'Not recorded'} | "
                f"{lore_value(route, 'major_hazard') or 'Not assessed'} |")

    # Every market's goods (world/markets.py): reckoned from what the land
    # around it makes and how far the rest must come.
    if markets:
        from .markets import CatchNotes, goods_line, supplier, price_line, CURRENCY_LIMITS
        catch_notes = CatchNotes({"markets": markets})
        lines.extend(["", "## Markets", "",
                      "> Potential goods (what each market is famous for, then what fewest markets hold, "
                      "with the staples most markets share summarised), suggested specialties and possible outside suppliers. "
                      "This model assumes local collection and craft knowledge; it does not measure output, demand or shipments. "
                      "Prices are relative cost indices along the recorded route to the nearest town that makes each good "
                      "(for a craft, the working its dearest input comes from; for bronze, the working it is cast at); "
                      "an outside supplier is named by that town, then the market it trades at (for a sea good "
                      "of a coastal town whose own market is inland, the coastal market it lands its catch at; "
                      "where no coastal market is within reach, the town alone, where the catch is landed and "
                      "carried inland). An inland market collects nothing from the sea; a specialty that is a sea "
                      "catch says where it is landed, or that no market is within reach of its town by recorded "
                      "route and it is not traded. "
                      "Legacy worlds may use a straight-line proxy.", ""])
        for market in markets:
            sells = goods_line(market) or "little of its own"
            buys = ", ".join(f"{item['label']} ({supplier(item, cities, lambda name: f'[[{name}]]')})"
                             for item in (market.get("buys") or [])[:4])
            lines.append(f"- **[[{market.get('name')}]]** ({market.get('tier')}) — potential goods: {sells}"
                         + (f"; possible outside suppliers: {buys}" if buys else "")
                         + (f". {'Author specialty' if (market.get('field_status') or {}).get('famous_for') == 'author' else 'Suggested specialty'}: {market['famous_for']}." if market.get("famous_for") else "."))
            def literal_price(good, price):
                text = html.escape(price_line(good, price), quote=False)
                return re.sub(r"([\\`*_{}\[\]()#+.!|>~-])", r"\\\1", text)
            lines.append("  - " + ("Suggested prices: " if market.get("currency") else "Relative price indices: ")
                         + "; ".join(literal_price(good, price) for good, price in (market.get("prices") or {}).items()))
            lines.append(f"  - {CURRENCY_LIMITS}")
            basis = market.get("provenance") or {}
            if basis:
                lines.append(f"  - Basis: {basis.get('method', 'not recorded').replace('_', ' ')}; {basis.get('limits', '')}")
            if market.get("market_connections") is None:
                lines.append("  - Legacy access estimate: straight-line distances; mapped connectivity is unverified.")
            if market.get("notes"):
                lines.append(f"  - {market['notes']}")
            # What its towns are known for, by name. Only markets have pages
            # of their own, so a town is named, not linked; a sea catch of
            # a coastal town says where it is landed and sold (at the town
            # itself, and carried inland, where no coastal market is within
            # reach), or that no market reaches its town and it is not traded.
            for item in market.get("specialties") or []:
                town = str(item.get("settlement_name") or "")
                where = f"[[{town}]]" if item.get("settlement") == market.get("settlement") else town
                catch = catch_notes.note(item, lambda name: f"[[{name}]]")
                where += f"; {catch}" if catch else ""
                lines.append(f"  - Suggested: **{item.get('name')}** ({where}) — {item.get('description') or ''}".rstrip(" —"))

    if town_specialties:
        from .markets import specialty_line
        lines.extend(["", "## Authored town specialties", "",
                      "> Author narrative; these entries do not establish goods, production, sea catch or routes.", ""])
        for fid, entry in town_specialties.items():
            lines.append(f"- **{(cities or {}).get(fid) or entry.get('settlement_name') or fid}** ({fid}): {specialty_line(entry)}")

    with _page(os.path.join(codex_dir, "Trade_and_Economy.md")) as f:
        f.write("\n".join(lines))


def _write_diplomacy(codex_dir: str, world_name: str, lore: dict,
                     other_polities: bool = True):
    """Who stands how toward whom, from the relations table (world/diplomacy.py).

    ``other_polities`` says whether the vault has an Other_Polities page to
    link to; it has none when every realm is promoted or there is no realm.
    """
    from .diplomacy import LABELS, STANCES
    table = lore.get("diplomacy") or {}
    names = {str(row.get("id")): str(row.get("name")) for row in lore.get("realms") or [] if row.get("id")}
    lines = [f"# Diplomacy of {world_name}", "",
             "Every realm's stance toward every other. Set any of them in the lore editor's "
             "*Relations between realms*; neutral pairs are not listed.", ""]
    if not names:
        # Relations are between realms; a world without one has none to list.
        lines.extend(["No relations to list. " + NO_REALMS_YET, ""])
    vassals = table.get("vassals") or []
    if vassals:
        lines.extend(["## Vassals and overlords", ""])
        for row in vassals:
            if row.get("vassal") in names and row.get("overlord") in names:
                lines.append(f"- [[{names[row['vassal']]}]] is a vassal of [[{names[row['overlord']]}]]")
        lines.append("")
    pairs = table.get("pairs") or []
    # The pairs an ocean keeps out of contact (world/contact.py) are counted,
    # not listed: every realm's page names them in its Known world.
    beyond = sum(1 for row in pairs if row.get("stance") == "no contact"
                 and not row.get("authored"))
    for stance in STANCES:
        if stance == "neutral":
            continue
        rows = [row for row in pairs if row.get("stance") == stance
                and row.get("a") in names and row.get("b") in names
                and (stance != "no contact" or row.get("authored"))]
        if not rows:
            continue
        lines.extend([f"## {LABELS[stance]}", ""])
        for row in rows:
            mark = " *(author)*" if row.get("authored") else " *(suggested)*"
            lines.append(f"- [[{names[row['a']]}]] and [[{names[row['b']]}]]{mark}")
        lines.append("")
    if beyond:
        lines.extend([f"{beyond} pair{'s' if beyond != 1 else ''} of realms "
                      f"{'are' if beyond != 1 else 'is'} out of contact across the "
                      "open ocean; each realm's page says who lies beyond it.", ""])
    neutral = sum(1 for row in pairs if row.get("stance") == "neutral")
    if neutral:
        lines.extend([f"{neutral} further pair{'s are' if neutral != 1 else ' is'} neutral.", ""])
    lines.extend(["---", "[[Overview]] | [[Other_Polities]]" if other_polities
                  else "[[Overview]]"])
    with _page(os.path.join(codex_dir, "Diplomacy.md")) as handle:
        handle.write("\n".join(lines))


def _write_story_hooks(codex_dir: str, world_name: str, hooks: list,
                       has_realms: bool = True):
    lines = [
        f"# Novel Story Hooks & Plot Seeds",
        "",
        f"Narrative entry points, political conspiracies, and mysteries set within {world_name}.",
        ""
    ]
    if not hooks and not has_realms:
        # The hooks hang on capitals, frontiers and claims, all of which
        # belong to realms; say why the page is empty.
        lines.extend(["No story hooks yet: they hang on the realms' capitals and "
                      "frontiers, and this world has none. " + NO_REALMS_YET, ""])
    for h in hooks:
        lines.append(f"## {h.get('title', 'Untitled')}")
        category = lore_value(h, "category")
        factions = lore_value(h, "factions_involved")
        location = lore_value(h, "key_location")
        if category is not None:
            lines.append(f"**Category**: `{category}`  ")
        if factions is not None:
            lines.append(f"**Primary Factions**: {factions}  ")
        if location is not None:
            lines.append(f"**Key Epicenter**: [[{location}]]  ")
        lines.append("")
        lines.append(f"> {h.get('synopsis', '')}")
        lines.append("")
        chain = [step for step in h.get("causal_chain", [])
                 if isinstance(step, dict) and
                 (step.get("label") or step.get("detail"))]
        if chain:
            lines.append("**Measured causal chain**")
            lines.append("")
            for index, step in enumerate(chain, 1):
                label = step.get("label") or f"Step {index}"
                detail = step.get("detail") or ""
                source = step.get("source")
                source_text = f" _(evidence: `{source}`)_" if source else ""
                lines.append(f"{index}. **{label}** — {detail}{source_text}")
            lines.append("")
        if h.get("author_question"):
            lines.append(f"**Author question:** {h['author_question']}")
            lines.append("")
        lines.append("---")
        lines.append("")
    with _page(os.path.join(codex_dir, "Story_Hooks.md")) as f:
        f.write("\n".join(lines))


def _write_lineages_file(folder: str, data: Dict[str, Any]):
    lines = ["# Religion and language trees", "",
             "Parents record origins or family groupings. Separate roots have no recorded common ancestor.", ""]
    for kind, rows in data.get("trees", {}).items():
        lines += ["## " + kind.title(), ""]
        names = {row["id"]: row["name"] for row in rows}
        for row in rows:
            parents = ", ".join(names.get(p, p) for p in row.get("parent_ids", [])) or "Root"
            lines.append(f"- **{row['name']}** ({row.get('kind') or 'Branch'}) — {parents}")
            if row.get("description"):
                lines.append("  " + row["description"].replace("\n", "\n  "))
        lines.append("")
    with _page(os.path.join(folder, "Lineages.md")) as handle:
        handle.write("\n".join(lines))


def _write_realm_file(realms_dir: str, realm: dict, lore: dict,
                      culture_pages: Dict[str, Any],
                      natural_region_links: list[str] | None = None,
                      arms: Dict[str, Any] | None = None,
                      flag: Dict[str, Any] | None = None,
                      taken: set | None = None,
                      points: Dict[str, tuple] | None = None,
                      aliases=()):
    culture_name = realm.get("culture_name", "")
    culture_target = culture_pages["by_id"].get(
        str(realm.get("culture_id") or ""), culture_name)
    government = lore_value(realm, "government_type")
    government_desc = lore_value(realm, "government_desc")
    lines = _page_properties(
        "realm", ident=realm.get("id"), culture=_culture_link(culture_name, culture_target) if culture_name else None,
        capital=f"[[{realm['capital']}]]" if realm.get("capital") else None,
        aliases=aliases, location=(points or {}).get(str(realm.get("capital") or "")))
    lines += [f"# {realm['name']}", ""]
    if flag:
        lines.extend([f"![Flag of {realm['name']}]({flag['path']})", ""])
    if arms:
        lines.extend([f"![Arms of {realm['name']}]({arms['path']})", ""])
        if arms.get("blazon"):
            lines.append(f"**Arms**: *{arms['blazon']}*  ")
    if government is not None:
        suffix = f" — *{government_desc}*" if government_desc is not None else ""
        lines.append(f"**Government**: {government}{suffix}  ")
    lines.extend([
        f"**Capital City**: [[{realm['capital']}]]  ",
        f"**Culture**: {_culture_link(culture_name, culture_target)}  ",
    ])
    motto = lore_value(realm, "motto")
    if motto is not None:
        lines.append(f"**House Motto**: *{motto}*  ")
    # The realm's story as the author tells it; the forge writes none, so a
    # page without one is exactly as it was.
    history = lore_value(realm, "history")
    if history is not None:
        lines.extend(["", "## History", "", str(history)])
    lines.extend(government_markdown_lines(realm))
    lines.extend(["", "## Sovereign & Court"])
    ruler = realm.get("ruler") or {}
    ruler_name = lore_value(ruler, "name")
    personality = lore_value(ruler, "personality")
    motive = lore_value(ruler, "secret_motive")
    if ruler_name is not None:
        lines.append(f"- **Ruler**: **{ruler_name}**")
    if personality is not None:
        lines.append(f"- **Demeanor**: {personality}")
    if motive is not None:
        lines.append(f"- **Secret Motive**: {motive}")
    if personality is None and motive is None:
        lines.append(
            "> **Author prompt:** What demeanor and private aim should this "
            "ruler carry?")
    alternatives = [option for option in realm.get("government_alternatives", [])
                    if isinstance(option, dict) and option.get("type")]
    if alternatives:
        lines.extend(["", "## Government Alternatives", "",
                      ("> Suggestions, not destiny. Each option combines more "
                       "than one measured pressure.")])
        for option in alternatives:
            lines.append(
                f"- **{option['type']}** — {option.get('description', '')}")
            evidence = [item.get("fact") for item in option.get("evidence", [])
                        if isinstance(item, dict) and item.get("fact")]
            if evidence:
                lines.append(f"  - **Evidence:** {'; '.join(evidence)}")
    if natural_region_links:
        lines.extend([
            "",
            "## Natural Regions",
            "",
            ", ".join(natural_region_links),
        ])
    lines.extend(_province_lines(lore, realm))
    lines.extend(_army_lines(lore, realm))
    strength = lore_value(realm, "strategic_strength")
    vulnerability = lore_value(realm, "strategic_vulnerability")
    posture = [f"- **Strength**: {strength}"] if strength is not None else []
    if vulnerability is not None:
        posture.append(f"- **Vulnerability**: {vulnerability}")
    lines.extend([
        "",
        "## Military & Strategic Posture",
        *(posture or ["> **Author prompt:** What makes this realm strong, and where would it break?"]),
        "",
        "## Foreign Relations & Diplomacy",
    ])
    if realm.get("overlord"):
        lines.append(f"- **Overlord**: [[{realm['overlord']}]]")
    if realm.get("neighbours"):
        lines.append(f"- **Mapped neighbours**: {', '.join('[[' + name + ']]' for name in realm['neighbours'])}")
    if realm.get("known_world"):
        lines.append(f"- **Known world**: {realm['known_world']}")
    if realm.get("vassals"):
        lines.append(f"- **Vassals**: {', '.join('[[' + v + ']]' for v in realm['vassals'])}")
    if realm.get("relations"):
        # Every stance but neutral, from the relations table (world/diplomacy.py).
        from .diplomacy import notable
        for label, names in notable(realm):
            lines.append(f"- **{label}**: {', '.join('[[' + name + ']]' for name in names)}")
    else:
        if realm.get("allies"):
            lines.append(f"- **Allied Powers**: {', '.join('[[' + a + ']]' for a in realm['allies'])}")
        if realm.get("rivals"):
            lines.append(f"- **Rival States**: {', '.join('[[' + r + ']]' for r in realm['rivals'])}")
    if realm.get("disputes"):
        lines.append("- **Authored disputes**:" if field_status(realm, "disputes") == "author"
                     else "- **Dispute suggestions · not established**:")
        for d in realm["disputes"]:
            lines.append(f"  - {d}")

    lines.extend([
        "",
        "---",
        "[[Overview]] | [[Timeline]] | [[Trade_and_Economy]]"
    ])
    stem = page_stem(realm['name'], "realms")
    filename = f"{_unique(stem, taken) if taken is not None else stem}.md"
    with _page(os.path.join(realms_dir, filename)) as f:
        f.write("\n".join(lines))


def _province_lines(lore: dict, realm: dict) -> list[str]:
    """A realm's provinces (world/provinces.py), largest share first."""
    rows = [row for row in lore.get("provinces") or []
            if isinstance(row, dict) and row.get("realm_id") == realm.get("id")]
    if not rows:
        return []
    from .provinces import level_label
    lines = ["", f"## {level_label(rows)}", ""]
    for row in sorted(rows, key=lambda item: (not item.get("capital"), -float(item.get("share_pct") or 0))):
        seat = str(row.get("seat") or "")
        # Capitals and regional centres have pages of their own; a town has
        # one only once the author writes about it.
        seat_text = f"[[{seat}]]" if str(row.get("seat_id") or "")[:1] in ("C", "s") else seat
        count = len(row.get("settlements") or [])
        lines.append(f"- **{row.get('name')}** — seat {seat_text} · {count} settlement{'' if count == 1 else 's'}"
                     f" · {int(row.get('area_km2') or 0):,} km² ({float(row.get('share_pct') or 0):g}% of the realm)")
        if row.get("description"):
            lines.append(f"  - {row['description']}")
    return lines


def _army_lines(lore: dict, realm: dict) -> list[str]:
    """A realm's regiments and fleets (world/regiments.py), armies first."""
    from .regiments import describe, of_realm, evidence_text, personnel_complete
    rows = sorted(of_realm(lore, realm.get("id")), key=lambda row: (row.get("kind") != "army", -int(row.get("total") or 0)))
    if not rows and not (lore.get('military_reference') or {}).get('realms', {}).get(str(realm.get('id'))):
        return []
    lines = ["", "## Armies & Fleets", ""]
    lines.extend(['> ' + evidence_text(lore, realm.get('id')), ''])
    if not personnel_complete(rows):
        lines.extend(['> Some fleet crews are unrecorded; their personnel totals are incomplete.', ''])
    for row in rows:
        lines.append(f"- **{row.get('name')}** — {describe(row)}, at {row.get('station_name')}")
        if row.get("notes"):
            lines.append(f"  - {row['notes']}")
    return lines


def _province_of(lore: dict, settlement_id: str, provinces=None) -> list[str]:
    from .provinces import of_settlement
    row = (of_settlement(lore, settlement_id) if provinces is None
           else provinces.get(settlement_id))
    if not row:
        return []
    return [f"**Province**: {row.get('name')}" + (" (its seat)" if row.get("seat_id") == settlement_id else "")]


def _division_lines(lore: dict, settlement_id: str,
                    chains: Dict[str, list] | None, *, provinces=None) -> list[str]:
    """Where a settlement sits: its province and, in a world divided deeper,
    the county, barony and so on below it, each linked to its own page
    (world/division_pages.py). Any other world names the province alone,
    as it always has."""
    chain = (chains or {}).get(settlement_id)
    if not chain:
        return _province_of(lore, settlement_id, provinces)
    return [f"**{'Province' if link['level'] == 1 else link['word']}**: {link['link']}"
            + (" (its seat)" if link["seat"] else "") for link in chain]


def _write_culture_file(cultures_dir: str, culture: dict, page_target: str,
                        realm: dict | None = None,
                        points: Dict[str, tuple] | None = None):
    # A world that writes no lore (generated_lore "none") leaves the
    # archetype and philosophy to the author; the page asks rather than
    # printing an empty value.
    archetype = lore_value(culture, "archetype")
    philosophy = lore_value(culture, "philosophy")
    lines = _page_properties(
        "culture", ident=culture.get("id"), realm=f"[[{realm['name']}]]" if realm and realm.get("name") else None,
        hearth=f"[[{culture['primary_hearth']}]]" if culture.get("primary_hearth") else None,
        aliases=[culture.get("demonym")] if culture.get("demonym") not in (None, "", culture["name"]) else (),
        location=(points or {}).get(str(culture.get("primary_hearth") or "")))
    lines += [f"# {culture['name']}", ""]
    if archetype is not None:
        lines.append(f"**Cultural Archetype**: `{archetype}`  ")
    lines.extend([
        f"**Native Hearth**: [[{culture['primary_hearth']}]]  ",
        f"**Natural Environment**: *{culture['environment']}*  ",
        "",
        "## Philosophy & Worldview",
        f"> {philosophy}" if philosophy is not None else
        "> **Author prompt:** What do these people believe, and what do they fear?",
        "",
    ])
    history = lore_value(culture, "history")
    if history is not None:
        lines.extend(["## History", "", str(history), ""])
    society_fields = (
        ("Architecture", "architecture"),
        ("Traditional Attire", "attire"),
        ("Staple Diet & Drink", "diet"),
        ("Taboos & Sacred Laws", "taboos"),
        ("Military Doctrine", "military"),
        ("Funeral Rites", "burial"),
    )
    authored_society = [
        (label, lore_value(culture, field))
        for label, field in society_fields
        if lore_value(culture, field) is not None
    ]
    lines.append("## Society & Practices")
    if authored_society:
        lines.extend(f"- **{label}**: {value}"
                     for label, value in authored_society)
    else:
        lines.append(
            "> **Author prompt:** How do this culture's measured climate and "
            "terrain shape daily life, warfare, and burial?")
    lines.extend(["", "---", "[[Overview]] | [[Religions]]"])
    filename = f"{page_stem(page_target, 'cultures')}.md"
    with _page(os.path.join(cultures_dir, filename)) as f:
        f.write("\n".join(lines))


def _write_poi_file(poi_dir: str, poi: dict, taken: set | None = None):
    legend = lore_value(poi, "origin_legend")
    phenomenon = lore_value(poi, "supernatural_phenomenon")
    # A story pin the author did not call a place of magic is a landmark
    # (lore._authored_place): its page asks nothing about anomalies, and a
    # size nobody chose is left unsaid.
    magical = poi.get("magical") is not False
    location = (poi["lat"], poi["lon"]) if poi.get("lat") is not None and poi.get("lon") is not None else None
    lines = _page_properties("place of power" if magical else "landmark", ident=poi.get("id"),
                             kind=poi.get("kind"), location=location)
    lines += [
        f"# {poi['name']}",
        "",
        f"**{'Phenomenon Type' if magical else 'Landmark'}**: `{poi['kind']}`  ",
        f"**Coordinates**: `{poi['location']}`  ",
    ]
    if poi.get("extent_km2") is not None:
        lines.append(f"**Estimated Span**: `{poi['extent_km2']:,} km²`  ")
    if not magical:
        lines.extend([
            "",
            "## Description",
            f"> {legend}" if legend is not None else
            "> **Author prompt:** What is this place, and who keeps it?",
        ])
    else:
        lines.extend([
            "",
            "## Origin Legend",
            f"> {legend}" if legend is not None else
            "> **Author prompt:** What story do people tell about this place?",
            "",
            "## Supernatural Anomalies",
            f"{phenomenon}" if phenomenon is not None else
            "> **Author prompt:** What happens here that happens nowhere else?",
        ])
    relic = lore_value(poi, "rumored_relic")
    if relic is not None:
        lines.extend(["", "## Rumored Relic", f"- **Artifact**: **{relic}**"])
    elif magical:
        lines.extend([
            "",
            "> **Author prompt:** What, if anything, can be recovered from this place?",
        ])
    lines.extend(["", "---", "[[Overview]] | [[Timeline]] | [[Story_Hooks]]"])
    stem = page_stem(poi['name'], "places_of_power")
    filename = f"{_unique(stem, taken) if taken is not None else stem}.md"
    with _page(os.path.join(poi_dir, filename)) as f:
        f.write("\n".join(lines))


def _write_geography_files(geo_dir: str, stats: dict, lore: dict):
    lines = [
        "# Geography & Natural Wonders",
        "",
        "Overview of major mountain cordilleras, river systems, and ocean basins.",
        "",
        "## Continents",
    ]
    # The Worldbook's own rule and names: a landmass of two million km² or
    # more is a continent; smaller ones are islands, not listed here.
    named = (stats.get("names") or {}).get("continents") or {}
    for index, lm in enumerate(stats.get("landmasses", []), 1):
        if (lm.get("area_km2") or 0) < CONTINENT_MIN_AREA_KM2:
            continue
        lines.append(f"- **{named.get(f'L{index}') or f'Landmass L{index}'}**: "
                     f"{lm.get('area_km2', 0)/1e6:.1f}M km² "
                     f"(Centroid: {lm.get('centroid', '—')})")

    with _page(os.path.join(geo_dir, "Continents_and_Ranges.md")) as f:
        f.write("\n".join(lines))


_BUCKET_LABEL = {
    "world": "the world", "continents": "continent", "oceans": "ocean",
    "waters": "enclosed water", "ranges": "range", "rivers": "river",
    "rivers_far": "river, far bank", "lakes": "lake", "deserts": "desert",
    "cities": "settlement", "realms": "realm", "powers": "place of power",
}


def etymology_for(stats: Dict[str, Any], bucket: str, fid: str):
    """The record behind one name, or None if this feature was named by hand."""
    etym = ((stats.get("names") or {}).get("etymology") or {})
    return (etym.get(bucket) or {}).get(fid)


def _etymology_block(rec) -> list:
    """The three lines a named place carries in the vault: roots, sense, sound."""
    if not rec:
        return []
    # A renamed place is no longer the word these roots and sounds describe.
    renamed = bool(rec.get("renamed"))
    roots = "" if renamed else " + ".join(
        f"*{r['form']}* (“{r['meaning']}”)" for r in rec.get("roots", []) if r.get("form"))
    out = []
    if roots:
        out.append(f"**Etymology**: {roots}")
    if rec.get("gloss"):
        out.append(f"**The name means**: {rec['gloss']}")
    elif rec.get("meaning_source") == "unrecorded":
        out.append("**The name means**: not recorded")
    say = "" if renamed else " · ".join(x for x in (rec.get("say"), rec.get("ipa")) if x)
    if say:
        out.append(f"**Said**: {say}")
    if rec.get("exonym") and rec["exonym"].lower() not in str(rec.get("name", "")).lower():
        out.append(f"**Called by outsiders**: {rec['exonym']}")
    return out


def _write_tongues_file(codex_dir: str, world_name: str, stats: Dict[str, Any]):
    """
    One page for the world's languages.

    Names here are assembled from tagged morphemes rather than drawn from a
    pool, so every place name has a real derivation — this is the page that
    makes it available to whoever is writing in the vault.
    """
    names = stats.get("names") or {}
    tongues = names.get("tongues") or {}
    etym = names.get("etymology") or {}
    if not tongues:
        return

    from .analysis import published_features
    published = published_features(stats)
    by_lang: Dict[str, list] = {}
    for bucket, entries in etym.items():
        if not isinstance(entries, dict):
            continue
        for fid, rec in entries.items():
            # A name made for a feature no output keeps is not on the map.
            if bucket in published and fid not in published[bucket]:
                continue
            if isinstance(rec, dict) and rec.get("lang"):
                by_lang.setdefault(rec["lang"], []).append((bucket, rec))

    lines = [
        f"# Tongues of {world_name}",
        "",
        "> Every name on the map is built from a dictionary. Each tongue holds a "
        "few dozen morphemes with glosses and semantic domains; each kind of "
        "feature asks for the domains it is about, and a name whose roots say "
        "nothing about the thing is redrawn. The derivations below are how the "
        "names were made, not stories told afterwards.",
        "",
        "A feature speaks the tongue of the nearest hearth, so the language map "
        "is the settlement map. Neighbouring hearths share a dictionary and a "
        "handful of loanwords; distant ones share nothing.",
        "",
    ]
    for key, meta in tongues.items():
        rows = by_lang.get(key, [])
        hearths = resolve_hearth_display_names(
            names, meta, stats.get("name_registry"))
        heading = meta.get("label") or key.capitalize()
        if meta.get("custom"):
            heading += " (a tongue the author defined)"
        lines += [
            f"## {heading}",
            "",
            f"*{meta.get('blurb', '')}*",
            "",
            "**Spoken at**: " + (", ".join(hearths) if hearths
                                 else "no living hearth — the old tongue"),
            f"**Stress**: {_stress_words(meta.get('stress', 'penultimate'))}",
        ]
        if meta.get("parent"):
            lines.append(f"**Descends from**: {meta['parent']}")
        if meta.get("changes"):
            lines.append("**Sound changes**: " + "; ".join(f"`{rule}`" for rule in meta["changes"]))
        if meta.get("sounds"):
            lines.append(f"**Sounds**: {meta['sounds']}")
        if meta.get("sound_rules"):
            lines.append("**Sound rules**: " + " ".join(meta["sound_rules"]))
        if meta.get("loans"):
            lines.append("**Loanwords from**: " + ", ".join(meta["loans"]))
        if meta.get("grammar"):
            lines += ["", "**Grammar notes**", "", *[f"> {line}" if line else ">"
                                                     for line in str(meta["grammar"]).splitlines()]]
        lines += ["", f"{len(rows)} names on the map.", ""]
        if rows:
            lines += ["| name | what it is | roots | means | said |",
                      "|---|---|---|---|---|"]
            for bucket, rec in rows:
                roots = " + ".join(f"*{r['form']}* “{r['meaning']}”"
                                   for r in rec.get("roots", []) if r.get("form"))
                lines.append(f"| **{rec['name']}** | "
                             f"{_BUCKET_LABEL.get(bucket, bucket)} | "
                             f"{roots or '—'} | {rec.get('generated_gloss', rec.get('gloss', '—'))} | "
                             f"{rec.get('say', '—')} |")
            lines.append("")
    lines += ["---", "[[Overview]]"]
    with _page(os.path.join(codex_dir, "Tongues.md")) as f:
        f.write("\n".join(lines))


def _fmt_coord(lat: float, lon: float) -> str:
    ns = "N" if lat >= 0 else "S"
    ew = "E" if lon >= 0 else "W"
    return f"{abs(lat):.1f}°{ns} {abs(lon):.1f}°{ew}"


def _authored_settlement_block(lore: dict, fid: str, *, inherited_faith: str = "",
                               settlements=None) -> list:
    """The author's settlement prose and inherited faith, as vault markdown.

    Inherited faith stays a derived reading, never an override. Its section
    can be edited in the vault just like the town's authored fields.
    """
    from .lore_override import SETTLEMENT_PROSE_LABELS

    entry = (next((row for row in lore.get("settlements") or []
                   if isinstance(row, dict) and str(row.get("id") or "") == fid), None)
             if settlements is None else settlements.get(fid))
    if entry is not None:
        lines: list = []
        for field, label in SETTLEMENT_PROSE_LABELS:
            text = str(entry.get(field) or (inherited_faith if field == "faith" else "")).strip()
            if text:
                lines += ["", f"## {label}", "", text]
        return lines
    return ["", "## Faith", "", inherited_faith] if inherited_faith else []


def _known_for_lines(lore: dict, fid: str, *, catch_notes=None) -> list:
    """What a settlement is known for by name (world/markets.py), if anything."""
    from .markets import catch_note, specialty_line, specialty_of
    item = specialty_of(lore, fid)
    if not item:
        return []
    # A sea catch of a coastal town whose own market lies inland: where it
    # is landed and sold (or landed at the town and carried inland), or
    # that it is not traded.
    link = lambda name: f"[[{name}]]"
    catch = (catch_note(lore, item, link) if catch_notes is None
             else catch_notes.note(item, link))
    return [f"**Known for**: {specialty_line(item)}" + (f" ({catch})" if catch else "")]


def keep_city_page_ids(stats, previous, pairs):
    """Carry Obsidian anchors with matched places when their indices move.

    Only exceptions need saving. Reserve surviving pages' anchors before
    allocating new ones, so a town taking an old number cannot take its notes.
    Place references in the simulation still use the current numbers.
    """
    prior = (previous or {}).get("vault_city_ids") or {}
    current = (stats.get("names") or {}).get("cities") or {}
    if pairs is None:
        if prior:
            stats["vault_city_ids"] = {k: v for k, v in prior.items() if k in current}
        return
    matched = pairs.get("cities") or {}
    anchors, used = {}, set()
    for key in sorted(current, key=lambda k: (k not in matched, k)):
        old = matched.get(key)
        stem = prior.get(old, old) if old else key
        ident = stem
        suffix = 1
        while ident in used:
            suffix += 1
            ident = f"{stem}-{suffix}"
        used.add(ident)
        if ident != key:
            anchors[key] = ident
    if anchors:
        stats["vault_city_ids"] = anchors


def _write_city_files(cities_dir: str, lore: dict, stats: dict,
                      culture_pages: Dict[str, Any],
                      settlement_lands: Dict[str, list[str]] | None = None,
                      media: dict | None = None,
                      chains: Dict[str, list] | None = None,
                      detailed_realm_ids: set | None = None):
    """
    One stub page per settlement so every [[Capital]] / [[City]] link in the
    vault resolves. The physics supplies coordinates, character, climate and
    biome; the prose section is left empty for the author. ``chains`` is
    each settlement's divisions in a world divided deeper than its provinces.
    ``detailed_realm_ids`` are the realms with their own page; a capital of
    any other realm links its realm's row in Other_Polities.
    """
    names = stats.get("names") or {}
    city_names = names.get("cities") or {}
    page_ids = stats.get("vault_city_ids") or {}
    realms = lore.get("realms", [])
    settlement_lands = settlement_lands or {}
    from .settlement_faith import settlement_faiths
    faiths = settlement_faiths(lore)
    from .markets import CatchNotes
    catch_notes = CatchNotes(lore)
    # First-match semantics, as the individual lore readers use. These
    # lookups belong to this drawing only: the next save reads its new lore.
    settlements = {}
    for row in lore.get("settlements") or []:
        if isinstance(row, dict):
            settlements.setdefault(str(row.get("id") or ""), row)
    provinces = {}
    for row in lore.get("provinces") or []:
        if isinstance(row, Mapping):
            members = row.get("settlements") or []
            if not isinstance(members, (list, tuple, set, dict)):
                # Retain the original membership reader for non-list input.
                provinces = None
                break
            for member in members:
                if isinstance(member, str):
                    provinces.setdefault(member, row)
    media = media or {}
    written = set()
    from .nations import settlement_roles
    roles = settlement_roles(names)

    def _path(city_name, i):
        base = page_stem(city_name, "cities") or f"City_{i}"
        return os.path.join(cities_dir, _unique(base, written) + ".md")

    city_plan_records = {
        str(row.get("key")): row
        for row in (stats.get("city_plans") or []) if isinstance(row, dict)}
    for i, c in enumerate(stats.get("cradles", [])):
        cid = f"C{i + 1}"
        name = city_names.get(cid)
        if not name and i < len(realms):
            name = realms[i].get("capital")
        if not name:
            name = f"City {i + 1}"
        realm = realms[i].get("name") if i < len(realms) else None
        culture = realms[i].get("culture_name") if i < len(realms) else None
        culture_target = (culture_pages["by_id"].get(
            str(realms[i].get("culture_id") or ""), culture)
            if i < len(realms) else culture)

        role = f"**Role**: Capital of [[{realm}]]" if realm else "**Role**: Capital hearth"
        lines = _page_properties(
            "settlement", ident=page_ids.get(cid, cid), realm=f"[[{realm}]]" if realm else None,
            culture=_culture_link(culture, culture_target) if culture else None,
            role=roles.get(cid, "capital").lower(), location=(c.get("lat"), c.get("lon")))
        lines += [
            f"# {name}",
            "",
            "**Role**: City" if roles.get(cid) == "City" else role,
            f"**Coordinates**: `{_fmt_coord(c.get('lat', 0), c.get('lon', 0))}`",
            f"**Character**: {c.get('kind', 'settlement')}",
            f"**Biome**: {c.get('biome', '—')}",
            f"**Climate**: {c.get('temp_annual_c', 0):z.1f} °C mean · "
            f"{c.get('precip_mm', 0):,.0f} mm/yr · "
            f"{to_the_sea(c)}",
            f"**Elevation**: {c.get('elevation_m', 0):z,.0f} m · "
            f"**Basin**: {c.get('drainage_km2', 0) / 1e3:,.0f} k km²",
        ]
        if culture:
            lines.append(f"**Culture**: {_culture_link(culture, culture_target)}")
        if settlement_lands.get(cid):
            lines.append(
                f"**Natural region**: {', '.join(settlement_lands[cid])}")
        lines.extend(_known_for_lines(lore, cid, catch_notes=catch_notes))
        lines.extend(_division_lines(lore, cid, chains, provinces=provinces))
        plan = city_plan_records.get(cid)
        if plan and cid in media:
            lines.extend(["", f"**City plan**: {plan.get('why', 'schematic local detail')}",
                          "", f"![City plan](../{media[cid]})", ""])
        lines += _etymology_block(etymology_for(stats, "cities", cid))
        lines += _authored_settlement_block(lore, cid, inherited_faith=faiths.get(cid, ""),
                                            settlements=settlements) or [
            "",
            "## Geography",
            "",
            "## History",
            "",
            "> *Unwritten — this page is yours.*",
        ]
        lines += [
            "",
            "---",
            f"[[Overview]]" + (f" | [[{realm}]]" if realm else "") + " | [[Timeline]]",
        ]
        with _page(_path(name, i + 1)) as f:
            f.write("\n".join(lines))

    # Most realms are seated in a regional centre or a town, not a founding
    # hearth. Their capitals' pages say so, as the realm pages, regiments and
    # provinces do, and a capital town has a page for its realm's [[link]].
    from .provinces import capitals as capital_ids
    by_id = {str(row.get("id")): row for row in realms if isinstance(row, dict)}
    detailed = set(by_id) if detailed_realm_ids is None else set(detailed_realm_ids)
    capital_of = {key: _realm_link_for_land(by_id[realm_id], detailed)
                  for key, realm_id in capital_ids(lore, stats).items() if realm_id in by_id}
    for i, c in enumerate(stats.get("secondary_centres", [])):
        sid = f"s{i + 1}"
        name = city_names.get(sid) or f"Settlement {i + 1}"
        realm = capital_of.get(sid)
        lines = _page_properties("settlement", ident=page_ids.get(sid, sid), realm=realm,
                                 role=roles.get(sid, "capital" if realm else "secondary centre").lower(),
                                 location=(c.get("lat"), c.get("lon")))
        lines += [
            f"# {name}",
            "",
            f"**Role**: Capital of {realm} · secondary centre" if realm else
            "**Role**: City" if roles.get(sid) == "City" else "**Role**: Secondary centre / trade-founded town",
            f"**Coordinates**: `{_fmt_coord(c.get('lat', 0), c.get('lon', 0))}`",
            f"**Character**: {c.get('kind', 'settlement')}",
            f"**Biome**: {c.get('biome', '—')}",
            f"**Rainfall**: {c.get('precip_mm', 0):,.0f} mm/yr · "
            f"**Elevation**: {c.get('elevation_m', 0):z,.0f} m",
        ]
        if settlement_lands.get(sid):
            lines.append(
                f"**Natural region**: {', '.join(settlement_lands[sid])}")
        lines.extend(_known_for_lines(lore, sid, catch_notes=catch_notes))
        lines.extend(_division_lines(lore, sid, chains, provinces=provinces))
        if sid in media:
            lines.extend(["", f"![City plan](../{media[sid]})", ""])
        lines.extend(_etymology_block(etymology_for(stats, "cities", sid)))
        lines.extend(_authored_settlement_block(lore, sid, inherited_faith=faiths.get(sid, ""),
                                               settlements=settlements) or [
            "",
            "## History",
            "",
            "> *Unwritten — this page is yours.*",
        ])
        lines.extend(["", "---", "[[Overview]]" + (f" | {realm}" if realm else "") + " | [[Timeline]]"])
        with _page(_path(name, i + 100)) as f:
            f.write("\n".join(lines))

    # A town the author has written about earns a page, and so does a town a
    # realm is seated in: its realm's pages link it. The other four hundred do
    # not get one: the vault would drown in stubs nobody asked for, and a
    # [[link]] to a town is only made by writing about it.
    described = set(settlements)
    for i, c in enumerate(stats.get("towns", [])):
        tid = f"t{i + 1}"
        realm = capital_of.get(tid)
        if tid not in described and not realm and tid not in roles:
            continue
        name = city_names.get(tid) or f"Town {i + 1}"
        lines = _page_properties("settlement", ident=page_ids.get(tid, tid), realm=realm,
                                 role=roles.get(tid, "capital" if realm else "town").lower(),
                                 location=(c.get("lat"), c.get("lon")))
        lines += [
            f"# {name}",
            "",
            f"**Role**: Capital of {realm} · town" if realm else
            "**Role**: City" if roles.get(tid) == "City" else "**Role**: Town",
            f"**Coordinates**: `{_fmt_coord(c.get('lat', 0), c.get('lon', 0))}`",
            f"**Character**: {c.get('kind', 'settlement')}",
            f"**Biome**: {c.get('biome', '—')}",
            f"**Elevation**: {c.get('elevation_m', 0):z,.0f} m",
        ]
        if settlement_lands.get(tid):
            lines.append(
                f"**Natural region**: {', '.join(settlement_lands[tid])}")
        lines.extend(_known_for_lines(lore, tid, catch_notes=catch_notes))
        lines.extend(_division_lines(lore, tid, chains, provinces=provinces))
        lines.extend(_etymology_block(etymology_for(stats, "cities", tid)))
        lines.extend(_authored_settlement_block(lore, tid, inherited_faith=faiths.get(tid, ""),
                                               settlements=settlements))
        lines.extend(["", "---", "[[Overview]]" + (f" | {realm}" if realm else "") + " | [[Timeline]]"])
        with _page(_path(name, i + 1000)) as f:
            f.write("\n".join(lines))


def _write_lands_index(codex_dir: str, world_name: str, regions: list,
                       land_pages: Dict[str, dict]) -> None:
    lines = [f"# Lands of {world_name}", ""]
    if not regions:
        lines.extend([
            ("> Natural-region data is unavailable for this world. Legacy "
             "worlds remain usable, but CartoVox cannot reconstruct region "
             "boundaries without saved physiography."),
            "",
            "[[Overview]]",
        ])
    else:
        lines.extend([
            ("> Natural regions are measured from the saved relief, climate, "
             "water and surface fields. They are physical places, distinct "
             "from political realms and author-chosen Regional Lenses."),
            "",
        ])
        grouped: Dict[str, list] = {}
        for region in regions:
            grouped.setdefault(
                str(region.get("landform") or "other"), []).append(region)
        for landform in sorted(grouped):
            lines.extend([f"## {landform.replace('_', ' ').title()}", ""])
            ordered = sorted(grouped[landform], key=lambda row: (
                -float(row.get("area_km2") or 0.0),
                _land_display_name(row).casefold(), str(row.get("id"))))
            for region in ordered:
                target = land_pages.get(str(region.get("id")))
                if not target:
                    continue
                area = region.get("area_km2")
                suffix = (f" — {float(area):,.0f} km²"
                          if isinstance(area, (int, float)) else "")
                lines.append(f"- {target['wiki']}{suffix}")
            lines.append("")
        lines.extend(["---", "[[Overview]]"])
    with _page(os.path.join(codex_dir, "Lands.md")) as handle:
        handle.write("\n".join(lines).rstrip() + "\n")


def _land_measurement(value: Any, suffix: str = "") -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, float):
        text = f"{value:z,.1f}"
    elif isinstance(value, int):
        text = f"{value:,}"
    else:
        text = str(value)
    return text + suffix


def _realm_link_for_land(realm: dict, detailed_ids: set[str]) -> str:
    name = str(realm.get("name") or realm.get("id") or "Unnamed realm")
    if str(realm.get("id") or "") in detailed_ids:
        return f"[[{name}]]"
    return f"[[Other_Polities|{_wiki_alias(name)}]]"


def _write_land_files(lands_dir: str, regions: list,
                      land_pages: Dict[str, dict], lore: dict, stats: dict,
                      presentation: dict, region_links: dict, *, publication_dir=None) -> None:
    if not regions:
        return
    from .publication_cache import ResultMemo, json_digest

    memo = ResultMemo(publication_dir, "compendium-land-pages") if publication_dir else None
    details = region_details({"regions": regions})
    detailed_ids = {
        str(realm.get("id") or "")
        for realm in presentation.get("detailed_realms") or []
    }
    realms_by_key = {}
    for fallback, realm in enumerate(lore.get("realms") or []):
        try:
            owner = int((realm.get("provenance") or {}).get(
                "realm_owner_id", fallback))
        except (TypeError, ValueError, OverflowError):
            owner = fallback
        realms_by_key[f"C{owner + 1}"] = _realm_link_for_land(realm, detailed_ids)
    city_names = (stats.get("names") or {}).get("cities") or {}

    for source in regions:
        identity = str(source.get("id") or "")
        target = land_pages.get(identity)
        if not target:
            continue
        detail = details.get(identity) or dict(source)
        links = region_links.get(identity) or {}
        realm_refs = {key: realms_by_key[key] for row in links.get("realms") or []
                      if isinstance(row, dict) and (key := str(row.get("realm_id"))) in realms_by_key}
        city_refs = {key: city_names[key] for row in links.get("settlements") or []
                     if isinstance(row, dict) and (key := str(row.get("id"))) in city_names}
        neighbour_refs = {key: land_pages[key]["wiki"] for row in detail.get("neighbours") or []
                          if isinstance(row, dict) and (key := str(row.get("id"))) in land_pages}
        inputs = (identity, source.get("landform"), source.get("centroid"),
                  detail, target["name"], links, realm_refs, city_refs, neighbour_refs)
        key = json_digest(inputs) if memo is not None else None
        text = memo.get(key) if memo is not None else None
        if not isinstance(text, str):
            text = _land_page_body(*inputs)
            if memo is not None:
                memo.put(key, text)
        with _page(os.path.join(lands_dir, target["filename"])) as handle:
            handle.write(text)
    if memo is not None and memo.misses:
        memo.save()


def _land_page_body(identity, landform, centroid, detail, title, links, realm_links, city_names,
                    neighbours):
    centroid = centroid or {}
    lines = _page_properties(
        "land", ident=identity, landform=landform,
        location=((centroid.get("latitude_deg"), centroid.get("longitude_deg"))
                  if isinstance(centroid, dict) else None))
    lines += [f"# {title}", ""]
    label = str(detail.get("label") or "natural region")
    lines.extend([
        (f"> A **{label}** measured from saved simulation cells. "
         "This page reports the generated ground; it does not add "
         "sub-cell geography or authorial canon."),
        "",
        "## Measured Character",
        f"- **Stable region ID**: `{identity}`",
    ])
    for fact_label, fact_value in (
        ("Landform", detail.get("landform")),
        ("Character", detail.get("character")),
        ("Area", _land_measurement(detail.get("area_km2"), " km²")),
        ("Share of land", _land_measurement(
            (float(detail["area_share"]) * 100.0
             if detail.get("area_share") is not None else None), "%")),
        ("Regional relief", _land_measurement(detail.get("relief_m"), " m")),
        ("Distance to coast", _land_measurement(
            detail.get("coast_distance_km"), " km")),
        ("Mean temperature", _land_measurement(
            detail.get("temperature_c"), " °C")),
        ("Moisture index", _land_measurement(
            detail.get("moisture_index"))),
    ):
        if fact_value is not None:
            lines.append(f"- **{fact_label}**: {fact_value}")
    elevation = detail.get("elevation_m") or {}
    if isinstance(elevation, dict) and any(
            elevation.get(key) is not None for key in ("min", "median", "max")):
        parts = [
            f"{key} {_land_measurement(elevation.get(key), ' m')}"
            for key in ("min", "median", "max")
            if elevation.get(key) is not None
        ]
        lines.append(f"- **Elevation**: {' · '.join(parts)}")
    centroid = detail.get("centroid") or {}
    if isinstance(centroid, dict) and (
            centroid.get("latitude_deg") is not None and
            centroid.get("longitude_deg") is not None):
        lines.append(
            f"- **Centroid**: `{_fmt_coord(float(centroid['latitude_deg']), float(centroid['longitude_deg']))}`")
    biome = detail.get("dominant_biome") or {}
    bedrock = detail.get("dominant_bedrock") or {}
    if isinstance(biome, dict) and biome.get("name"):
        lines.append(f"- **Dominant biome**: {biome['name']}")
    if isinstance(bedrock, dict) and bedrock.get("name"):
        lines.append(f"- **Dominant bedrock**: {bedrock['name']}")

    lines.extend(["", "## Realms"])
    realm_lines = []
    for overlap in links.get("realms") or []:
        if not isinstance(overlap, dict):
            continue
        realm_link = realm_links.get(str(overlap.get("realm_id")))
        if realm_link is None:
            continue
        suffix = ""
        if overlap.get("share_of_region_pct") is not None:
            suffix = (f" — {overlap['share_of_region_pct']:g}% of this "
                      "region lies in the realm")
        realm_lines.append(
            f"- {realm_link}{suffix}")
    lines.extend(realm_lines or ["- *No simulated realm overlaps this region.*"])

    lines.extend(["", "## Settlements"])
    settlement_lines = []
    for settlement in links.get("settlements") or []:
        if not isinstance(settlement, dict) or not settlement.get("id"):
            continue
        settlement_id = str(settlement["id"])
        fallback = ("Capital " + settlement_id[1:]
                    if settlement_id.startswith("C") else
                    "Settlement " + settlement_id[1:])
        name = str(city_names.get(settlement_id) or fallback)
        role = {"capital": "capital", "city": "city"}.get(settlement.get("kind"), "secondary centre")
        settlement_lines.append(f"- [[{name}]] — {role}")
    lines.extend(settlement_lines or ["- *No generated settlement lies inside this region.*"])

    lines.extend(["", "## Neighbours"])
    neighbour_lines = []
    for neighbour in detail.get("neighbours") or []:
        if not isinstance(neighbour, dict):
            continue
        wiki = neighbours.get(str(neighbour.get("id")))
        if wiki is not None:
            neighbour_lines.append(f"- {wiki}")
    lines.extend(neighbour_lines or ["- *No touching natural region is recorded.*"])
    lines.extend(["", "---", "[[Lands]] | [[Overview]]"])
    return "\n".join(lines).rstrip() + "\n"


def _question_note_title(question: dict) -> str:
    title = str(question.get("question") or "Author decision").strip()
    realm = str(question.get("realm_name") or "").strip()
    return f"{realm}: {title}" if realm else title


def _note_body(markdown: str) -> str:
    """Nest note headings under their title, leaving fenced examples intact."""
    rows, fence = [], None
    for line in markdown.splitlines():
        marker = re.match(r"^\s*(`{3,}|~{3,})", line)
        if marker:
            token = marker[1]
            if fence is None:
                fence = token
            elif token[0] == fence[0] and len(token) >= len(fence):
                fence = None
        if fence is None and re.match(r"^#{1,2}\s", line):
            line = "### " + line.lstrip("# ")
        rows.append(line)
    return "\n".join(rows)


def note_tags_line(tags: list) -> str:
    """The line under a note's heading on ``Author_Notes.md`` that gives its
    tags as Obsidian reads them inline (world/vault_sync.py reads it back)."""
    return "Tags: " + " ".join(f"#{tag}" for tag in tags)


def _write_author_notes(codex_dir: str, notes: dict, questions: list | None = None,
                        meta: dict | None = None):
    """``Author_Notes.md``: a section per note. A note's tags are a line of
    inline tags under its heading, so Obsidian's tag search finds the note
    itself, and every note's tags are the page's ``tags`` property too."""
    meta = meta or {}
    tags_of = {slug: list((meta.get(slug) or {}).get("tags") or []) for slug in notes}
    every = list(dict.fromkeys(tag for slug in notes for tag in tags_of[slug]))
    lines = [
        *properties_lines({"tags": every}),
        "# Author's Notes",
        "",
        "> Decisions written by the author, kept with the world through regeneration.",
        "",
    ]
    titles = {(q.get("override_target") or {}).get("note_slug"): _question_note_title(q)
              for q in questions or [] if (q.get("override_target") or {}).get("note_slug")}
    for slug in dict.fromkeys([*notes, *titles]):
        md = str(notes.get(slug) or "")
        first = re.match(r"^\s*#{1,6}\s+([^\n]+)\n?", md)
        title = titles.get(slug) or (first[1] if first else str(slug).replace("_", " ").replace("-", " ").capitalize())
        if first and (slug not in titles or first[1].strip() == title
                      or title.endswith(": " + first[1].strip())):
            md = md[first.end():].lstrip()
        lines.append(f"## {title}")
        lines.append("")
        if tags_of.get(slug):
            lines.extend([note_tags_line(tags_of[slug]), ""])
        lines.append(_note_body(md) if slug in notes else "*Unanswered — this decision is yours.*")
        lines.append("")
    with _page(os.path.join(codex_dir, "Author_Notes.md")) as f:
        f.write("\n".join(lines))


#: The author's page for the series premise and canon decisions. It lives in
#: ``codex/`` itself, outside the generated namespace that every rebuild
#: deletes, and is written once: an existing page is never touched.
CONTINUITY_LOG = "Continuity_Log"


def _ensure_continuity_log(codex_dir: str) -> None:
    page = "\n".join([
        "# Continuity Log",
        "",
        "> Your page. CartoVox wrote it once and never rewrites it. Pages under "
        "`_generated/` are redrawn on every rebuild, so keep what you write here "
        "or anywhere else outside that folder.",
        "",
        "## Series premise",
        "",
        "> *Logline — one sentence. Who wants what, what stands in the way.*",
        "",
        "## Continuity log",
        "",
        "- Record every canon decision here with a date. A rename, a ruler or a "
        "timeline event also belongs in CartoVox, where it is kept in "
        "`lore_overrides.json` and survives re-simulation.",
        "- The Manuscript's Checks read this page. A line that names what a "
        "finding is about and says what your book says settles it: \"Highport "
        "is a city in the books\", \"Eastwatch lies forty miles from Highport "
        "by the old road\". Checks list it as settled, never as a contradiction.",
        "",
    ])
    try:
        with open(os.path.join(codex_dir, CONTINUITY_LOG + ".md"), "x", encoding="utf-8") as f:
            f.write(page)
    except FileExistsError:
        pass


def _write_novel_scaffold(novels_dir: str, world_name: str, lore: dict):
    """A series bible plus a per-book template, so the novels start from the canon."""
    realm_links = "\n".join(
        f"- [[{r['name']}]] — {r.get('government_type') or 'realm'}, capital [[{r.get('capital', '—')}]]"
        for r in lore.get("realms", []))
    hook_links = "\n".join(
        f"- {i + 1}. {h.get('title', '')} ({h.get('category', '')})"
        for i, h in enumerate(lore.get("story_hooks", [])))

    bible = [
        f"# {world_name} — Series Bible",
        "",
        "> The single source of truth for the novel series. Everything here links "
        "back to generated canon; where the canon is silent, the author decides "
        "and records it.",
        "",
        "## Canon rules",
        "- Names, geography and measurements are **deterministic from the seed** — "
        "map, dossier and vault always agree.",
        "- Author edits (renames, rulers, timeline events, notes) live in "
        "`lore_overrides.json` and survive regeneration and re-simulation.",
        "- The physical world obeys its own physics: rain shadows, wind belts, "
        "rivers and realms are consistent. Let the map answer before inventing.",
        "",
        "## Your premise and continuity log",
        f"- Write them in [[{CONTINUITY_LOG}]]. This page sits in `_generated/` "
        "and is redrawn on every rebuild, so anything written here is lost; "
        f"[[{CONTINUITY_LOG}]] is yours and CartoVox never rewrites it.",
        "",
        "## The stage",
        # "Generated yet" read as if a later step would fill these in; a world
        # whose realms are left to the author gets them only when drawn.
        realm_links or f"- {NO_REALMS_YET}",
        "",
        "## Working story seeds",
        hook_links or ("- No story seeds yet: they hang on the realms' capitals "
                       "and frontiers." if not lore.get("realms") else
                       "- No story seeds are recorded for this world."),
        "",
        "## Books",
        "- [ ] Book 1 — copy `_generated/novels/_template/` to a folder of your "
        "own outside `_generated/` and start there.",
        "",
    ]
    codex_root = os.path.dirname(novels_dir)
    with _page(os.path.join(codex_root, "Novel_Series_Bible.md")) as f:
        f.write("\n".join(bible))

    template_dir = os.path.join(novels_dir, "_template")
    _folder(template_dir)

    plan = [
        "# Novel Plan — Working Title",
        "",
        "**Status**: outline / drafting / revising",
        "",
        "## Logline",
        "> One sentence: protagonist, goal, obstacle.",
        "",
        "## Setting",
        # Left blank rather than `[[]]`, which Obsidian renders as a broken
        # link rather than as an empty field. The sibling prompts in these
        # templates are plain blanks, so these are too.
        "- Realm: *(link the realm page, e.g. `[[Name]]`)*",
        "- Key locations: *(link each place page)*",
        "- Era: (see [[Timeline]])",
        "",
        "## Synopsis (3 paragraphs)",
        "",
        "## Continuity checklist",
        "- [ ] Distances and travel times match the atlas",
        "- [ ] Climate/biome matches the map for every scene",
        "- [ ] Names come from the correct language family",
        f"- [ ] New canon decisions recorded in [[{CONTINUITY_LOG}]] and `lore_overrides.json`",
    ]
    with _page(os.path.join(template_dir, "Novel_Plan.md")) as f:
        f.write("\n".join(plan))

    chars = [
        "# Characters",
        "",
        "## Protagonist",
        "- **Name**:",
        "- **Culture**: *(link the culture page — names should follow its "
        "language family)*",
        "- **Want / Need**:",
        "- **Flaw**:",
        "- **Voice**:",
        "",
        "## Antagonist",
        "- **Name**:",
        "- **Realm / faction**: *(link the realm page)*",
        "- **Want / Need**:",
        "",
        "## Supporting cast",
        "- ",
    ]
    with _page(os.path.join(template_dir, "Characters.md")) as f:
        f.write("\n".join(chars))

    beats = [
        "# Beat Sheet — Three Acts",
        "",
        "## Act I (setup)",
        "- [ ] Opening image — a place on the map, a season from the climate data",
        "- [ ] Inciting incident",
        "- [ ] Break into two",
        "",
        "## Act II (escalation)",
        "- [ ] Midpoint reversal",
        "- [ ] All is lost",
        "",
        "## Act III (resolution)",
        "- [ ] Climax — anchor it to a real location and its geography",
        "- [ ] Closing image",
        "",
        "> Keep a travel map: trace the route on the atlas and check it against "
        "roads, sea lanes and realm frontiers.",
    ]
    with _page(os.path.join(template_dir, "Beat_Sheet.md")) as f:
        f.write("\n".join(beats))
