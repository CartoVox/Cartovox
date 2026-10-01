"""No control may lose its way in.

The World workspace is moving from seven stacked strips above a letterboxed
map to a full-bleed map with summoned modes. The visual win is easy; the risk
is that a control quietly loses its only entry point. "Everything is a mode"
orphans features unless something counts them.

So every interactive element in `#tab-studio` must declare where an author
reaches it:

    PERSISTENT  always on screen, no click needed
    MODE:<name> inside a summoned surface, reachable from a named trigger
    NESTED      revealed by another control already classified above

A control in none of those fails this test by name. Adding one to the markup
without classifying it fails too, so the redesign cannot quietly drop a
feature and cannot quietly grow one either.

This is the same shape as STATE_OWNERSHIP in tests/test_app_settings.py and
EXPRESSION_MATRIX in tests/test_expression_coverage.py, both of which have
caught real omissions.
"""

from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INDEX = (ROOT / "web" / "index.html").read_text(encoding="utf-8")


def _world_markup() -> str:
    start = INDEX.index('<section id="tab-studio"')
    depth = 0
    for match in re.finditer(r"<(/?)section\b", INDEX[start:]):
        depth += -1 if match.group(1) else 1
        if depth == 0:
            return INDEX[start:start + match.end()]
    raise AssertionError("could not find the end of #tab-studio")


WORLD = _world_markup()

PERSISTENT = "PERSISTENT"

