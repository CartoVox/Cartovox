"""Build the City builder's Showcase: finished example cities that ship with CartoVox.

Run from the repository root with the application's Python::

    python tools/build_city_showcase.py                 # pictures and facts of the shipped cities
    python tools/build_city_showcase.py --plan          # plan every city again from its build
    python tools/build_city_showcase.py --plan --only skelvik

``web/assets/city-showcase/catalogue.json`` holds the hand-written part of each
entry: its id, name, About text and ``build`` (the town site, people, seed,
farming, culture, city style and look the City builder plans it from). This
tool starts a studio server over a throwaway library and, in a headless
browser, drives the City builder itself:

* with ``--plan`` (or when an entry has no city yet) it plans the city from its
  build through the blank map's Town in 3 steps, writes its About text as an
  author does, and saves it as a standalone city (the snapshot a Discover share
  carries, world/city_document.py ``portable_save``) in
  ``web/assets/city-showcase/<id>/city.json``;
* it then opens a copy of that shipped city exactly as Showcase's "Open a copy"
  does, and from the opened city takes its facts (metres and counts; the
  dialog shows them in the reader's units) and its picture: the builder's own
  whole-plan export, stored as a small WebP in
  ``web/assets/city-showcase/<id>/picture.webp``.

The whole folder must stay under ``MAX_SHOWCASE_BYTES``.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.build_discover_catalogue import Studio  # noqa: E402

FOLDER = ROOT / "web" / "assets" / "city-showcase"
CATALOGUE = FOLDER / "catalogue.json"
KIND = "cartovox-city-showcase"
SCHEMA_VERSION = 1
MAX_SHOWCASE_BYTES = 2_500_000
PICTURE_PX = 960
PICTURE_QUALITY = 76
#: Drawn at this many metres a pixel, then made smaller: the export draws houses only
#: at a street map's scale, and a picture of blocks alone reads as an empty town.
PICTURE_MPP = 0.8
BUILDER = "window.CartoVoxCityBuilder"
SETTLED = (f"{BUILDER}?.state.doc && !{BUILDER}.state.busy && !{BUILDER}.editor.busy && !{BUILDER}.state.naming"
           f" && {BUILDER}.view.cache.size>0 && {BUILDER}.view.pending.size===0")

# The facts a city's dialog lists, read from the opened city with the builder's own
# modules: its frame and terrain grid, its water, its look, and its town.
FACTS_JS = """async () => {
  const B = window.CartoVoxCityBuilder, doc = B.editor.doc, h = doc.header;
  const {fieldFromDocument} = await import('./cartovox-city-terrain.js');
  const {decodeChunk} = await import('./cartovox-city-doc.js');
  const {cityStats, districtTypeLabel} = await import('./city-editor.js');
  const {foodAndFields} = await import('./city-supply.js');
  const {styleFor} = await import('./cartovox-city-art-styles.js');
  const {CITY_STYLES, CITY_CULTURES} = await import('./cartovox-city-styles.js');
  const field = doc.terrain || fieldFromDocument(h.terrain, doc.terrainFiles.height, doc.terrainFiles.water);
  const wet = field.waterGrid();
  let water = 0;
  for (const cell of wet) if (cell >= 0) water++;
  const bodies = doc.terrainFiles.water?.bodies || [];
  let streets = 0;
  for (const d of h.plan.districts) {
    const bytes = doc.chunks.get(d.id);
    if (!bytes) continue;
    const s = decodeChunk(bytes).streets;
    for (let i = 0; i < s.count; i++) {
      for (let v = s.offsets[i] + 1; v < s.offsets[i + 1]; v++) {
        streets += Math.hypot(s.coords[2*v] - s.coords[2*v-2], s.coords[2*v+1] - s.coords[2*v-1]);
      }
    }
  }
  const tally = new Map();
  for (const d of h.plan.districts) {
    if (d.type === 'network') continue;
    // A town planned whole is laid out in wards (cartovox-city-districts.js).
    const label = districtTypeLabel(d) || 'Ward';
    tally.set(label, (tally.get(label) || 0) + 1);
  }
  const places = (await B.view.pool.run('key', {}, {priority: 4})).places;
  const [, , w, hgt] = h.frame.extent;
  const look = styleFor(h.style?.palette || 'plan');
  return {
    width_m: Math.round(w), height_m: Math.round(hgt), area_km2: +(w * hgt / 1e6).toFixed(3),
    grid: {cols: h.terrain.cols, rows: h.terrain.rows, cell_m: h.terrain.cell_m},
    water_share: +(water / wet.length).toFixed(3),
    rivers: bodies.filter(b => b.kind === 'river' || b.kind === 'canal').length,
    plan_style: CITY_STYLES.find(s => s.id === h.recipe.cityStyle)?.name || null,
    culture: CITY_CULTURES.find(c => c.id === h.recipe.settlement?.culture)?.label || null,
    look: look.label || null,
    people: h.population.placed, buildings: h.stats.buildings, streets_m: Math.round(streets),
    bridges: cityStats(h).bridges, fields: foodAndFields(doc).fields.length,
    places: {count: places.length, names: places.map(p => p.name).filter(Boolean).slice(0, 8)},
    districts: [...tally].map(([label, count]) => ({label, count})).sort((a, b) => b.count - a.count || a.label.localeCompare(b.label)),
  };
}"""

PICTURE_JS = """async (mpp) => {
  const {exportArea, exportPng} = await import('./city-export.js');
  const view = CartoVoxCityBuilder.view;
  const area = exportArea(view, 'whole');
  const out = await exportPng(view, {area, mpp});
  const reader = new FileReader();
  return await new Promise(resolve => {
    reader.onload = () => resolve(reader.result.split(',')[1]);
    reader.readAsDataURL(new Blob(out.parts));
  });
}"""

SNAPSHOT_JS = """async () => {
  const {packForSave} = await import('./cartovox-city-doc.js');
  const snapshot = await packForSave(CartoVoxCityBuilder.editor.doc);
  snapshot.document = structuredClone(snapshot.document);
  snapshot.document.frame.site = null;
  delete snapshot.document.recipe.worldContext;
  return JSON.stringify(snapshot);
}"""


def arguments():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--plan", action="store_true", help="plan each city again from its build")
    parser.add_argument("--only", nargs="*", default=[], help="only these entry ids")
    parser.add_argument("--port", type=int, default=8269)
    parser.add_argument("--sandbox", type=Path, help="the throwaway library (default: a new temporary folder)")
    return parser.parse_args()


def port_is_free(port: int) -> bool:
    """True when nothing listens on the port: a server already there would answer for ours."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        # A port a closed server left waiting is free; one a server listens on is not.
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def folder_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def settle(page) -> None:
    page.wait_for_function(SETTLED, timeout=300_000)


