"""A place's year of weather as a climate chart and a climate box.

The cell inspector gives a place's annual figures; the weather year gives
the whole world's year as frames. This module gives one place its year:
month by month, the mean temperature and the daily high and low, the rain,
the share that falls as snow, the dry months, and the warmest day and
coldest night a typical month brings. It is drawn as a Walter-Lieth style
chart (temperature against rain at 10 degrees to 20 millimetres, the dry
season where the temperature line rises above the rain) and tabled as a
climate box, and both are read only from the saved world:

* **The months** are the world's own. A world with a moon cuts its year into
  as many equal parts as the moon's months nearly fill it; a moonless world,
  or one whose moon makes too few or too many months for a chart, into
  twelve. A month's values average eight days spread through it.
* **Temperature** follows the four solved seasons, blended through the year
  in solar longitude as the weather year blends them (world/weather_year.py),
  read at the place's seasonal cell and moved so their year averages the
  place's own annual mean at full resolution. The daily range and the
  day-to-day spread are the weather extremes' estimates
  (world/weather_extremes.py): plausible, never a record.
* **Rain** is the four seasons' calibrated rates at the place's own cell
  (world/climate_lab.py ``seasonal_frames``), blended the same way and scaled
  so the months add up to the place's annual rain.
* **The climate class** is the saved Koppen class (world/koppen.py), the one
  the inspector and the Koppen map show.

Nothing here is simulated anew, and every month between two solved seasons
is a blend of two real solved moments; the chart says so.
"""
from __future__ import annotations

import csv
import io
import math
from typing import Any, Dict, List, Mapping, Optional

from .ui_text import Figure, Joined, Text, messages, say, unavailable_note

SCHEMA_VERSION = 1
#: Days averaged inside each month.
SAMPLES_PER_MONTH = 8
#: Month counts a chart is drawn with; outside them the year is cut in twelve.
MONTH_RANGE = (6, 24)
DEFAULT_MONTHS = 12
#: Walter-Lieth: 10 degrees on the temperature axis stand for 20 mm of rain.
RAIN_PER_DEGREE_MM = 2.0
#: Above this monthly rain the chart's rain axis is compressed tenfold.
HUMID_MM = 100.0
#: The mean temperature over which all of a month's precipitation is rain,
#: and under which all of it is snow (a linear partition between).
RAIN_ABOVE_C = 2.0
SNOW_BELOW_C = -2.0
FORMATS = {"svg": "image/svg+xml", "png": "image/png", "pdf": "application/pdf",
           "csv": "text/csv; charset=utf-8"}
UNITS = ("metric", "imperial")
#: Ink of the chart: temperature red, rain blue, as Walter and Lieth drew them.
TEMPERATURE_INK = "#b8322a"
RAIN_INK = "#2f62a8"
RAIN_FILL = "#c7d8ee"
DRY_INK = "#c4892c"
PAPER = "#ffffff"
INK = "#2a2a2a"


def month_spans(year_days: float, calendar: Mapping[str, Any]) -> Dict[str, Any]:
    """The months a chart is cut into: their count, length and why."""
    month = calendar.get("month") or {}
    count = int(month.get("whole_months_in_a_year") or 0)
    lunar = MONTH_RANGE[0] <= count <= MONTH_RANGE[1]
    if not lunar:
        count = DEFAULT_MONTHS
    length = float(year_days) / count
    if lunar:
        note = Text("The year cut into {count} equal months of {days} days, as many as its "
                    "moon's months nearly fill it.", count=count, days=Figure(length, ".1f"))
    elif month:
        note = Text("The year cut into twelve equal parts of {days} days: its moon makes too few "
                    "or too many months for a chart.", days=Figure(length, ".1f"))
    else:
        note = Text("The year cut into twelve equal parts of {days} days: this world has no "
                    "moon to keep months by.", days=Figure(length, ".1f"))
    return {"count": count, "days": length, "lunar": lunar, "note": note}