#: Where each control lives. The mode name is the surface that reveals it, and
#: every mode named here must have a trigger that is itself PERSISTENT.
HOME = {
    # --- always on screen ------------------------------------------------
    "btn-toggle-world-panel": PERSISTENT,
    "btn-toggle-map-library": PERSISTENT,
    "btn-focus-map": PERSISTENT,
    "btn-export-dropdown": PERSISTENT,
    "layer:relief": PERSISTENT,
    "map-resolution-toggle": PERSISTENT,
    "btn-zoom-in": PERSISTENT,
    "btn-zoom-out": PERSISTENT,
    "btn-zoom-reset": PERSISTENT,
    "map-detail-select": "MODE:view",
    "map-projection-select": "MODE:view",

    "map-style-select": "MODE:view",
    "map-shallows-select": "MODE:view",
    "map-view-menu": PERSISTENT,
    "map-tools-menu": PERSISTENT,
    # The capability tour's untried tools, counted beside the World/Maps
    # pill until each is used or the line is dismissed (untried-tools.js).
    "untried-tools-toggle": PERSISTENT,
    "untried-tools-dismiss": PERSISTENT,

    # --- the map library -------------------------------------------------
    "layer-scroll-prev": "MODE:library",
    "layer-scroll-next": "MODE:library",
    "active-map-evidence": "MODE:library",
    "map-evidence-filter": "MODE:library",
    "btn-download-map-provenance": "MODE:library",

    # --- map tools, each armed from the HUD ------------------------------
    "btn-map-measure": "MODE:tools",
    "btn-measure-undo": "NESTED:btn-map-measure",
    "btn-measure-finish": "NESTED:btn-map-measure",
    "btn-measure-clear": "NESTED:btn-map-measure",
    "btn-measure-done": "NESTED:btn-map-measure",
    "btn-measure-close": "NESTED:btn-map-measure",
    "btn-measure-clear-all": "NESTED:btn-map-measure",
    "btn-lore-overlay": "MODE:tools",
    "btn-close-lore-overlay": "NESTED:btn-lore-overlay",
    "btn-close-lore-feature": "NESTED:btn-lore-overlay",
    "lore-overlay-relations": "NESTED:btn-lore-overlay",
    "btn-deposits": "MODE:view",
    "btn-close-deposits": "NESTED:btn-deposits",
    "deposits-search": "NESTED:btn-deposits",
    "deposits-status": "NESTED:btn-deposits",
    "btn-deposits-only-all": "NESTED:btn-deposits",
    "btn-climate-explain": "MODE:tools",
    "btn-region-lens": "MODE:tools",
    "btn-add-hotspot": "MODE:tools",
    "btn-close-region": "NESTED:btn-region-lens",
    "btn-promote-region-project": "NESTED:btn-region-lens",
    "btn-save-region-campaign": "NESTED:btn-region-lens",
    "region-preset": "NESTED:btn-region-lens",
    "region-radius": "NESTED:btn-region-lens",
    "region-view": "NESTED:btn-region-lens",
    "btn-climate-lab": "MODE:tools",
    "btn-close-climate-lab": "NESTED:btn-climate-lab",
    "climate-lab-season": "NESTED:btn-climate-lab",
    "climate-lab-value": "NESTED:btn-climate-lab",
    "climate-lab-layer": "NESTED:btn-climate-lab",
    "climate-lab-parameter": "NESTED:btn-climate-lab",
    "btn-climate-compare": "NESTED:btn-climate-lab",
    "btn-climate-review": "NESTED:btn-climate-lab",
    "btn-weather-year": "MODE:tools",
    "btn-close-weather-year": "NESTED:btn-weather-year",
    # Floats the radar over the map, large (tester round 2026-09-23).
    "btn-weather-year-enlarge": "NESTED:btn-weather-year",
    "weather-year-layer": "NESTED:btn-weather-year",
    "weather-year-steps": "NESTED:btn-weather-year",
    "weather-year-wind": "NESTED:btn-weather-year",
    "weather-year-currents": "NESTED:btn-weather-year",
    "weather-year-ice": "NESTED:btn-weather-year",
    "btn-weather-year-play": "NESTED:btn-weather-year",
    "weather-year-step": "NESTED:btn-weather-year",
    "weather-year-speed": "NESTED:btn-weather-year",
    "weather-year-seed": "NESTED:btn-weather-year",
    "btn-weather-year-randomize": "NESTED:btn-weather-year",
    "weather-year-frequency": "NESTED:btn-weather-year",
    "weather-year-intensity": "NESTED:btn-weather-year",
    "weather-year-variability": "NESTED:btn-weather-year",
    "weather-year-storms-toggle": "NESTED:btn-weather-year",
    "btn-weather-year-save": "NESTED:btn-weather-year",
    "btn-weather-year-forget": "NESTED:btn-weather-year",
    "btn-director-audit": "MODE:tools",
    "btn-close-director-audit": "NESTED:btn-director-audit",
    "btn-erosion-lab": "MODE:tools",
    "btn-close-erosion-lab": "NESTED:btn-erosion-lab",
    "btn-planet-advisor": "MODE:tools",
    "btn-close-planet-advisor": "NESTED:btn-planet-advisor",
    # Turning the world lives with the other map tools, off until asked for.
    "btn-turn-world": "MODE:tools",
    "btn-erosion-run": "NESTED:btn-erosion-lab",
    "btn-erosion-accept": "NESTED:btn-erosion-lab",
    "erosion-divisor": "NESTED:btn-erosion-lab",
    "btn-report-map": "MODE:tools",
    # View stays reachable whether the planet is visible or hidden.
    "btn-toggle-planet": "MODE:view",
    "btn-report-this-place": "NESTED:btn-report-map",
    "btn-close-cell-inspector": "NESTED:map-viewport",

    # --- the sculptor: already a mode, and the model for the rest --------
    # The <details> summary is always on screen; opening it is the mode. Same
    # shape as render-studio, and the reason both survive the redesign
    # unchanged: they were built this way already.
    # The summary stopped being the handle when these became panels; the
    # head buttons are the way in now.
    "btn-open-sculptor": PERSISTENT,
    "btn-open-voxels": PERSISTENT,
    "btn-open-render": PERSISTENT,
    "btn-close-sculptor": "NESTED:btn-open-sculptor",
    "btn-minimize-sculptor": "NESTED:btn-open-sculptor",
    "btn-close-render-studio": "NESTED:btn-open-render",
    "editor-toolbar": "MODE:sculpt",
    # Live sculpting (2026-09-23): brush tools paint by default, so the
    # Paint checkbox is gone; these are the brush's own settings.
    "editor-hardness-slider": "MODE:sculpt",
    "editor-target-input": "MODE:sculpt",
    "editor-target-auto": "MODE:sculpt",
    "btn-sculpt-eyedropper": "MODE:sculpt",
    "btn-sculpt-level": "MODE:sculpt",
    "editor-step-slider": "MODE:sculpt",
    "editor-scale-slider": "MODE:sculpt",
    "editor-blend-slider": "MODE:sculpt",
    "sculpt-affect-all": "MODE:sculpt",
    "sculpt-affect-land": "MODE:sculpt",
    "sculpt-affect-sea": "MODE:sculpt",
    "editor-keep-coast": "MODE:sculpt",
    "editor-cliff-flip": "MODE:sculpt",
    "editor-pressure-select": "MODE:sculpt",
    "sculpt-shortcuts": "MODE:sculpt",
    "editor-region-shape": "MODE:sculpt",
    "editor-stroke-shape": "MODE:sculpt",
    "editor-radius-slider": "MODE:sculpt",
    "editor-strength-slider": "MODE:sculpt",
    "editor-bearing-slider": "MODE:sculpt",
    "editor-intensity-slider": "MODE:sculpt",
    "editor-aspect-slider": "MODE:sculpt",
    "editor-irregularity-slider": "MODE:sculpt",
    "editor-roughness-slider": "MODE:sculpt",
    "editor-settlement-tier": "MODE:sculpt",
    "editor-settlement-name": "MODE:sculpt",
    "editor-settlement-fit": "MODE:sculpt",
    # The Realm tool founds the realms it traced (a rebuild of the peoples).
    "editor-realm-found": "MODE:sculpt",
    # The Road tool names and ranks the road it draws (author canon).
    "editor-road-name": "MODE:sculpt",
    "editor-road-class": "MODE:sculpt",
    # The landmarks stay on the map while sculpting (sculpt-landmarks.js).
    "editor-show-landmarks": "MODE:sculpt",
    "sculpt-landmark-kinds": "MODE:sculpt",
    "btn-undo-edit": "MODE:sculpt",
    "btn-redo-edit": "MODE:sculpt",
    "btn-clear-edits": "MODE:sculpt",
    "btn-apply-resimulate": "MODE:sculpt",
    # What the map shows while sculpting: the live terrain, the change over
    # the map, or the map alone (replaced the server-rendered preview pair
    # and its show/hide checkbox).
    "sculpt-view-terrain": "MODE:sculpt",
    "sculpt-view-change": "MODE:sculpt",
    "sculpt-view-off": "MODE:sculpt",
    "feature-selection-clear": "MODE:sculpt",
    "feature-selection-remove": "MODE:sculpt",
    # Beside Remove on a selected realm: every generated realm at once
    # (Realms & settlements' Clear generated realms, realms-control.js).
    "feature-selection-clear-realms": "MODE:sculpt",
    "feature-selection-raise": "MODE:sculpt",
    "feature-selection-lower": "MODE:sculpt",
    "feature-selection-smooth": "MODE:sculpt",
    "feature-selection-expand": "MODE:sculpt",
    "feature-selection-shrink": "MODE:sculpt",
    "feature-selection-move": "MODE:sculpt",
    "feature-selection-keep": "MODE:sculpt",
    "feature-selection-rename": "MODE:sculpt",
    "feature-selection-reroute": "MODE:sculpt",
    "applied-edits-panel": "MODE:sculpt",
    "rebuild-drafts-panel": "MODE:sculpt",
    "sculpt-quick-look": "MODE:sculpt",
    "btn-sculpt-quick-look": "NESTED:sculpt-quick-look",
    "btn-build-draft": "NESTED:rebuild-drafts-panel",
    "btn-refresh-drafts": "NESTED:rebuild-drafts-panel",

    # --- render studio ---------------------------------------------------
    "map-document-select": "MODE:render",
    "render-scene-canvas": "MODE:render",
    "render-scene-ratio": "MODE:render",
    "render-scene-space": "MODE:render",
    "map-document-name": "MODE:render",
    "map-document-history": "MODE:render",
    "btn-map-document-save": "MODE:render",
    "btn-map-document-copy": "MODE:render",
    "btn-map-document-reopen": "MODE:render",
    "btn-map-document-restore": "MODE:render",
    "render-studio": "MODE:render",
    "btn-render-preview": "MODE:render",
    "btn-render-bundle": "MODE:render",
    "render-base": "MODE:render",
    "render-detail": "MODE:render",
    "render-resolution": "MODE:render",
    "btn-render-map-detail": "MODE:render",
    "capability-task:render_studio": "MODE:view",
    # --- render studio: recipes, palette and appearance ---
    "btn-render-delete-recipe": "MODE:render",
    "btn-render-export-recipe": "MODE:render",
    "btn-render-save-recipe": "MODE:render",
    "btn-render-art-direction-apply": "MODE:render",
    "btn-render-art-direction-preview": "MODE:render",
    "btn-render-showcase-apply": "MODE:render",
    "btn-render-showcase-compare": "MODE:render",
    "btn-render-showcase-refresh": "MODE:render",
    "btn-render-showcase-retain": "MODE:render",
    "btn-render-editable-terrain": "MODE:render",
    "btn-render-editable-terrain-refresh": "MODE:render",
    "btn-render-feature-label": "MODE:render",
    "render-relief-depth": "MODE:render",
    "render-stamp-style": "MODE:render",
    "render-contour-interval": "MODE:render",
    "render-art-direction": "MODE:render",
    "render-art-direction-objects": "MODE:render",
    "render-showcase-brief": "MODE:render",
    "render-showcase-coherence": "MODE:render",
    "render-showcase-direction": "MODE:render",
    "render-showcase-focus": "MODE:render",
    "render-showcase-objects": "MODE:render",
    "render-showcase-readability": "MODE:render",
    "render-showcase-review-panel": "MODE:render",
    "render-showcase-usefulness": "MODE:render",
    "render-showcase-verdict": "MODE:render",
    "render-editable-terrain-amount": "MODE:render",
    "render-editable-terrain-mode": "MODE:render",
    "render-editable-terrain-panel": "MODE:render",
    "render-feature-label-group": "MODE:render",
    "render-feature-label-panel": "MODE:render",
    "render-feature-label-select": "MODE:render",
    "render-feature-label-text": "MODE:render",
    "render-filter": "MODE:render",
    "render-grid-step": "MODE:render",
    "render-import-recipe": "MODE:render",
    "render-ocean-bands": "MODE:render",
    "render-palette": "MODE:render",
    "render-position-target": "MODE:render",
    "render-recipe": "MODE:render",
    "render-recipe-name": "MODE:render",
    "render-scale-unit": "MODE:render",
    "render-settlement-density": "MODE:render",
    # --- render studio: titles, captions and place labels ---
    "btn-render-add-caption": "MODE:render",
    "btn-render-place-apply": "MODE:render",
    "btn-render-place-clear": "MODE:render",
    "btn-render-place-preview-position": "MODE:render",
    "btn-render-place-reset": "MODE:render",
    "render-place-density": "MODE:render",
    "render-place-filter": "MODE:render",
    "render-place-force": "MODE:render",
    "render-place-font": "MODE:render",
    "render-place-hidden": "MODE:render",
    "render-place-leader": "MODE:render",
    "render-place-position": "MODE:render",
    "render-place-priority": "MODE:render",
    "render-place-search": "MODE:render",
    "render-place-select": "MODE:render",
    "render-place-side": "MODE:render",
    "render-place-size": "MODE:render",
    "render-place-text": "MODE:render",
    "render-place-x": "MODE:render",
    "render-place-y": "MODE:render",
    # --- render studio: stamps, drawings, masks and curves ---
    "btn-curve-remove": "MODE:render",
    "btn-curve-smooth": "MODE:render",
    "btn-curve-split": "MODE:render",
    "btn-curve-straight": "MODE:render",
    "btn-mask-clear": "MODE:render",
    "btn-object-add": "MODE:render",
    "btn-object-apply": "MODE:render",
    "btn-object-background": "MODE:render",
    "btn-object-cancel": "MODE:render",
    "btn-object-copy": "MODE:render",
    "btn-object-delete": "MODE:render",
    "btn-object-down": "MODE:render",
    "btn-object-finish": "MODE:render",
    "btn-object-group": "MODE:render",
    "render-drawing-layer": "MODE:render",
    "render-layer-name": "MODE:render",
    "btn-layer-rename": "MODE:render",
    "btn-layer-add": "MODE:render",
    "btn-layer-up": "MODE:render",
    "btn-layer-down": "MODE:render",
    "btn-layer-move": "MODE:render",
    "btn-layer-remove": "MODE:render",
    "render-layer-visible": "MODE:render",
    "render-layer-locked": "MODE:render",
    "render-layer-appearance": "MODE:render",
    "render-layer-opacity": "MODE:render",
    "render-layer-blend": "MODE:render",
    "render-layer-mask-width": "MODE:render",
    "render-layer-mask-softness": "MODE:render",
    "render-layer-mask-opacity": "MODE:render",
    "btn-layer-mask-clear": "MODE:render",
    "render-lighting-controls": "MODE:render",
    "render-lighting-preset": "MODE:render",
    "btn-lighting-preset": "MODE:render",
    "render-lighting-enabled": "MODE:render",
    "render-lighting-atmosphere": "MODE:render",
    "render-lighting-darkness": "MODE:render",
    "render-lighting-shade": "MODE:render",
    "render-light-list": "MODE:render",
    "btn-light-add": "MODE:render",
    "btn-light-duplicate": "MODE:render",
    "btn-light-remove": "MODE:render",
    "render-light-details": "MODE:render",
    "render-light-name": "MODE:render",
    "render-light-color": "MODE:render",
    "render-light-x": "MODE:render",
    "render-light-y": "MODE:render",
    "render-light-radius": "MODE:render",
    "render-light-intensity": "MODE:render",
    "render-light-softness": "MODE:render",
    "btn-light-apply": "MODE:render",
    "render-reference-controls": "MODE:render",
    "render-reference-import": "MODE:render",
    "render-reference-x": "MODE:render",
    "render-reference-y": "MODE:render",
    "render-reference-width": "MODE:render",
    "render-reference-opacity": "MODE:render",
    "render-reference-visible": "MODE:render",
    "render-reference-export": "MODE:render",
    "btn-reference-apply": "MODE:render",
    "btn-reference-fit": "MODE:render",
    "btn-reference-place": "MODE:render",
    "btn-reference-remove": "MODE:render",
    "render-group-controls": "MODE:render",
    "btn-group-collapse": "NESTED:render-group-controls",
    "btn-group-expand": "NESTED:render-group-controls",
    "btn-group-name": "NESTED:render-group-controls",
    "btn-group-next": "NESTED:render-group-controls",
    "btn-group-prev": "NESTED:render-group-controls",
    "btn-group-reveal": "NESTED:render-group-controls",
    "render-group-move-controls": "NESTED:render-group-controls",
    "render-group-name": "NESTED:render-group-controls",
    "render-group-hidden": "NESTED:render-group-controls",
    "render-group-locked": "NESTED:render-group-controls",
    "render-group-opacity": "NESTED:render-group-controls",
    "render-group-blend": "NESTED:render-group-controls",
    "render-group-search": "NESTED:render-group-controls",
    "btn-group-move": "NESTED:render-group-move-controls",
    "render-group-parent": "NESTED:render-group-move-controls",
    "render-group-parent-search": "NESTED:render-group-move-controls",
    "btn-reference-geographic": "NESTED:render-reference-controls",
    "btn-reference-clear-geographic": "NESTED:render-reference-controls",
    "btn-reference-geographic-point": "NESTED:render-reference-controls",
    "render-reference-latitude": "NESTED:render-reference-controls",
    "render-reference-longitude": "NESTED:render-reference-controls",
    "btn-reference-align": "NESTED:render-reference-controls",
    "btn-reference-align-apply": "NESTED:render-reference-controls",
    "btn-reference-align-back": "NESTED:render-reference-controls",
    "btn-reference-align-add": "NESTED:render-reference-controls",
    "render-reference-add": "NESTED:render-reference-controls",
    "btn-reference-up": "NESTED:render-reference-controls",
    "btn-reference-down": "NESTED:render-reference-controls",
    "render-reference-projection": "NESTED:render-reference-controls",
    "render-reference-method": "NESTED:render-reference-controls",
    "render-reference-meridian": "NESTED:render-reference-controls",
    "btn-reference-align-cancel": "NESTED:render-reference-controls",
    "btn-reference-left": "NESTED:render-reference-controls",
    "btn-reference-right": "NESTED:render-reference-controls",
    "render-reference-rotation": "NESTED:render-reference-controls",
    "btn-style-apply": "NESTED:render-object-style-controls",
    "btn-style-cancel": "NESTED:render-object-style-controls",
    "btn-style-clear": "NESTED:render-object-style-controls",
    "btn-style-copy": "NESTED:render-object-style-controls",
    "btn-style-preview": "NESTED:render-object-style-controls",
    "render-style-blend": "NESTED:render-object-style-controls",
    "render-style-colors": "NESTED:render-object-style-controls",
    "render-style-effects": "NESTED:render-object-style-controls",
    "render-style-lines": "NESTED:render-object-style-controls",
    "render-style-opacity": "NESTED:render-object-style-controls",
    "render-object-style-controls": "MODE:render",
    "render-object-art-snap": "MODE:render",
    "render-kit-collection": "NESTED:render-kit-panel",
    "btn-group-enter": "MODE:render",
    "btn-group-parent": "MODE:render",
    "btn-group-root": "MODE:render",
    "render-pivot-controls": "MODE:render",
    "render-pivot-x": "MODE:render",
    "render-pivot-y": "MODE:render",
    "btn-pivot-apply": "MODE:render",
    "btn-pivot-canvas": "MODE:render",
    "btn-pivot-pick": "MODE:render",
    "btn-pivot-reset": "MODE:render",
    "render-pivot-keep": "MODE:render",
    "btn-pivot-selection": "MODE:render",
    "render-arrange-panel": "MODE:render",
    "render-arrange-target": "MODE:render",
    "btn-arrange-left": "MODE:render",
    "btn-arrange-cx": "MODE:render",
    "btn-arrange-right": "MODE:render",
    "btn-arrange-top": "MODE:render",
    "btn-arrange-cy": "MODE:render",
    "btn-arrange-bottom": "MODE:render",
    "btn-arrange-space-x": "MODE:render",
    "btn-arrange-space-y": "MODE:render",
    "btn-arrange-centers-x": "MODE:render",
    "btn-arrange-centers-y": "MODE:render",
    "btn-arrange-gap-x": "MODE:render",
    "btn-arrange-gap-y": "MODE:render",
    "btn-arrange-spread": "MODE:render",
    "render-arrange-gap": "MODE:render",
    "style-library-panel": "MODE:render",
    "style-library-save-name": "MODE:render",
    "style-library-save-tags": "MODE:render",
    "btn-style-library-save": "MODE:render",
    "style-library-search": "MODE:render",
    "style-library-filter": "MODE:render",
    "btn-style-library-refresh": "MODE:render",
    "style-library-list": "MODE:render",
    "btn-style-library-use": "MODE:render",
    "style-library-name": "MODE:render",
    "style-library-tags": "MODE:render",
    "btn-style-library-metadata": "MODE:render",
    "btn-style-library-trash": "MODE:render",
    "btn-style-library-restore": "MODE:render",
    "btn-style-library-delete": "MODE:render",
    "btn-style-library-export": "MODE:render",
    "style-library-import": "MODE:render",
    "structure-library-panel": "MODE:render",
    "render-paint-art": "MODE:render",
    "artwork-library-scatter": "MODE:render",
    "btn-library-replace": "MODE:render",
    "btn-library-update-copies": "MODE:render",
    "btn-structure-link-apply": "MODE:render",
    "btn-structure-link-detach": "MODE:render",
    "btn-structure-link-save": "MODE:render",
    "btn-structure-link-update": "MODE:render",
    "btn-structure-links-undo-remote": "MODE:render",
    "btn-structure-links-update-map": "MODE:render",
    "render-structure-link": "MODE:render",
    "structure-link-rotation": "MODE:render",
    "structure-link-scale": "MODE:render",
    "structure-link-tint": "MODE:render",
    "structure-link-tint-strength": "MODE:render",
    "structure-link-x": "MODE:render",
    "structure-link-y": "MODE:render",
    "structure-links-list": "MODE:render",
    "structure-links-panel": "MODE:render",
    "structure-library-save-tags": "MODE:render",
    "btn-library-save-selection": "MODE:render",
    "btn-library-save-loaded": "MODE:render",
    "structure-library-search": "MODE:render",
    "structure-library-filter": "MODE:render",
    "artwork-library-panel": "MODE:render",
    "artwork-library-save": "MODE:render",
    "artwork-library-search": "MODE:render",
    "artwork-library-filter": "MODE:render",
    "artwork-library-refresh": "MODE:render",
    "artwork-library-list": "MODE:render",
    "artwork-library-name": "MODE:render",
    "artwork-library-pack": "MODE:render",
    "artwork-library-tags": "MODE:render",
    "artwork-library-metadata": "MODE:render",
    "artwork-library-add": "MODE:render",
    "artwork-library-stamp": "MODE:render",
    "artwork-library-texture": "MODE:render",
    "artwork-library-export": "MODE:render",
    "artwork-library-export-all": "MODE:render",
    "artwork-library-painted": "MODE:render",
    "artwork-library-import": "MODE:render",
    "artwork-library-trash": "MODE:render",
    "artwork-library-restore": "MODE:render",
    "artwork-library-delete": "MODE:render",
    "btn-library-refresh": "MODE:render",
    "structure-library-list": "MODE:render",
    "structure-library-name": "MODE:render",
    "structure-library-tags": "MODE:render",
    "btn-library-metadata": "MODE:render",
    "btn-library-load": "MODE:render",
    "btn-library-export": "MODE:render",
    "btn-library-export-all": "MODE:render",
    "structure-library-import": "MODE:render",
    "btn-library-trash": "MODE:render",
    "btn-library-restore": "MODE:render",
    "btn-library-delete": "MODE:render",
    "render-kit-panel": "MODE:render",
    "render-kit-category": "MODE:render",
    "render-kit-palette": "MODE:render",
    "render-structure-name": "MODE:render",
    "render-structure-import": "MODE:render",
    "render-structure-scale": "MODE:render",
    "render-structure-group": "MODE:render",
    "btn-structure-export": "MODE:render",
    "btn-structure-place": "MODE:render",
    "btn-structure-center": "MODE:render",
    "btn-structure-clear": "MODE:render",

    "btn-object-redo": "MODE:render",
    "btn-object-select-all": "MODE:render",
    "btn-object-undo": "MODE:render",
    "btn-object-ungroup": "MODE:render",
    "btn-object-up": "MODE:render",
    "btn-selection-transform": "MODE:render",
    "render-brush-blur": "MODE:render",
    "render-brush-color": "MODE:render",
    "render-brush-opacity": "MODE:render",
    "render-curve-anchor": "MODE:render",
    "render-anchor-x": "MODE:render",
    "render-anchor-y": "MODE:render",
    "btn-anchor-move": "MODE:render",
    "render-mask-opacity": "MODE:render",
    "render-mask-softness": "MODE:render",
    "render-mask-width": "MODE:render",
    "render-object-angle": "MODE:render",
    "render-object-shear_x": "MODE:render",
    "render-object-shear_y": "MODE:render",
    "render-clip-name": "MODE:render",
    "btn-clip-save": "MODE:render",
    "render-clip-mask": "MODE:render",
    "btn-clip-objects": "MODE:render",
    "btn-clip-group": "MODE:render",
    "btn-clip-release": "MODE:render",
    "btn-clip-rename": "MODE:render",
    "btn-clip-delete": "MODE:render",
    "render-clip-outline": "MODE:render",
    "render-tree-group-name": "MODE:render",
    "btn-tree-group-add": "MODE:render",
    "btn-tree-group-remove": "MODE:render",
    "render-object-reference-snap": "MODE:render",
    "render-clip-controls": "MODE:render",
    "render-layer-tree-controls": "MODE:render",
    "render-object-aspect": "MODE:render",
    "render-object-blend": "MODE:render",
    "render-object-blur": "MODE:render",
    "render-object-height": "MODE:render",
    "render-object-brush-width": "MODE:render",
    "render-object-dash": "MODE:render",
    "render-object-cap": "MODE:render",
    "render-object-join": "MODE:render",
    "render-object-door_state": "MODE:render",
    "render-scene-level": "MODE:render",
    "btn-floor-add": "MODE:render",
    "render-layer-level": "MODE:render",
    "render-object-fill": "MODE:render",
    "render-object-flip": "MODE:render",
    "render-object-kind": "MODE:render",
    "render-object-list": "MODE:render",
    "render-object-search": "MODE:render",
    "render-object-filter": "MODE:render",
    "btn-object-prev": "MODE:render",
    "btn-object-next": "MODE:render",
    "btn-object-reveal": "MODE:render",
    "render-object-lock": "MODE:render",
    "render-object-mode": "MODE:render",
    # Painting (web/render-painting.js).
    "render-paint-tool": "MODE:render",
    "render-paint-opacity": "MODE:render",
    "render-paint-pressure": "MODE:render",
    "render-paint-color": "MODE:render",
    "render-paint-size": "MODE:render",
    "render-paint-hardness": "MODE:render",
    "render-paint-grain": "MODE:render",
    "render-paint-stamp": "MODE:render",
    "render-paint-stamp-size": "MODE:render",
    "render-paint-snow": "MODE:render",
    "render-paint-spacing": "MODE:render",
    "render-paint-jitter": "MODE:render",
    "render-paint-scale-jitter": "MODE:render",
    "render-paint-seed": "MODE:render",
    "btn-paint-seed": "MODE:render",
    "btn-paint-clear": "MODE:render",
    "render-object-multi": "MODE:render",
    "render-object-name": "MODE:render",
    "render-object-no-fill": "MODE:render",
    "render-object-opacity": "MODE:render",
    "render-object-shadow": "MODE:render",
    "render-object-shadow_blur": "MODE:render",
    "render-object-shadow_color": "MODE:render",
    "render-object-shadow_x": "MODE:render",
    "render-object-shadow_y": "MODE:render",
    "render-object-size": "MODE:render",
    "render-object-snap": "MODE:render",
    "render-object-stroke": "MODE:render",
    "render-object-texture": "MODE:render",
    "render-object-visible": "MODE:render",
    "render-object-width": "MODE:render",
    "render-object-x": "MODE:render",
    "render-object-y": "MODE:render",
    "render-object-zoom": "MODE:render",
    "render-selection-angle": "MODE:render",
    "render-selection-scale": "MODE:render",
    # --- render studio: custom art library ---
    "btn-art-delete": "MODE:render",
    "btn-art-export": "MODE:render",
    "btn-art-place": "MODE:render",
    "btn-art-update": "MODE:render",
    "btn-art-prune": "MODE:render",
    "render-art-import": "MODE:render",
    "render-art-list": "MODE:render",
    "render-art-name": "MODE:render",
    "render-art-pack": "MODE:render",
    "render-art-pack-filter": "MODE:render",
    "render-art-usage": "MODE:render",
    "render-art-search": "MODE:render",
    "render-art-tags": "MODE:render",
    "render-art-upload": "MODE:render",
    # --- render studio: scenes and encounter layouts ---
    "btn-scene-apply": "MODE:render",
    "btn-scene-create": "MODE:render",
    "render-scene-background": "MODE:render",
    "render-scene-cell_size": "MODE:render",
    "render-scene-color": "MODE:render",
    "render-scene-columns": "MODE:render",
    "render-scene-grid": "MODE:render",
    "render-scene-opacity": "MODE:render",
    "render-scene-template": "MODE:render",
    "render-scene-unit": "MODE:render",
    "render-scene-sun-enabled": "MODE:render",
    "render-scene-sun-azimuth": "MODE:render",
    "render-scene-sun-altitude": "MODE:render",
    "render-scene-sun-strength": "MODE:render",
    "render-scene-sun-quality": "MODE:render",
    "render-scene-sun-shade": "MODE:render",

    # --- export ----------------------------------------------------------
    "btn-download-current-map": "MODE:export",
    # Beside the download it changes: draw the map's key under the picture.
    "map-download-key": "MODE:export",
    "btn-open-current-map": "MODE:export",
    "btn-dl-mercator": "MODE:export",
    "btn-dl-robinson": "MODE:export",
    "btn-dl-mollweide": "MODE:export",
    "btn-dl-equal-earth": "MODE:export",
    "btn-dl-gott": "MODE:export",
    "btn-dl-cahill": "MODE:export",
    "btn-dl-waterman": "MODE:export",
    "btn-dl-svg": "MODE:export",
    # The layered vector map's setup (SVG or PDF, land, layers, paper).
    "btn-dl-vector-map": "MODE:export",
    "btn-dl-atlas-pdf-quick": "MODE:export",
    "btn-dl-atlas-pdf": "MODE:export",
    "btn-dl-vector-zip": "MODE:export",
    "btn-dl-geojson": "MODE:export",
    "btn-dl-kml": "MODE:export",
    "btn-dl-gpkg": "MODE:export",
    "btn-dl-hexcrawl": "MODE:export",
    "btn-dl-interactive": "MODE:export",
    "btn-dl-mbtiles": "MODE:export",
    "btn-dl-stl": "MODE:export",
    "btn-dl-obj": "MODE:export",
    "btn-dl-glb": "MODE:export",
    "btn-dl-print-stl": "MODE:export",
    "btn-dl-scientific-zip": "MODE:export",
    "btn-dl-tectonics": "MODE:export",
    "btn-dl-orbit": "MODE:export",
    "btn-dl-health": "MODE:export",
    "btn-dl-project-backup": "MODE:export",

    # --- globe -----------------------------------------------------------
    "btn-toggle-spin": "NESTED:globe-panel",
    "btn-globe-mode": "NESTED:globe-panel",
    "btn-globe-background": "NESTED:globe-panel",
    "btn-reset-globe": "NESTED:globe-panel",

    # --- reached from Create, present here for the preview flow ----------
    "candidate-preview-generate": "NESTED:map-viewport",
}