def plan(page, studio: Studio, row) -> dict:
    """Plan the entry's city from its build as an author does, and return its snapshot."""
    build = row["build"]
    page.goto(studio.base + "/city-builder.html")
    page.wait_for_function(f"!!{BUILDER}")
    page.locator("#city-name").fill(row["name"])
    page.locator("#city-population").fill(str(build["people"]))
    page.locator("#city-seed").fill(str(build["seed"]))
    page.evaluate("""build => {
      const set = (id, value) => {
        const field = document.getElementById(id);
        field.value = value;
        field.dispatchEvent(new Event('change', {bubbles: true}));
      };
      set('city-farming', build.farming || 'temperate');
      set('city-culture', build.culture || '');
      set('city-plan-style', build.style || 'as-grown');
    }""", build)
    page.locator(f"#city-quick [data-site={build['site']}]").click()
    page.locator(f"#city-quick [data-palette={build['look']}]").click()
    settle(page)
    page.evaluate("about => CartoVoxCityBuilder.editor.run({type:'city.set',changes:{about}},'About')", row["about"])
    settle(page)
    from world.city_document import portable_save
    return portable_save(json.loads(page.evaluate(SNAPSHOT_JS)))


def picture_and_facts(page, studio: Studio, row) -> tuple[bytes, dict]:
    """Open a copy of the shipped city as Open a copy does; its picture and facts."""
    city = json.loads((ROOT / "web" / row["city"]).read_text(encoding="utf-8"))
    saved = studio.post("/api/cities", city)
    page.goto(studio.base + "/city-builder.html?" + "city=" + saved["document"]["id"])
    settle(page)
    facts = page.evaluate(FACTS_JS)
    data = base64.b64decode(page.evaluate(PICTURE_JS, PICTURE_MPP))
    return data, facts


def webp(data: bytes, path: Path) -> None:
    from PIL import Image
    with Image.open(io.BytesIO(data)) as image:
        image = image.convert("RGB")
        if image.width > PICTURE_PX:
            image = image.resize((PICTURE_PX, round(image.height * PICTURE_PX / image.width)), Image.LANCZOS)
        path.parent.mkdir(parents=True, exist_ok=True)
        image.save(path, "WEBP", quality=PICTURE_QUALITY, method=6)


def main():
    args = arguments()
    catalogue = json.loads(CATALOGUE.read_text(encoding="utf-8"))
    rows = catalogue["cities"]
    unknown = set(args.only) - {row["id"] for row in rows}
    if unknown:
        sys.exit("Unknown showcase city: " + ", ".join(sorted(unknown)))
    if not port_is_free(args.port):
        sys.exit(f"Port {args.port} is in use; choose another with --port")
    sandbox = args.sandbox or Path(tempfile.mkdtemp(prefix="cvx-city-showcase-"))
    sandbox.mkdir(parents=True, exist_ok=True)
    studio = Studio(sandbox, args.port)
    from playwright.sync_api import sync_playwright
    try:
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": 1440, "height": 900}, reduced_motion="reduce")
            for row in rows:
                if args.only and row["id"] not in args.only:
                    continue
                row["city"] = f"assets/city-showcase/{row['id']}/city.json"
                row["picture"] = f"assets/city-showcase/{row['id']}/picture.webp"
                target = ROOT / "web" / row["city"]
                if args.plan or not target.is_file():
                    snapshot = plan(page, studio, row)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(json.dumps(snapshot, separators=(",", ":"), ensure_ascii=False) + "\n",
                                      encoding="utf-8")
                data, row["facts"] = picture_and_facts(page, studio, row)
                webp(data, ROOT / "web" / row["picture"])
                print(f"{row['id']}: {row['facts']['people']} people, {row['facts']['buildings']} buildings, "
                      f"city {target.stat().st_size / 1e3:.0f} kB, picture "
                      f"{(ROOT / 'web' / row['picture']).stat().st_size / 1e3:.0f} kB")
                catalogue.update(kind=KIND, schema_version=SCHEMA_VERSION)
                CATALOGUE.write_text(json.dumps(catalogue, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
            browser.close()
    finally:
        studio.close()
        if not args.sandbox:
            shutil.rmtree(sandbox, ignore_errors=True)
    size = folder_bytes(FOLDER)
    print(f"showcase: {len(rows)} cities, {size / 1e6:.2f} MB")
    if size > MAX_SHOWCASE_BYTES:
        sys.exit(f"over the {MAX_SHOWCASE_BYTES} byte budget")


if __name__ == "__main__":
    main()