def _expected_maximum_z(samples: float) -> float:
    """How many spreads above the mean the warmest of ``samples`` days lies,
    for days drawn independently from one normal spread (the usual
    asymptotic estimate)."""
    n = max(float(samples), 2.0)
    root = math.sqrt(2.0 * math.log(n))
    return max(0.0, root - (math.log(math.log(n)) + math.log(4.0 * math.pi)) / (2.0 * root))


def _snow_share(temperature_c: float) -> float:
    if temperature_c >= RAIN_ABOVE_C:
        return 0.0
    if temperature_c <= SNOW_BELOW_C:
        return 1.0
    return (RAIN_ABOVE_C - temperature_c) / (RAIN_ABOVE_C - SNOW_BELOW_C)


def _season_value(series: List[float], phase: float) -> float:
    from .weather_year import season_blend
    low, high, weight = season_blend(len(series), phase)
    return (1.0 - weight) * series[low] + weight * series[high]


def _month_value(series: List[float], phase: float) -> float:
    """A flat world's twelve months read at a phase of the year: month ``m``
    is the middle of ``(m + 0.5) / 12``, and the year joins round."""
    count = len(series)
    position = (float(phase) % 1.0) * count - 0.5
    low = int(math.floor(position))
    weight = position - low
    return (1.0 - weight) * series[low % count] + weight * series[(low + 1) % count]


def _flat_months(world_dir: str, lat: float, lon: float) -> Optional[Dict[str, Any]]:
    """A flat world's twelve months at a place (world/flat_climate.py), or
    None for a globe or a disc: temperature (°C) and rain as a yearly rate
    (mm a year), and the place on the sheet."""
    import os
    from .flat_library import FLAT_FILE
    if not os.path.isfile(os.path.join(world_dir, FLAT_FILE)):
        return None
    import numpy as np
    from .flat_library import frame_cell
    with np.load(os.path.join(world_dir, "world_data.npz"), allow_pickle=False) as data:
        if "flat_temp_monthly" not in data.files or "flat_precip_monthly" not in data.files:
            return None
        temperature = np.asarray(data["flat_temp_monthly"])
        rain = np.asarray(data["flat_precip_monthly"])
    row, col = frame_cell(lat, lon, temperature.shape[2], temperature.shape[1])
    months = temperature.shape[0]
    return {"temperature_c": [float(v) for v in temperature[:, row, col]],
            "rain_rate": [max(0.0, float(v)) * months for v in rain[:, row, col]]}


def _place_name(world_dir: str, lat: float, lon: float, name: Optional[str]) -> str:
    if name:
        return " ".join(str(name).split())[:80]
    # A place on a flat world is where it lies on the sheet.
    import os
    from .flat_library import FLAT_FILE
    if os.path.isfile(os.path.join(world_dir, FLAT_FILE)):
        from .flat_library import saved_grid
        x_km, y_km = saved_grid(world_dir).frame_point(lat, lon)
        return (f"{abs(float(x_km)):,.0f} km {'E' if x_km >= 0 else 'W'}, "
                f"{abs(float(y_km)):,.0f} km {'N' if y_km >= 0 else 'S'} of the middle")
    # A place on a disc is where it lies from the hub, not its hidden
    # globe's degrees.
    from .disc_worlds import disc_of, hub_of
    disc = disc_of(world_dir)
    if disc is not None:
        hub = hub_of(disc, lat, lon)
        return f"{hub['distance_km']:,.0f} km from the hub, bearing {hub['bearing_deg']:.0f}°"
    return (f"{abs(lat):.2f}°{'N' if lat >= 0 else 'S'} "
            f"{abs(lon):.2f}°{'E' if lon >= 0 else 'W'}")