#: Controls whose trigger is a mode, so the mode itself must be summonable
#: from something always on screen.
MODE_TRIGGERS = {
    "MODE:view": "map-view-menu",
    "MODE:tools": "map-tools-menu",
    "MODE:library": "btn-toggle-map-library",
    "MODE:sculpt": "btn-open-sculptor",
    "MODE:render": "btn-open-render",
    "MODE:export": "btn-export-dropdown",
}


def _identified_controls() -> set[str]:
    # These native details are composed around the original controls at boot.
    dock = (ROOT / "web" / "map-dock.js").read_text(encoding="utf-8")
    found = set(re.findall(r"menu\('[^']+', '(map-(?:view|tools)-menu)'\)", dock))
    for tag in ("button", "select", "input", "details", "a"):
        for match in re.finditer(rf"<{tag}\b[^>]*>", WORLD):
            element = match.group(0)
            ident = re.search(r'\bid="([\w-]+)"', element)
            if ident:
                found.add(ident.group(1))
                continue
            action = re.search(
                r'data-(ui-action|capability-task|layer)="([\w-]+)"', element)
            if action:
                found.add(f"{action.group(1)}:{action.group(2)}")
    return found


def test_every_world_control_declares_where_it_is_reached():
    """The whole point: a redesign cannot silently drop a feature."""
    orphans = sorted(_identified_controls() - set(HOME))
    assert orphans == [], (
        "these World controls have no declared home, so the redesign may have "
        "orphaned them or they were added without being placed: "
        + ", ".join(orphans))


