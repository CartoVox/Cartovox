"""UF21: one Climate place, not a Climate panel beside a Climate Lab.

The two surfaces read and changed the same world through the same endpoints
and the same rebuild. This guard keeps the merge honest: one Tools tile and
one panel, every control from both old surfaces still present, and no entry
point left pointing at the retired tile.
"""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
REGISTRY = (WEB / "surface-registry.js").read_text(encoding="utf-8")
WORKSPACE = (WEB / "world-workspace.js").read_text(encoding="utf-8")

#: Every control the two old panels exposed, by the id it kept.
CONTROLS = (
    "climate-lab-layer", "climate-lab-season", "climate-lab-season-readout",
    "climate-lab-parameter", "climate-lab-value", "btn-climate-compare",
    "btn-climate-apply", "climate-lab-compare", "climate-lab-apply-status",
    "climate-adjust-rain", "climate-adjust-rain-value", "climate-adjust-rain-note",
    "climate-adjust-temperature", "climate-adjust-temperature-value",
    "climate-adjust-temperature-note", "climate-adjust-disc",
    "climate-adjust-disc-warm", "climate-adjust-disc-warm-km",
    "climate-adjust-disc-cold", "climate-adjust-disc-cold-km",
    "climate-adjust-disc-band", "climate-adjust-disc-band-km",
    "climate-adjust-disc-note", "btn-climate-adjust-apply",
    "btn-climate-adjust-reset", "climate-adjust-status", "climate-adjust-review",
    "btn-climate-adjust-region", "btn-world-rules-load", "btn-world-rules-apply",
    "btn-world-rules-share", "btn-world-rules-use-code", "world-rules-code",
    "world-rules-code-row", "world-rules-share-status", "btn-world-rules-code",
    "climate-pending-count", "btn-climate-review", "climate-lab-review",
    "btn-close-climate-lab",
)


def test_the_two_climate_surfaces_are_one_tool_and_one_panel():
    assert 'id="btn-climate-lab"' in INDEX
    assert 'id="climate-lab-panel"' in INDEX
    for gone in ('id="btn-climate-adjust"', 'id="climate-adjust-panel"',
                 'id="btn-close-climate-adjust"'):
        assert gone not in INDEX, gone
    # The one tile is called Climate, and stays in Essentials: the old
    # Adjust climate tile was essential and must not be lost from that depth.
    assert "['btn-climate-lab', 'Climate']" in REGISTRY
    assert "['btn-climate-adjust', 'Adjust climate']" not in REGISTRY
    assert "btn-climate-adjust'" not in WORKSPACE
    assert "'Simulation', ids: ['btn-climate-lab'" in WORKSPACE


def test_every_control_from_both_surfaces_keeps_a_home():
    missing = [control for control in CONTROLS
               if f'id="{control}"' not in INDEX]
    assert not missing, missing


def test_every_entry_point_now_opens_the_one_climate_place():
    files = {
        "web/cell-inspector.js": "'btn-climate-lab'",
        "web/continent-maps.js": "'btn-climate-lab':",
        "web/map-tasks.js": "'btn-climate-lab': 'climate'",
        "web/workspace-focus.js": "'btn-climate-lab'",
        "web/atlas-command.js": "['btn-climate-lab', 'Climate', 'k']",
        "web/dashboard-shell.js": "'btn-climate-lab': 'climate-lab-panel'",
        "web/world-panel-manager.js": "'climate-lab-panel': 'btn-climate-lab'",
    }
    for path, expected in files.items():
        text = (ROOT / path).read_text(encoding="utf-8")
        assert expected in text, path
        assert "'btn-climate-adjust'" not in text, path
        assert "'climate-adjust-panel'" not in text, path