def _disc_point(world_dir: str, lat: float, lon: float, point: Dict[str, Any]) -> Dict[str, Any]:
    """A place's year-round reading on a disc's own map (world/disc_worlds.py
    ``disc_cell``), finer than its hidden globe's cell: its warmth, rain,
    height and climate class. The globe's reading stands where the map is
    not built."""
    from .disc_worlds import disc_cell
    cell = disc_cell(world_dir, lat, lon)
    if cell is None:
        return point
    out = dict(point)
    out.update(temperature_c=cell["temperature_c"], precipitation_mm=cell["precipitation_mm"],
               elevation_m=cell["elevation_m"], land=cell["land"])
    if cell.get("koppen"):
        # The globe's cause is kept only for the class it explains.
        before = point.get("koppen") or {}
        out["koppen"] = {**(before if before.get("code") == cell["koppen"]["code"] else {}),
                         "code": cell["koppen"]["code"], "name": Text(cell["koppen"]["name"])}
    elif not cell["land"]:
        out.pop("koppen", None)
    out["hub"] = cell.get("hub")
    return out


def climograph(world_dir: str, lat: Any, lon: Any, name: Optional[str] = None) -> Dict[str, Any]:
    """One place's year, month by month, from the saved climate."""
    from .climate_lab import seasonal_frames
    from .hover_reading import read_point
    from .weather_events import DayClock
    from .weather_extremes import climatology
    from .weather_route import _blend_at, _cell
    from .weather_year import load_year

    lat, lon = float(lat), float(lon)
    if not (math.isfinite(lat) and math.isfinite(lon)) or abs(lat) > 90:
        raise ValueError("A place needs a latitude from -90 to 90 and a finite longitude")
    lon = ((lon + 180.0) % 360.0) - 180.0
    try:
        year = load_year(world_dir)
    except LookupError as exc:
        return {"schema_version": SCHEMA_VERSION, "available": False, **unavailable_note(exc)}
    at = {"lat": lat, "lon": lon}
    rain = seasonal_frames(world_dir, "precip_raw", at=at)
    temperature = seasonal_frames(world_dir, "temperature", at=at)
    if not (rain.get("available") and temperature.get("available")
            and rain.get("at_point") and temperature.get("at_point")):
        return {"schema_version": SCHEMA_VERSION, "available": False,
                "note": Text("This world lacks the saved seasons a climate chart is drawn from. "
                             "Re-simulate it to chart a place's year.")}
    order = list(year.seasons)
    by_season = {row["season"]: row["value"] for row in temperature["at_point"]}
    frame_t = [float(by_season[season]) for season in order]
    by_season = {row["season"]: row["value"] for row in rain["at_point"]}
    rain_rate = [max(0.0, float(by_season[season])) for season in order]
    point = _disc_point(world_dir, lat, lon, read_point(world_dir, lat, lon))
    # A flat world keeps its twelve months: they are read directly.
    flat = _flat_months(world_dir, lat, lon)
    if flat is not None:
        frame_t, rain_rate = flat["temperature_c"], flat["rain_rate"]
    annual_t = point.get("temperature_c")
    offset = (float(annual_t) - sum(frame_t) / len(frame_t)) if annual_t is not None else 0.0

    row, col = _cell(year, lat, lon)
    import numpy as np
    measured = (year.land[row, col] and year.observed_months
                and all(np.isfinite(series[:, row, col]).all() for series in year.observed_months.values()))
    if measured:
        offset = 0.
    clim = climatology(year)
    diurnal = float(clim["diurnal"][row, col])
    spread = [float(values[row, col]) for values in clim["spread"]]
    from .calendar import counted_day_note
    clock = DayClock(year)
    year_days = clock.year_days
    spans = month_spans(year_days, year.calendar)
    z = _expected_maximum_z(spans["days"])

    months = []
    for index in range(spans["count"]):
        start = index * spans["days"]
        t_sum = rain_sum = spread_sum = 0.0
        for k in range(SAMPLES_PER_MONTH):
            phase = clock.phase_for_day(start + (k + 0.5) * spans["days"] / SAMPLES_PER_MONTH)
            value = _month_value if flat is not None else _season_value
            if measured:
                t_sum += _blend_at(year, "temperature", phase, row, col)
                rain_sum += _blend_at(year, "precip_raw", phase, row, col) * (year.rain_mm_day or 0.) * year_days
            else:
                t_sum += value(frame_t, phase)
                rain_sum += value(rain_rate, phase)
            spread_sum += _season_value(spread, phase)
        mean_t = t_sum / SAMPLES_PER_MONTH + offset
        sigma = spread_sum / SAMPLES_PER_MONTH
        months.append({
            "index": index, "label": str(index + 1),
            "start_day": round(start + 1, 1), "days": round(spans["days"], 2),
            "temperature_c": mean_t, "high_c": mean_t + diurnal / 2.0,
            "low_c": mean_t - diurnal / 2.0,
            "warmest_day_c": mean_t + diurnal / 2.0 + z * sigma,
            "coldest_night_c": mean_t - diurnal / 2.0 - z * sigma,
            "_rain_rate": rain_sum / SAMPLES_PER_MONTH,
        })
    # The months' rain, scaled so the year adds up to the place's own total.
    raw_total = sum(m["_rain_rate"] * spans["days"] / year_days for m in months)
    annual_rain = point.get("precipitation_mm")
    scale = (float(annual_rain) / raw_total) if annual_rain is not None and raw_total > 0 else 1.0
    for month in months:
        month["rain_mm"] = month.pop("_rain_rate") * spans["days"] / year_days * scale
        month["snow_share"] = _snow_share(month["temperature_c"])
        month["dry"] = month["rain_mm"] < RAIN_PER_DEGREE_MM * month["temperature_c"]
        for key in ("temperature_c", "high_c", "low_c", "warmest_day_c", "coldest_night_c"):
            month[key] = round(month[key], 1)
        month["rain_mm"] = round(month["rain_mm"], 1)
        month["snow_share"] = round(month["snow_share"], 2)

    def pick(key, best):
        chosen = best(months, key=lambda m: m[key])
        return {"index": chosen["index"], "label": chosen["label"], "value": chosen[key]}

    heat_peak = clim["heatwave_peak_c"][row, col]
    hottest = (round(float(heat_peak) + offset, 1) if math.isfinite(float(heat_peak))
               else max(m["warmest_day_c"] for m in months))
    summary = {
        "temperature_c": round(sum(m["temperature_c"] for m in months) / len(months), 1),
        "rain_mm": round(sum(m["rain_mm"] for m in months), 0),
        "warmest_month": pick("temperature_c", max), "coldest_month": pick("temperature_c", min),
        "wettest_month": pick("rain_mm", max), "driest_month": pick("rain_mm", min),
        "hottest_day_c": hottest,
        "coldest_night_c": min(m["coldest_night_c"] for m in months),
        "dry_months": sum(1 for m in months if m["dry"]),
        "snow_months": sum(1 for m in months if m["snow_share"] >= 0.5),
    }
    note = Joined([
        spans["note"],
        Text("Monthly temperatures and rainfall come from Earth observations. Daily extremes are estimates.") if measured else
        Text("Months between the four solved seasons blend two real solved moments; "
             "the daily range, the warmest day and the coldest night are estimates from the "
             "seasons' spread, plausible and never records.") if flat is None else
        Text("The flat world's own twelve months, as its sun makes them; the daily range, "
             "the warmest day and the coldest night are estimates from the seasons' "
             "spread, plausible and never records."),
        *([counted] if (counted := counted_day_note(year.calendar)) else []),
    ], " ")
    out = {
        "schema_version": SCHEMA_VERSION, "available": True,
        "place": {"name": _place_name(world_dir, lat, lon, name), "lat": round(lat, 4),
                  "lon": round(lon, 4), "elevation_m": point.get("elevation_m"),
                  "land": bool(point.get("land")),
                  **({"disc": point["hub"]} if point.get("hub") else {})},
        "koppen": point.get("koppen"),
        "year_days": round(year_days, 2),
        "months": months, "year": summary,
        "month_count": spans["count"], "lunar_months": spans["lunar"],
        "source_revision": year.source_revision,
        "note": note,
    }
    out["i18n"] = messages(out, ("note",))
    return out