def test_the_table_does_not_outlive_the_markup():
    """A stale entry hides a control that has actually gone."""
    stale = sorted(set(HOME) - _identified_controls())
    assert stale == [], (
        "these are classified but no longer in the World markup: "
        + ", ".join(stale))


def test_every_mode_is_summonable_from_something_always_visible():
    """A mode reachable only from inside another mode is a trapped feature."""
    used = {home for home in HOME.values() if home.startswith("MODE:")}
    for mode in sorted(used):
        trigger = MODE_TRIGGERS.get(mode)
        assert trigger, f"{mode} names no trigger"
        assert HOME.get(trigger) == PERSISTENT, (
            f"{mode} is opened by {trigger}, which is not itself always "
            "visible, so the mode can only be reached by luck")


def test_nested_controls_hang_off_something_reachable():
    """NESTED means "revealed by", not "hidden behind nothing"."""
    for control, home in sorted(HOME.items()):
        if not home.startswith("NESTED:"):
            continue
        parent = home.split(":", 1)[1]
        assert parent in HOME or parent in {"map-viewport", "globe-panel"}, (
            f"{control} is nested under {parent}, which is not itself placed")


def test_no_feature_is_locked_behind_an_unavailable_view():
    """Availability may disable a view; it may not remove a whole tool.

    An unavailable map view reports itself honestly and stays in the library.
    A control that vanishes when its view is missing is a feature the author
    cannot discover exists.
    """
    for element in re.finditer(r"<button\b[^>]*\bdata-layer=[^>]*>", WORLD):
        markup = element.group(0)
        if "disabled" in markup:
            assert "title=" in markup, (
                "a disabled view must say why it is unavailable")


