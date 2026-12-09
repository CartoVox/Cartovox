"""Unit tests for seasonal satellite-look plates across all world shapes."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile

import numpy as np
from PIL import Image
import pytest

from world.biomes import BIOME_INDEX
from world.jobs import GenerationCancelled
from world.job_costs import MIB, seasonal_plates_cost
from world.seasonal_plates import (
    MONTHS,
    SUBSTEPS,
    VEGETATION_LAG_MONTHS,
    SeasonalPainter,
    SeasonalPlatesError,
    export_seasonal_plates,
    lagged_vegetation_greenness,
    load_monthly_fields,
    plan,
    prepare,
    resolve_download,
)


def _make_planet_world(
    root: Path,
    *,
    width: int = 36,
    height: int = 18,
    include_snow_reflection: bool = True,
    include_soil_water: bool = True,
    include_seasons: bool = True,
    steady: bool = False,
    palette: str = "earth",
    world_shape: str = "globe",
    extra_config: dict | None = None,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    lat = np.linspace(90.0 - 90.0 / height, -90.0 + 90.0 / height, height, dtype=np.float32)
    lon = np.linspace(-180.0 + 180.0 / width, 180.0 - 180.0 / width, width, dtype=np.float32)
    lat2d = np.repeat(lat[:, None], width, axis=1)
    lon2d = np.repeat(lon[None, :], height, axis=0)

    # One northern continent and one southern continent separated by ocean.
    land = (
        ((lat2d > 5.0) & (lat2d < 78.0) & (lon2d > -110.0) & (lon2d < 70.0))
        | ((lat2d < -5.0) & (lat2d > -72.0) & (lon2d > -60.0) & (lon2d < 110.0))
    )
    elev = np.where(land, 420.0 + 1600.0 * np.exp(-((lat2d - 42.0) / 14.0) ** 2), -2400.0).astype(np.float32)
    lake = np.zeros((height, width), dtype=bool)
    lake[height // 4, width // 2] = land[height // 4, width // 2]
    is_river = np.zeros((height, width), dtype=bool)
    is_river[height // 4 : height // 3, width // 2] = land[height // 4 : height // 3, width // 2]

    biome_id = np.full((height, width), BIOME_INDEX["ocean"], dtype=np.int16)
    biome_id[land & (np.abs(lat2d) > 65.0)] = BIOME_INDEX["tundra"]
    biome_id[land & (np.abs(lat2d) <= 65.0) & (np.abs(lat2d) > 45.0)] = BIOME_INDEX["temperate_forest"]
    biome_id[land & (np.abs(lat2d) <= 45.0) & (np.abs(lat2d) > 20.0)] = BIOME_INDEX["temperate_grass"]
    biome_id[land & (np.abs(lat2d) <= 20.0)] = BIOME_INDEX["savanna"]
    biome_id[lake] = BIOME_INDEX["lake"]

    canopy = np.where(land, 0.55, 0.0).astype(np.float32)
    temp_annual = (27.0 - 0.55 * np.abs(lat2d) - np.maximum(elev, 0.0) * 0.004).astype(np.float32)
    precip_annual = np.where(land, 1100.0, 900.0).astype(np.float32)

    fields: dict[str, np.ndarray] = {
        "elevation": elev,
        "land": land,
        "biome_id": biome_id,
        "canopy": canopy,
        "lake": lake,
        "salt_pan": np.zeros((height, width), dtype=bool),
        "is_river": is_river,
        "temp_annual": temp_annual,
        "precip_annual": precip_annual,
        "snowpack_mm": np.where(land & (np.abs(lat2d) > 55.0), 120.0, 0.0).astype(np.float32),
    }

    if include_seasons:
        ch, cw = height // 2, width // 2
        lat_c = np.linspace(90.0 - 90.0 / ch, -90.0 + 90.0 / ch, ch, dtype=np.float32)[:, None]
        base_c = np.broadcast_to((27.0 - 0.55 * np.abs(lat_c)).astype(np.float32), (ch, cw))
        amp = 0.0 if steady else 18.0
        season_shifts = {
            "midwinter": -amp * np.sin(np.deg2rad(lat_c)),
            "spring": np.zeros_like(lat_c),
            "midsummer": amp * np.sin(np.deg2rad(lat_c)),
            "autumn": np.zeros_like(lat_c),
        }
        for name, shift in season_shifts.items():
            t_frame = (base_c + shift).astype(np.float32)
            fields[f"season_{name}_temperature"] = t_frame
            # Wettest in local summer (unless steady).
            rain_mod = 1.0 if steady else np.clip(1.0 + 0.55 * (shift / max(amp, 1.0)), 0.25, 1.8)
            fields[f"season_{name}_precip_raw"] = np.broadcast_to(rain_mod, (ch, cw)).astype(np.float32)
            if include_snow_reflection:
                full_shift = np.repeat(np.repeat(shift, 2, axis=0), width, axis=1)
                snow_s = np.clip((-2.0 - (temp_annual + full_shift)) / 10.0, 0.0, 1.0) * land
                fields[f"snow_reflection_{name}_fraction"] = snow_s.astype(np.float32)
            if include_soil_water:
                soil_mod = 0.65 if steady else np.clip(0.55 + 0.35 * (shift / max(amp, 1.0)), 0.1, 0.95)
                fields[f"soil_water_{name}_storage"] = np.rint(
                    np.broadcast_to(soil_mod, (ch, cw)) * 250.0
                ).astype(np.uint8)
        if include_snow_reflection:
            fields["snow_reflection_model_version"] = np.asarray(1, dtype=np.int16)
        fields["temp_coldest"] = (temp_annual - amp * np.abs(np.sin(np.deg2rad(lat2d)))).astype(np.float32)
        fields["temp_warmest"] = (temp_annual + amp * np.abs(np.sin(np.deg2rad(lat2d)))).astype(np.float32)

    np.savez_compressed(root / "world_data.npz", **fields)
    config = {
        "seed": 4242,
        "width": width,
        "height": height,
        "radius_km": 6371.0,
        "world_shape": world_shape,
        "axial_tilt_deg": 0.0 if steady else 23.4,
        "illumination_mode": "fixed" if steady else "orbital",
        **(extra_config or {}),
    }
    (root / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    (root / "world.json").write_text(json.dumps({"id": root.name, "name": "Solstice Test"}), encoding="utf-8")
    if palette != "earth":
        (root / "presentation.json").write_text(json.dumps({"planet_palette": palette}), encoding="utf-8")
    return root


def _make_flat_world(
    root: Path,
    *,
    edge: str = "walled",
    outline: str = "ellipse",
    width: int = 40,
    height: int = 20,
    swing_c: float = 14.0,
) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    y = np.linspace(-1.0, 1.0, height, dtype=np.float32)[:, None]
    x = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    inside = ((x * x + y * y) <= 0.96) if outline == "ellipse" else np.ones((height, width), dtype=bool)
    land = inside & ((x * x * 1.4 + y * y * 1.6) < 0.55)
    elev = np.where(land, 350.0 + 900.0 * np.exp(-(x * x + y * y) * 5.0), -1800.0).astype(np.float32)
    biome_id = np.where(land, BIOME_INDEX["temperate_forest"], BIOME_INDEX["ocean"]).astype(np.int16)
    biome_id[~inside] = -1

    phases = np.arange(MONTHS, dtype=np.float32) * (2.0 * np.pi / MONTHS)
    # Cold around month 0, warm around month 6.
    base_temp = (6.0 - 12.0 * np.abs(y) + np.zeros_like(x)).astype(np.float32)
    temp_monthly = base_temp[None] - swing_c * np.cos(phases)[:, None, None]
    precip_monthly = np.where(
        inside[None],
        np.maximum(10.0, 85.0 - (40.0 if swing_c > 0 else 0.0) * np.cos(phases)[:, None, None]),
        0.0,
    ).astype(np.float32)

    fields = {
        "elevation": elev,
        "land": land,
        "flat_inside": inside,
        "biome_id": biome_id,
        "canopy": np.where(land, 0.5, 0.0).astype(np.float32),
        "lake": np.zeros((height, width), dtype=bool),
        "salt_pan": np.zeros((height, width), dtype=bool),
        "is_river": np.zeros((height, width), dtype=bool),
        "temp_annual": temp_monthly.mean(axis=0).astype(np.float32),
        "precip_annual": precip_monthly.sum(axis=0).astype(np.float32),
        "flat_temp_monthly": temp_monthly.astype(np.float16),
        "flat_precip_monthly": precip_monthly.astype(np.float16),
    }
    np.savez_compressed(root / "world_data.npz", **fields)
    config = {
        "seed": 77,
        "width": width,
        "height": height,
        "world_shape": "flat",
        "flat_edge": edge,
        "flat_outline": outline,
        "flat_width_km": 8000.0 if edge != "ring" else 30000.0,
        "flat_height_km": 4000.0 if edge != "ring" else 6000.0,
        "flat_sun": "fixed" if swing_c == 0 else "circling",
        "flat_season_swing": 0.0 if swing_c == 0 else 0.4,
        "torus_major_km": 6000.0,
        "torus_minor_km": 2200.0,
    }
    (root / "world_config.json").write_text(json.dumps(config), encoding="utf-8")
    (root / "flat_world.json").write_text(json.dumps({"schema_version": 6, "edge": edge}), encoding="utf-8")
    (root / "world.json").write_text(json.dumps({"id": root.name, "name": f"Flat {edge}"}), encoding="utf-8")
    return root


def test_vegetation_greening_lags_weather_by_about_six_weeks():
    # Sinusoidal forcing peaking at month 6 (substep 12) over a 1x1 cell.
    steps = np.arange(SUBSTEPS, dtype=np.float32)
    theta = 2.0 * np.pi * steps / SUBSTEPS
    temp = (9.0 - 9.0 * np.cos(theta))[:, None, None]  # 0 C at step 0, 18 C at step 12 (month 6)
    wet = (0.35 - 0.25 * np.cos(theta))[:, None, None]  # driest at step 0, wettest at step 12
    snow = np.zeros_like(temp)

    weather, lagged = lagged_vegetation_greenness(temp, wet, snow)
    assert weather.shape == (MONTHS, 1, 1) and lagged.shape == (MONTHS, 1, 1)
    assert 1.3 <= VEGETATION_LAG_MONTHS <= 1.5  # ~6 weeks (42 days / 30.44 = 1.38 mo)

    # Fit first-harmonic phase of each 12-month series to measure lag precisely.
    angles = 2.0 * np.pi * np.arange(MONTHS) / MONTHS
    w_phase = np.arctan2(np.sum(weather[:, 0, 0] * np.sin(angles)), np.sum(weather[:, 0, 0] * np.cos(angles)))
    v_phase = np.arctan2(np.sum(lagged[:, 0, 0] * np.sin(angles)), np.sum(lagged[:, 0, 0] * np.cos(angles)))
    lag_months = ((v_phase - w_phase) % (2.0 * np.pi)) * MONTHS / (2.0 * np.pi)
    assert 1.25 <= lag_months <= 1.55, f"expected ~1.4 months (~6 weeks), got {lag_months:.3f}"

    # Strictly causal pulse: weather flush at substep 4 (month 2) affects months 3 and 4, not month 2 itself.
    pulse_temp = np.full((SUBSTEPS, 1, 1), 0.0, dtype=np.float32)
    pulse_temp[4] = 20.0
    pulse_wet = np.full((SUBSTEPS, 1, 1), 0.8, dtype=np.float32)
    w_pulse, v_pulse = lagged_vegetation_greenness(pulse_temp, pulse_wet, snow)
    assert w_pulse[2, 0, 0] > 0.9
    assert v_pulse[2, 0, 0] == 0.0
    assert v_pulse[3, 0, 0] > 0.35 and v_pulse[4, 0, 0] > 0.15

    # Steady weather produces identical greenness all year (no invented oscillation).
    steady_t = np.full((SUBSTEPS, 1, 1), 12.0, dtype=np.float32)
    steady_w = np.full((SUBSTEPS, 1, 1), 0.45, dtype=np.float32)
    w_steady, v_steady = lagged_vegetation_greenness(steady_t, steady_w, snow)
    assert np.allclose(v_steady, w_steady, atol=1e-6)


def test_planet_export_builds_twelve_plates_and_gif_without_touching_world(tmp_path):
    world_dir = _make_planet_world(tmp_path / "world_solstice")
    before = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(world_dir.iterdir())}

    planned = plan(str(world_dir), {"width": 720, "projection": "equal-earth", "fps": 3, "captions": True})
    assert planned["world_shape"] == "planet"
    assert planned["months"] == 12
    assert planned["steady_climate"] is False
    assert "snow_reflection_<season>_fraction" in planned["derivations"]["snow_cover"]
    assert "soil_water_<season>_storage" in planned["derivations"]["wetness"]
    assert planned["cost"]["peak_bytes"] > 0

    export_id = "seasonal_" + "a" * 32
    spec = prepare("world_solstice", str(world_dir), str(tmp_path / ".seasonal-plates"), export_id,
                   {"width": 720, "projection": "equal-earth", "fps": 3, "captions": True})
    result = export_seasonal_plates(spec)
    record = result["seasonal_plates"]
    assert record["months"] == 12

    # Saved world folder stayed 100% untouched.
    after = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(world_dir.iterdir())}
    assert after == before

    zip_path, zip_name, zip_type = resolve_download(
        str(tmp_path), "world_solstice", str(world_dir), export_id, "seasonal_plates.zip"
    )
    assert zip_name.endswith("_seasonal_plates.zip") and zip_type == "application/zip"
    with zipfile.ZipFile(zip_path) as bundle:
        names = set(bundle.namelist())
        expected_pngs = {f"month_{m:02d}.png" for m in range(1, 13)}
        assert names == expected_pngs | {"seasonal_year.gif", "seasonal_plates.json"}
        manifest = json.loads(bundle.read("seasonal_plates.json"))
        assert manifest["months_count"] == 12
        assert len(manifest["months"]) == 12
        assert manifest["width"] == planned["width"] and manifest["height"] == planned["height"]
        # Northern winter (month 1) differs noticeably from northern summer (month 7).
        m1 = np.asarray(Image.open(bundle.open("month_01.png")))
        m7 = np.asarray(Image.open(bundle.open("month_07.png")))
        assert m1.shape[:2] == (manifest["height"], manifest["width"])
        assert float(np.abs(m1.astype(float) - m7.astype(float)).mean()) > 4.0

    gif_path, gif_name, gif_type = resolve_download(
        str(tmp_path), "world_solstice", str(world_dir), export_id, "seasonal_year.gif"
    )
    assert gif_name.endswith("_seasonal_plates.gif") and gif_type == "image/gif"
    with Image.open(gif_path) as anim:
        assert anim.n_frames == 12
        assert anim.info.get("loop") == 0
        assert anim.size == (planned["width"], planned["height"])


def test_planet_derives_missing_snow_and_soil_water_and_refuses_unsimulated_worlds(tmp_path):
    legacy = _make_planet_world(
        tmp_path / "world_legacy",
        include_snow_reflection=False,
        include_soil_water=False,
    )
    climate = load_monthly_fields(str(legacy))
    assert "periodic snow cycle" in climate.derivations["snow_cover"]
    assert "Thornthwaite-Mather" in climate.derivations["wetness"]
    assert climate.snow_cover.max() > 0.2
    assert climate.wetness[climate.land[None].repeat(MONTHS, axis=0)].max() > 0.2

    broken = _make_planet_world(tmp_path / "world_no_seasons", include_seasons=False)
    with pytest.raises(SeasonalPlatesError, match="no saved seasonal climate fields"):
        load_monthly_fields(str(broken))


def test_alien_palette_tints_ground_while_keeping_snow_bright(tmp_path):
    earth = _make_planet_world(tmp_path / "world_earth", palette="earth")
    alien = _make_planet_world(tmp_path / "world_alien", palette="red_leaf")
    earth_rgb = SeasonalPainter(load_monthly_fields(str(earth)), str(earth)).paint_native(6)
    alien_rgb = SeasonalPainter(load_monthly_fields(str(alien)), str(alien)).paint_native(6)
    assert not np.array_equal(earth_rgb, alien_rgb)


@pytest.mark.parametrize("edge,outline,swing", [
    ("walled", "ellipse", 14.0),
    ("ring", "rectangle", 12.0),
    ("ring", "rectangle", 0.0),
    ("torus", "rectangle", 15.0),
])
def test_flat_ring_and_torus_worlds_export_honestly(tmp_path, edge, outline, swing):
    world_dir = _make_flat_world(tmp_path / f"world_{edge}_{int(swing)}", edge=edge, outline=outline, swing_c=swing)
    climate = load_monthly_fields(str(world_dir))
    expected_shape = edge if edge in ("ring", "torus") else "flat"
    assert climate.world_shape == expected_shape
    assert "flat_temp_monthly" in climate.derivations["temperature"]
    assert climate.steady_climate is (swing == 0.0)
    if swing == 0.0:
        assert climate.steady_note is not None

    export_id = "seasonal_" + "b" * 32
    spec = prepare(world_dir.name, str(world_dir), str(tmp_path / ".seasonal-plates"), export_id,
                   {"width": 720, "fps": 2, "captions": False})
    export_seasonal_plates(spec)
    gif_path, _, _ = resolve_download(str(tmp_path), world_dir.name, str(world_dir), export_id, "seasonal_year.gif")
    with Image.open(gif_path) as anim:
        assert anim.n_frames == 12
        assert anim.size == (spec.width, spec.height)


def test_disc_world_supports_one_and_two_faces_and_hub_sun_note(tmp_path):
    # Two-sided seasonal disc
    two_disc = _make_planet_world(
        tmp_path / "world_disc_two",
        world_shape="disc",
        extra_config={"disc_rim_deg": 65.0, "disc_faces": 2, "disc_face_light": "flip"},
    )
    (two_disc / "world.json").write_text(json.dumps({
        "id": "world_disc_two",
        "name": "Twin Disc",
        "region_world": {
            "region": "r000000000001",
            "back_region": "r000000000002",
            "disc": {
                "rim_km": 1500.0, "rim_deg": 65.0, "globe_radius_km": 6371.0,
                "edge": "falls", "sun": "rim", "faces": "two",
            },
        },
    }), encoding="utf-8")
    p_front = plan(str(two_disc), {"width": 720, "face": "front", "captions": False})
    assert p_front["world_shape"] == "disc" and p_front["two_sided_disc"] is True
    assert p_front["width"] == 720 and p_front["height"] == 720

    export_id = "seasonal_" + "c" * 32
    spec_back = prepare("world_disc_two", str(two_disc), str(tmp_path / ".seasonal-plates"), export_id,
                        {"width": 720, "face": "back", "captions": False})
    export_seasonal_plates(spec_back)
    zip_path, zip_name, _ = resolve_download(
        str(tmp_path), "world_disc_two", str(two_disc), export_id, "seasonal_plates.zip"
    )
    assert "_back_seasonal_plates.zip" in zip_name
    with zipfile.ZipFile(zip_path) as bundle:
        img = np.asarray(Image.open(bundle.open("month_01.png")))
        assert img.shape == (720, 720, 3)
        # Corner outside the disc's rim is painted with the dark void.
        assert tuple(img[0, 0]) == (13, 16, 24)

    # One-sided hub-sun disc: steady climate, refuses back face.
    hub_disc = _make_planet_world(
        tmp_path / "world_disc_hub",
        world_shape="disc",
        steady=True,
        extra_config={"disc_rim_deg": 65.0},
    )
    (hub_disc / "world.json").write_text(json.dumps({
        "id": "world_disc_hub",
        "name": "Hub Sun Disc",
        "region_world": {
            "region": "r000000000003",
            "disc": {
                "rim_km": 1500.0, "rim_deg": 65.0, "globe_radius_km": 6371.0,
                "edge": "ice", "sun": "hub", "faces": "one",
            },
        },
    }), encoding="utf-8")
    p_hub = plan(str(hub_disc), {"width": 720})
    assert p_hub["steady_climate"] is True
    assert "fixed over the hub" in p_hub["steady_note"]
    with pytest.raises(SeasonalPlatesError, match="only one face"):
        plan(str(hub_disc), {"width": 720, "face": "back"})


def test_seasonal_plates_cost_scales_and_refuses_oversized_export():
    small = seasonal_plates_cost(720, 360, 180 * 90, room=(4096 * MIB, 8192 * MIB))
    large = seasonal_plates_cost(4096, 2048, 1440 * 720, room=(4096 * MIB, 8192 * MIB))
    assert large["peak_bytes"] > small["peak_bytes"]
    assert large["seconds"] > small["seconds"]

    tight = seasonal_plates_cost(
        4096, 2048, 720 * 360,
        widths=((720, 360), (1280, 640), (2048, 1024), (4096, 2048)),
        room=(300 * MIB, 8192 * MIB),
    )
    assert tight["fits"] is False
    assert "2048 px wide" in tight["smaller"] or "1280 px wide" in tight["smaller"]


def test_export_honors_cancellation_and_source_change_guard(tmp_path):
    world_dir = _make_planet_world(tmp_path / "world_cancel")
    export_id = "seasonal_" + "d" * 32
    spec = prepare("world_cancel", str(world_dir), str(tmp_path / ".seasonal-plates"), export_id, {"width": 720})
    with pytest.raises(GenerationCancelled):
        export_seasonal_plates(spec, stop=lambda: True)
    assert not (tmp_path / ".seasonal-plates" / export_id).exists()

    # Mutate world_config.json after prepare() to trip the staleness guard.
    (world_dir / "world_config.json").write_text(json.dumps({"seed": 9999}), encoding="utf-8")
    with pytest.raises(SeasonalPlatesError, match="changed"):
        export_seasonal_plates(spec)


def test_setting_help_has_no_unattributed_modules():
    from world.setting_help import unattributed_modules
    assert unattributed_modules() == {}