# ---------------------------------------------------------------------------
# Units
# ---------------------------------------------------------------------------

def _temperature(value: float, units: str) -> float:
    return value * 9.0 / 5.0 + 32.0 if units == "imperial" else value


def _rain(value: float, units: str) -> float:
    return value / 25.4 if units == "imperial" else value


def _units(units: Any) -> str:
    units = str(units or "metric").lower()
    if units not in UNITS:
        raise ValueError("Units are metric or imperial")
    return units


# ---------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------

def plain(words: Any) -> str:
    """Author text set as it is: a dollar sign would start matplotlib's maths."""
    return str(words).replace("$", r"\$")


def figure_bytes(figure, fmt: str, dpi: float = 200.0) -> bytes:
    """A matplotlib figure written as SVG (text kept as text), PNG or PDF."""
    import matplotlib
    buffer = io.BytesIO()
    with matplotlib.rc_context({"svg.fonttype": "none", "pdf.fonttype": 42}):
        figure.savefig(buffer, format=fmt, dpi=dpi, facecolor=figure.get_facecolor(),
                       metadata=({"Creator": "CartoVox"} if fmt in ("pdf", "svg") else None))
    return buffer.getvalue()


def new_figure(width_in: float, height_in: float):
    """A figure with no pyplot state, safe on a server thread."""
    import logging
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    logging.getLogger("matplotlib.font_manager").setLevel(logging.ERROR)
    figure = Figure(figsize=(width_in, height_in), facecolor=PAPER)
    FigureCanvasAgg(figure)
    return figure