STYLES = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")


def test_the_layout_guard_sits_below_the_desktop_windows_own_floor():
    """Not a phone breakpoint: CartoVox is a desktop application.

    `desktop/launcher.py` refuses a window narrower than 960px, so the
    floating layout always applies in the app itself. The guard exists for the
    other way CartoVox is used -- served to a browser, where a window can be any
    width at all -- and it has to stay below the shell's floor, or the app
    could open into the stacked fallback.
    """
    launcher = (ROOT / "desktop" / "launcher.py").read_text(encoding="utf-8")
    floor = re.search(r'"min_size":\s*\((\d+),', launcher)
    assert floor, "the desktop shell no longer declares a minimum window size"
    guard = re.search(r"@media \(min-width: (\d+)px\) \{", STYLES)
    assert guard, "the World layout guard is missing"
    assert int(guard.group(1)) <= int(floor.group(1)), (
        f"the layout guard ({guard.group(1)}px) is above the desktop window's "
        f"minimum ({floor.group(1)}px), so the app can open into the fallback")


def test_the_floating_layout_is_a_wide_viewport_affordance():
    """Floating chrome needs room to float, and a phone has none.

    Measured at 390x844 before this was scoped: the world card, the head, the
    sculptor, Render Studio, the reading key and the resolution claim all
    landed on each other and on a 195px map. The stacked layout stands
    underneath, which is the right arrangement on a narrow screen anyway --
    one thing at a time, in order.
    """
    start = STYLES.index("World workspace — the map is the workspace")
    block = STYLES[start:STYLES.index("\n/* Project findings:", start)]
    assert "@media (min-width: 900px) {" in block
    # The layout rules live inside it, not beside it.
    assert block.index("@media") < block.index("#tab-studio .map-viewport")
    assert block.index("@media") < block.index("#map-resolution-badge")