def _rain_axis(mm: float) -> float:
    """Monthly rain on the chart's temperature scale: 20 mm a 10 degrees,
    compressed tenfold above 100 mm (Walter and Lieth's humid band)."""
    if mm <= HUMID_MM:
        return mm / RAIN_PER_DEGREE_MM
    return HUMID_MM / RAIN_PER_DEGREE_MM + (mm - HUMID_MM) / (RAIN_PER_DEGREE_MM * 10.0)


def _rain_from_axis(value: float) -> float:
    edge = HUMID_MM / RAIN_PER_DEGREE_MM
    if value <= edge:
        return value * RAIN_PER_DEGREE_MM
    return HUMID_MM + (value - edge) * RAIN_PER_DEGREE_MM * 10.0


def draw(chart: Mapping[str, Any], fmt: str = "svg", *, units: Any = "metric",
         language: str = "en", dpi: float = 200.0) -> bytes:
    """The climate chart as an SVG, PNG or PDF."""
    from matplotlib.ticker import FuncFormatter

    if not chart.get("available"):
        raise LookupError(str(chart.get("note") or "No climate chart for this place"))
    units = _units(units)
    months = chart["months"]
    count = len(months)
    x = list(range(count))
    temps = [m["temperature_c"] for m in months]
    highs = [m["high_c"] for m in months]
    lows = [m["low_c"] for m in months]
    rains = [_rain_axis(m["rain_mm"]) for m in months]

    figure = new_figure(6.4, 4.4)
    axes = figure.add_axes((0.11, 0.17, 0.78, 0.66))
    axes.set_facecolor(PAPER)
    # Rain as bars on the rain axis, the humid band above 100 mm darker.
    axes.bar(x, rains, width=0.7, color=RAIN_FILL, edgecolor=RAIN_INK, linewidth=0.6, zorder=1)
    edge = HUMID_MM / RAIN_PER_DEGREE_MM
    if max(rains) > edge:
        axes.axhline(edge, color=RAIN_INK, linewidth=0.5, linestyle=(0, (2, 2)), zorder=1)
    # The dry season: where the temperature line runs above the rain.
    axes.fill_between(x, rains, temps, where=[t > r for t, r in zip(temps, rains)],
                      interpolate=True, facecolor=DRY_INK, alpha=0.22, edgecolor=DRY_INK,
                      hatch="..", linewidth=0, zorder=2)
    axes.fill_between(x, lows, highs, color=TEMPERATURE_INK, alpha=0.14, linewidth=0, zorder=2)
    axes.plot(x, temps, color=TEMPERATURE_INK, linewidth=1.8, marker="o", markersize=3, zorder=3)
    low = min(0.0, min(lows) - 2.0)
    high = max(max(highs), max(rains)) + 3.0
    axes.set_ylim(low, high)
    axes.set_xlim(-0.6, count - 0.4)
    axes.set_xticks(x)
    axes.set_xticklabels([m["label"] for m in months], fontsize=7.5, color=INK)
    degree = "°F" if units == "imperial" else "°C"
    axes.yaxis.set_major_formatter(FuncFormatter(
        lambda value, _p: f"{_temperature(value, units):z.0f}{degree}"))
    axes.tick_params(axis="y", colors=TEMPERATURE_INK, labelsize=7.5)
    twin = axes.twinx()
    twin.set_ylim(low, high)
    rain_unit = "in" if units == "imperial" else "mm"

    def rain_label(value, _p):
        if value < 0:
            return ""
        amount = _rain(_rain_from_axis(value), units)
        return f"{amount:.1f} {rain_unit}" if units == "imperial" else f"{amount:.0f} {rain_unit}"
    twin.yaxis.set_major_formatter(FuncFormatter(rain_label))
    twin.tick_params(axis="y", colors=RAIN_INK, labelsize=7.5)
    for spine in list(axes.spines.values()) + list(twin.spines.values()):
        spine.set_color("#9a9a9a")
        spine.set_linewidth(0.6)
    axes.axhline(0, color="#9a9a9a", linewidth=0.5, zorder=0)
    axes.set_xlabel(say(Text("Month"), language), fontsize=8, color=INK)

    place = chart["place"]
    koppen = chart.get("koppen") or {}
    title = place["name"]
    if koppen.get("code"):
        title = f"{title} · {koppen['code']}"
    figure.text(0.11, 0.93, plain(title), fontsize=11, color=INK, weight="bold")
    summary = chart["year"]
    lines = [Text("{temperature} mean · {rain} a year · {dry} dry months",
                  temperature=f"{_temperature(summary['temperature_c'], units):z.1f}{degree}",
                  rain=(f"{_rain(summary['rain_mm'], units):.1f} in" if units == "imperial"
                        else f"{summary['rain_mm']:.0f} mm"),
                  dry=summary["dry_months"])]
    if koppen.get("name"):
        lines.insert(0, koppen["name"])
    figure.text(0.11, 0.875, plain("  ·  ".join(say(line, language) for line in lines)),
                fontsize=8, color="#555555")
    figure.text(0.11, 0.04, say(Text("Rain bars: 20 mm stand for 10 °C; dotted months are dry. "
                                     "Blended between four solved seasons; ranges estimated."),
                                language),
                fontsize=6.5, color="#666666")
    return figure_bytes(figure, fmt, dpi)