def test_the_dock_ramp_is_not_scoped_to_a_width():
    """A theme rule is not a layout rule.

    Splitting it was tried: the World chrome is only a scrim inside the
    redesign's query, so handing it back to the theme below that looked
    principled. Measured, it was worse -- Parchment Light went from 37
    failing pairs to 59 -- because below the breakpoint the workspace has no
    designed layout at all, an unstyled column that already fails 22 pairs in
    CartoVox Dark. The packaged window cannot go below 960px wide, so that
    layout wants designing, not a second token list.
    """
    source = re.sub(r"/\*.*?\*/", "", STYLES, flags=re.S)
    marker = "--ink:    var(--dock-ink)"
    start = source.index(marker)
    assert marker not in source[start + 1:], "one exemption, in one place"

    selector = source[:start].rsplit("}", 1)[-1]
    assert "#tab-studio #world-context-panel" in selector
    assert ".cell-inspector" in selector
    # Every brace before the rule, balanced: an odd one open means a @media
    # wraps it. Counting beats a fixed window, which the last comment
    # outgrew.
    assert source[:start].count("{") - source[:start].count("}") == 1, (
        "the dock ramp must not sit inside a @media block")

def test_a_tool_the_author_opened_comes_above_the_ambient_chrome():
    """Order, low to high: map, ambient chrome, docked tools, modes, head.

    The world card and the planet are always there; a cell inspector or a lab
    is something the author just asked for, in the same corner. Measured with
    the wrong order: the lore overlay opened at z-index 7 and the planet
    covered it at 9, so pressing the button appeared to do nothing.
    """
    chrome = re.findall(
        r"#tab-studio #(?:world-context-panel|world-planet|map-layer-legend|"
        r"map-resolution-badge) \{[^}]*?z-index: (\d+)", STYLES, re.S)
    assert len(chrome) == 4, "expected four ambient chrome surfaces"
    # Docked tools live at 6 and 7 in dashboard-shell.css and styles.css.
    assert all(int(z) < 6 for z in chrome), (
        f"ambient chrome at z-index {chrome} would cover a docked tool")


def test_a_closed_workbench_is_gone_rather_than_a_stub():
    """They stopped being boxes in the column and became panels.

    Two mid-height disclosures were stacked in the right column -- wider than
    the planet above them, taller than everything once opened, and the only
    things on the surface that were neither ambient chrome nor a summoned
    mode. That shape was left over from the stacked layout, where a
    disclosure growing downward cost nothing. Closed, they now take no space
    at all, exactly as the map library does.
    """
    block = STYLES[STYLES.index(
        "#tab-studio > .studio-layout .sculptor:not([open])"):]
    block = block[:block.index("}") + 1]
    assert "display: none" in block


def test_docked_tools_start_below_the_floating_head():
    """A tool opening behind the head loses its own title bar."""
    start = STYLES.index("#tab-studio #map-viewport > :is(.cell-inspector")
    block = STYLES[start:STYLES.index("}", start) + 1]
    assert "top: 62px" in block
    assert "max-height: calc(100% - 128px)" in block


def test_the_world_card_stops_above_the_reading_key():
    """The card scrolls; the key never gives way.

    A world with more findings makes the card taller. On the older Anoren
    project it grew straight through the key at the foot of the same column,
    and the key is how the map is read.
    """
    start = STYLES.index("#tab-studio #world-context-panel {")
    block = STYLES[start:STYLES.index("}", start) + 1]
    # Derived from the key's own reserve rather than a flat guess -- see
    # test_the_card_and_the_key_share_one_reserve for why the guess failed.
    assert "var(--world-key-reserve)" in block
    assert "overflow: auto" in block

SHELL_JS = (ROOT / "web" / "dashboard-shell.js").read_text(encoding="utf-8")
SHELL_CSS = (ROOT / "web" / "dashboard-shell.css").read_text(encoding="utf-8")


def test_fullscreen_joins_the_row_of_map_actions():
    """It was pinned to the surface's top-left, which the head now covers.

    The button still rendered; hit-testing said `btn-toggle-world-panel`
    owned those pixels, so to an author it had simply gone. Fullscreen is a
    map action and the surface already has a row of them.
    """
    block = SHELL_JS[SHELL_JS.index("function enhanceMapSurface"):]
    block = block[:block.index("\n  }")]
    assert "':scope > .map-hud .map-hud-tools'" in block
    assert "actions.appendChild(button)" in block
    # A surface with no such row keeps the corner it always had.
    assert "surface.appendChild(button)" in block
    assert "map-fullscreen-toggle-docked" in SHELL_CSS


def test_docked_fullscreen_updates_its_accessible_state():
    """The World control must announce the state it actually entered."""
    block = SHELL_JS[SHELL_JS.index("function updateFullscreenButtons"):]
    block = block[:block.index("function toggleSurfaceFullscreen")]
    assert ":scope > .map-hud .map-fullscreen-toggle" in block
    assert "setAttribute('aria-pressed'" in block
    assert "Exit fullscreen" in block


def test_fullscreen_falls_back_when_an_embedded_api_silently_noops():
    """Native success upgrades an immediate fallback only if state agrees."""
    block = SHELL_JS[SHELL_JS.index("async function toggleSurfaceFullscreen"):]
    block = block[:block.index("function enhanceMapSurface")]
    native = block.index("surface.requestFullscreen")
    fallback = block.index("fallbackSurface = surface")
    upgrade = block.index("Promise.resolve(nativeRequest).then")
    verify = block.index("document.fullscreenElement === surface")
    assert fallback < native < upgrade < verify
    assert "requestToken !== fullscreenRequestToken" in block


def test_the_card_and_the_key_share_one_reserve():
    """Neither may guess how much room the other needs.

    A flat 200px cap assumed the key was always the elevation ramp. A class
    view puts 27 Köppen swatches in it, the key grew to 113px, and the card
    ran 37px into it -- the reported "scale on top of the active world box".
    """
    assert "--world-key-reserve:" in STYLES
    card = STYLES[STYLES.index("#tab-studio #world-context-panel {"):]
    card = card[:card.index("}")]
    assert "var(--world-key-reserve)" in card
    key = STYLES[STYLES.index("#tab-studio #map-layer-legend {"):]
    key = key[:key.index("}")]
    assert "max-height: var(--world-key-reserve)" in key
    # And the card is what scrolls, never the key.
    assert "overflow: auto" in card


def test_the_library_reads_down_its_own_column():
    """Its controls were built for a full-width strip.

    Moved into a 392px column they kept that shape: the layer bar overflowed
    its own box by 894px and the category bar by 458px, both as horizontal
    scrollers inside a tall panel with room to spare.
    """
    block = STYLES[STYLES.index("#tab-studio #generated-map-library .map-category-bar"):]
    block = block[:block.index("/* The sculptor's tool groups")]
    assert "flex-wrap: wrap" in block
    assert "grid-template-columns: minmax(0, 1fr)" in block
    assert block.count("overflow-x: visible") >= 2
    assert "white-space: normal" in block