def table_csv(chart: Mapping[str, Any], *, units: Any = "metric") -> bytes:
    """The climate box as CSV, one row per month and a row for the year."""
    if not chart.get("available"):
        raise LookupError(str(chart.get("note") or "No climate chart for this place"))
    units = _units(units)
    degree = "F" if units == "imperial" else "C"
    depth = "in" if units == "imperial" else "mm"
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["month", "first day", f"mean {degree}", f"high {degree}", f"low {degree}",
                     f"warmest day {degree}", f"coldest night {degree}", f"rain {depth}",
                     "snow share", "dry"])
    for m in chart["months"]:
        writer.writerow([m["label"], m["start_day"],
                         *(f"{_temperature(m[key], units):.1f}" for key in
                           ("temperature_c", "high_c", "low_c", "warmest_day_c", "coldest_night_c")),
                         f"{_rain(m['rain_mm'], units):.1f}", m["snow_share"],
                         "yes" if m["dry"] else "no"])
    year = chart["year"]
    writer.writerow(["year", "", f"{_temperature(year['temperature_c'], units):.1f}", "", "",
                     f"{_temperature(year['hottest_day_c'], units):.1f}",
                     f"{_temperature(year['coldest_night_c'], units):.1f}",
                     f"{_rain(year['rain_mm'], units):.1f}", "", year["dry_months"]])
    return buffer.getvalue().encode("utf-8")