def test_the_sculptor_groups_tools_and_settings_inside_its_narrow_panel():
    """A named shelf reads vertically; contextual settings no longer overflow."""
    assert 'class="sculpt-tool-shelf"' in WORLD
    assert 'class="sculpt-tool-settings"' in WORLD
    # Grouped by what a tool does with the pointer (2026-09-23): look,
    # paint with a brush, place a shape, draw along a line, guard ground,
    # and the story tools.
    for group in ("Look", "Paint", "Shape", "Draw", "Guard", "Story"):
        assert f"<span>{group}</span>" in WORLD
    assert "grid-template-columns: 56px minmax(0, 1fr)" in STYLES
    assert ".sculpt-tool-group .tool-group { flex-wrap: wrap" in STYLES


def test_an_open_workbench_takes_the_edge_like_the_library():
    """The same shape as the other summoned panel, for the same reasons."""
    block = STYLES[STYLES.index("#tab-studio > .studio-layout .sculptor,"):]
    block = block[:block.index(
        "#tab-studio > .studio-layout .sculptor:not([open])")]
    assert "width: min(392px, 82vw)" in block
    assert "overflow: auto" in block
    # Its summary stays put while the body scrolls, so the way out is always
    # on screen.
    assert "position: sticky" in STYLES[
        STYLES.index("#tab-studio > .studio-layout .sculptor > summary"):
        STYLES.index("While one is open the head steps aside")]


def test_only_one_workbench_is_open_at_a_time():
    """Both claim the same edge, so two open would hide one behind the other
    with nothing to say which is in front."""
    block = PANEL_JS[PANEL_JS.index("function setWorkbenchOpen"):]
    block = block[:block.index("function setupRightEdgeExclusion")]
    assert "id === panelId" in block
    assert "panel.open = wanted" in block


def test_the_workbenches_are_opened_from_the_head():
    head = WORLD[WORLD.index('<div class="panel-head map-head">'):
                 WORLD.index('<section id="world-empty-state"')]
    assert 'id="btn-open-sculptor"' in head
    assert 'id="btn-open-render"' in head
    assert 'aria-controls="editor-toolbar"' in head
    assert 'aria-controls="render-studio"' in head

def test_the_reading_key_stacks_instead_of_spanning():
    """`.map-layer-legend` is a three-column grid built for a page-wide strip.

    Floated into a card it kept head | classes | overlays as columns, and the
    classes column collapsed to 5px against 156px chips: every swatch and
    every class name clipped out of sight. A key nobody can read is the exact
    thing the persistent reading band exists to prevent.
    """
    start = STYLES.index("#tab-studio #map-layer-legend {")
    block = STYLES[start:STYLES.index("}", start)]
    assert "grid-template-columns: minmax(0, 1fr)" in block
    options = STYLES[STYLES.index(
        "#tab-studio #map-layer-legend .map-filter-options"):]
    options = options[:options.index("}")]
    assert "max-height: none" in options
    assert "overflow: visible" in options


def test_the_bar_takes_the_occasional_control_not_the_constant_one():
    """The spare room goes to what is reached rarely.

    Choosing which of 45 drawings to look at is the most-used control in the
    workspace and belongs where an author looks first. Export is the
    opposite: reached once a world is finished, not while reading it. The
    first attempt had these the wrong way round.
    """
    hud = WORLD[WORLD.index('<div class="map-hud">'):
                WORLD.index('<div class="zoom-controls"')]
    assert 'class="map-hud-view"' in hud
    assert 'id="btn-export-dropdown"' in hud
    assert 'id="map-detail-select"' in hud
    assert 'id="btn-toggle-map-library"' not in hud, (
        "the map library is a primary control and does not belong in the bar")

    head = WORLD[WORLD.index('<div class="panel-head map-head">'):
                 WORLD.index('<section id="world-empty-state"')]
    assert 'id="btn-toggle-map-library"' in head
    assert 'id="map-view-name"' in head
    # Moved, not duplicated.
    assert 'id="btn-export-dropdown"' not in head
    assert 'id="map-detail-select"' not in head


def test_every_hud_group_takes_back_its_own_pointer_events():
    """`.map-hud` is pointer-events: none so a drag across it pans the map.

    Each group inside puts them back at every width. A group that forgets
    renders perfectly and cannot be clicked -- which is how the relocated
    controls arrived in the compact layout.
    """
    hud_start = STYLES.index(".map-hud {")
    hud_block = STYLES[hud_start:STYLES.index("}", hud_start)]
    assert "z-index: 4" in hud_block
    assert "pointer-events: none" in hud_block

    view_start = STYLES.index(".map-hud-view {")
    view_block = STYLES[view_start:STYLES.index("}", view_start)]
    assert "pointer-events: auto" in view_block


def test_the_world_card_and_right_edge_tools_use_independent_clearance():
    """Variable class keys may shorten the World card, but must never resize
    the right-edge library and tools that only need to clear the fixed dock.
    """
    assert "--world-dock-inset:" in STYLES
    assert "--world-bar-clearance:" in STYLES
    start = STYLES.index("#tab-studio #world-context-panel {")
    block = STYLES[start:STYLES.index("}", start)]
    assert "var(--world-dock-inset)" in block
    assert "var(--world-readout-clearance" in block
    dock = (ROOT / "web" / "map-dock.js").read_text(encoding="utf-8")
    assert "--world-bar-clearance" in dock
    assert "--world-readout-clearance" in dock
    # The two ambient map instruments still sit above the stable dock.
    for selector in ("#tab-studio #map-layer-legend {",
                     "#tab-studio #map-resolution-badge {"):
        chunk = STYLES[STYLES.index(selector):]
        chunk = chunk[:chunk.index("}")]
        assert "bottom: var(--world-bar-clearance)" in chunk, selector

GLOBE_JS = (ROOT / "web" / "globe.js").read_text(encoding="utf-8")
APP_JS = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
PANEL_JS = (ROOT / "web" / "world-panel-manager.js").read_text(
    encoding="utf-8")


def test_the_planet_can_be_put_away():
    """A globe turning in the corner is a moving object beside a still map.

    Most of the time an author is reading a flat plate and the planet is
    peripheral motion they did not ask for.
    """
    hud = WORLD[WORLD.index('<div class="map-hud">'):
                WORLD.index('<div class="zoom-controls"')]
    assert 'id="btn-toggle-planet"' in hud
    assert 'aria-controls="world-planet"' in hud
    assert "#tab-studio #world-planet.is-put-away { display: none; }" in STYLES


def test_putting_the_planet_away_stops_it_rendering():
    """Hidden is not the same as cheap.

    The loop spins a sphere and redraws a WebGL scene sixty times a second
    regardless of whether anything is on screen to see it.
    """
    loop = GLOBE_JS[GLOBE_JS.index("  animate() {"):]
    loop = loop[:loop.index("\n  }")]
    assert "this.canvas?.offsetParent" in loop
    assert loop.index("offsetParent") < loop.index("this.renderer.render"), (
        "the guard must come before the draw call, or it saves nothing")


def test_the_choice_survives_a_reload_and_a_reset_clears_it():
    """An author who put the planet away should not do it again per world.

    It is a display preference and nothing else, so a reset to defaults
    brings the planet back -- which is why it is CLEAR rather than RETAIN in
    the storage-ownership table.
    """
    assert "PLANET_VISIBLE_KEY = 'cartovox.worldPlanetVisible'" in PANEL_JS
    assert "storage.setItem(PLANET_VISIBLE_KEY" in PANEL_JS
    assert "catch (_error)" in PANEL_JS[
        PANEL_JS.index("function planetIsVisible"):PANEL_JS.index("function applyPlanetVisibility")]
    settings = (ROOT / "web" / "app-settings.js").read_text(encoding="utf-8")
    assert "'cartovox.worldPlanetVisible'," in settings


def test_showing_the_planet_again_tells_the_renderer_to_resize():
    """A canvas sized while display:none comes back at zero."""
    apply_fn = PANEL_JS[PANEL_JS.index("function applyPlanetVisibility"):]
    apply_fn = apply_fn[:apply_fn.index("function setupPlanetToggle")]
    assert "new context.Event('resize')" in apply_fn

def test_the_right_edge_holds_one_panel_at_a_time():
    """Every right-side tool follows one declared dock rule.

    Opening a second while one was open used to put it behind the first, which
    read as the button doing nothing. Pairwise exclusions cannot keep up with
    the full set of inspectors, labs and workbenches, so the zone owns it.
    """
    block = PANEL_JS[PANEL_JS.index("const WORLD_PANEL_ZONES"):]
    block = block[:block.index("function setupWorkbenchToggles")]
    assert "right: Object.freeze([" in block
    assert "function claimWorldPanel(panelId, options = {})" in block
    assert "WORLD_PANEL_ZONES[zone].forEach" in block
    assert "if (otherId !== panelId) hideWorldPanel(otherId, options)" in block
    assert "'atlas:claim-world-panel'" in block


def test_the_exclusion_does_not_depend_on_listener_order():
    """The shell registers its collapse handler at DOMContentLoaded and this
    at app setup, so the class has already flipped by the time this runs.

    The first attempt read it inline and therefore never fired.
    """
    block = PANEL_JS[PANEL_JS.index("function setupRightEdgeExclusion"):]
    block = block[:block.index("function captureWorldWorkspacePanels")]
    assert "context.setTimeout?.(" in block
    assert "!library.classList?.contains('is-panel-collapsed')" in block
    # And closing the library from here must not re-enter the exclusion.
    assert "closingRightEdge" in block


def test_map_detail_is_one_control_not_a_word_beside_a_select():
    """Only the select wore the bar's clothes, so its label sat bare on the
    map next to it."""
    start = STYLES.index("#tab-studio .map-hud-view .map-detail-control {")
    block = STYLES[start:STYLES.index("}", start)]
    assert "background: var(--map-scrim-soft)" in block
    assert "border: 1px solid var(--line-strong)" in block
    # The select drops its own frame so the pair reads as one chip.
    inner = STYLES[STYLES.index(
        "#tab-studio .map-hud-view .map-detail-control > #map-detail-select"):]
    inner = inner[:inner.index("}")]
    assert "border: 0" in inner
    assert "background: transparent" in inner


def test_the_library_summary_stacks_instead_of_overlapping_itself():
    """A two-column flex row built for a page-wide strip.

    In a 392px panel the "43 of 45 views" badge landed on top of the
    "Generated views" label, overlapping it by 33px.
    """
    start = STYLES.index("#tab-studio #generated-map-library .map-browser-summary")
    block = STYLES[start:STYLES.index("}", start)]
    assert "display: block" in block
    actions = STYLES[STYLES.index(
        "#tab-studio #generated-map-library .map-browser-actions"):]
    actions = actions[:actions.index("}")]
    assert "flex-wrap: wrap" in actions


def test_the_library_says_which_things_contain_which():
    """It read as one flat list because the sizes said the opposite of the
    structure: group headings at 10.5px over views at 12.5px, so an item
    looked more important than the section holding it.

    Sections are now quiet uppercase labels with a rule under the row, and
    the views are the loud part -- they are what an author is choosing.
    """
    section = STYLES[STYLES.index(
        "#tab-studio #generated-map-library .map-category-btn {"):]
    section = section[:section.index("}")]
    assert "text-transform: uppercase" in section
    assert "letter-spacing" in section
    assert "var(--dock-ink-3)" in section

    bar = STYLES[STYLES.index(
        "#tab-studio #generated-map-library .map-category-bar {"):]
    bar = bar[:bar.index("}")]
    assert "border-bottom" in bar


def test_the_style_select_left_nothing_behind_it():
    """Removing a control is only safe if it was a second door.

    All eight of its options are views in the map library -- seven under
    Cartography, Physical relief under Terrain & geology -- so every one of
    them is still one click away. This checks that against the registry
    rather than against my memory of it.
    """
    from world.map_catalog import STATIC_MAP_VIEWS, STYLE_TITLES

    was_offered = ("relief", "style_tolkien", "style_nautical", "style_modern",
                   "style_political", "style_realms", "style_ink",
                   "style_grimdark")
    # The catalog builds a `style_<key>` view for each of these, and lists the
    # rest of the views outright.
    reachable = {f"style_{key}" for key in STYLE_TITLES}
    reachable.update(view["id"] for view in STATIC_MAP_VIEWS)
    missing = sorted(set(was_offered) - reachable)
    assert missing == [], (
        f"{missing} was reachable only from the style select; removing it "
        "would hide those views")


def test_the_head_still_names_the_view_on_screen():
    """The select was also the only always-visible label for the current
    view. The library names it too, but the library closes."""
    assert 'id="map-view-name"' in WORLD
    catalog = (ROOT / "web" / "map-catalog.js").read_text(encoding="utf-8")
    body = catalog[catalog.index("function selectMapView"):]
    body = body[:body.index("\n      function prepareGenerationModal")]
    assert "node('map-view-name')" in body
    # The catalog's field is `title`. Reading a field that is not there
    # printed the raw id -- "style_tolkien" in the head, which is worse than
    # the select it replaced.
    assert "viewName.textContent = view.title" in body


def test_the_head_does_not_repeat_the_open_librarys_view_name():
    """The compact name is fallback context, not a duplicate heading."""
    survey = (ROOT / "web" / "survey-sheet.css").read_text(encoding="utf-8")
    selector = (
        "#app #tab-studio .studio-layout:has("
        "#generated-map-library:not(.is-panel-collapsed)) #map-view-name")
    assert selector in survey
    rule = survey[survey.index(selector):]
    rule = rule[:rule.index("}")]
    assert "display: none" in rule


def test_the_inspector_close_button_sits_in_the_corner():
    """`.cell-inspector-head > div` was written for the title block, which
    stacks an eyebrow over a name. It caught the actions block too, so the
    close button stacked under "Report this place" -- 107px in from the
    panel's right edge, 43px down, which is nowhere anyone looks for it.
    """
    start = STYLES.index(".cell-inspector-head > div")
    rule = STYLES[start:STYLES.index("}", start)]
    assert ":not(.cell-inspector-actions)" in rule
    actions = STYLES[STYLES.index(".cell-inspector-actions {"):]
    actions = actions[:actions.index("}")]
    assert "display: flex" in actions


def test_inspecting_a_cell_claims_the_right_edge():
    """The inspector opens at z-index 6 against the library's 12.

    Clicking a cell with the library open drew the whole panel underneath
    it -- measured, the close button hit-tested as `.map-browser-actions`.
    Inspecting is a deliberate act, so it takes the edge.
    """
    app = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
    inspector = (ROOT / "web" / "cell-inspector.js").read_text(encoding="utf-8")
    body = inspector[inspector.index("async function inspect"):]
    body = body[:body.index("elements.cellInspector.classList?.remove('hidden')")]
    assert "context.claimWorldPanel?.('cell-inspector')" in body

    helper = PANEL_JS[PANEL_JS.index("function claimWorldPanel"):]
    helper = helper[:helper.index("function clearRightEdge")]
    assert "WORLD_PANEL_ZONES[zone].forEach" in helper
    assert "hideWorldPanel(otherId, options)" in helper
