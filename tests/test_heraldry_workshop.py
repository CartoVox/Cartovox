"""The optional armorial vocabulary, from validation through both exporters."""
import hashlib
import io
import json
import xml.etree.ElementTree as ET

import numpy as np
import pytest
from PIL import Image

from world import heraldry as h, heraldry_png, heraldry_workshop as workshop


def spec(**changes):
    return h.clean_spec({"version":2, "field":{"tinctures":["azure"]}, **changes})


def valid(s):
    assert s == h.clean_spec(s)
    assert h.blazon(s).endswith(".")
    assert len(h.blazons(s)) == 5
    svg = ET.fromstring(h.svg(s))
    assert svg.find(".//{*}clipPath") is not None
    for element in svg.findall(".//{*}path"):
        assert heraldry_png.subpaths(element.get("d"))
    return svg


def pixels(s):
    return np.asarray(Image.open(io.BytesIO(heraldry_png.png(s,100))))


def test_every_shield_and_charge_is_clipped_to_the_field_in_both_exports():
    choices = h.options()
    assert len(choices["shapes"]) >= 15
    for shape in choices["shapes"]:
        bare = pixels(spec(shape=shape))
        valid(spec(shape=shape))
        assert bare.shape == (120,100,4)
        assert bare[60,50,3] == 255 and not bare[0,0,3]
        decorated = pixels(spec(shape=shape,charge={"kind":"rose","arrangement":"semé","tincture":"argent"}))
        assert np.array_equal(bare[:,:,3], decorated[:,:,3])
    bare = pixels(spec())
    for kind in choices["charges"]:
        s = spec(charge={"kind":kind,"tincture":"or"})
        valid(s)
        drawn = pixels(s)
        assert np.array_equal(bare[:,:,3], drawn[:,:,3])
        assert np.count_nonzero(drawn[:,:,0]>150)>20, kind
        with pytest.raises(ValueError,match="tincture"):
            spec(charge={"kind":kind,"tincture":"vert"})


def test_all_lines_and_ordinaries_and_partitions():
    choices = h.options()
    assert len(choices["divisions"]) >= 30
    for division in choices["divisions"][1:]:
        inks = ["gules","or"]
        if division.startswith("tierced") or division == "per pall inverted":
            inks.append("azure")
        s = spec(field={"division":division,"line":"urdy","tinctures":inks},charge={"kind":"griffin"})
        valid(s)
        assert "urdy" in h.blazon(s) and "counterchanged" in h.blazon(s)
        drawn = pixels(s)
        assert np.count_nonzero(drawn[:,:,1]>110)>40, division
    for kind in choices["ordinaries"]:
        valid(spec(ordinary={"kind":kind,"line":"nebuly","tincture":"or"}))
        with pytest.raises(ValueError,match="tincture"):
            spec(ordinary={"kind":kind,"tincture":"sable"})
    for line in choices["lines"]:
        valid(spec(ordinary={"kind":"saltire","line":line,"tincture":"or"}))
        valid(spec(field={"division":"gyronny","count":12,"tinctures":["or","gules"],"line":line}))


def test_furs_and_all_arrangements_with_counterchange_and_proper():
    images = set()
    for fur in workshop.FURS:
        s = spec(field={"tinctures":[fur]})
        valid(s)
        images.add(pixels(s).tobytes())
        with pytest.raises(ValueError,match="tincture"):
            spec(field=s["field"],charge={"kind":"rose","tincture":fur})
    assert len(images) == len(workshop.FURS)
    for arrangement in h.options()["arrangements"]:
        s = spec(charge={"kind":"lion passant","tincture":"proper","arrangement":arrangement})
        valid(s)
        assert "proper" in h.blazon(s)
    assert h.blazon(spec(field={"division":"gyronny","count":6,"tinctures":["or","vert"]},
                         charge={"kind":"lion rampant","arrangement":"two in fess"})) == (
        "Gyronny of 6 or and vert, two lions rampant in fess counterchanged.")


def test_external_ornaments_text_is_escaped_and_exported():
    motto = 'Brüder & <script> "Róża"'
    for index,rank in enumerate(workshop.CORONETS):
        frame = {"helm":workshop.RANKS[index%4],"mantling":["azure","argent"],"crest":"eagle displayed",
                 "coronet":rank,"compartment":workshop.COMPARTMENTS[index%3],"left":"griffin",
                 "right":"unicorn","motto":motto,"crown":True}
        s = spec(ornaments=frame)
        root = valid(s)
        assert root.find(".//{*}text").text == motto and root.find(".//{*}script") is None
        assert all(word in h.blazon(s) for word in ("griffin", "unicorn", "eagle displayed", rank, motto))
        img = pixels(s)
        assert np.any(img[:20,:,3]) and np.any(img[-20:,:,3])
    for bad in ({"motto":"x"*81},{"left":"lamp"},{"mantling":["gules"]},{"helm":"random"},{"motto":"\x01"}):
        with pytest.raises(ValueError):
            spec(ornaments=bad)


def test_opt_in_generation_is_stable_and_variation_preserves_the_authors_words():
    digest = hashlib.sha256()
    for i in range(512):
        context = {"id":i,"colour":"#6465ef","culture_index":i,"geography":{"rivers":["A"]}}
        classic = h.design(i,context)
        for item in (classic,h._house_spec(i,str(i),{"spec":classic}),h._difference(classic)):
            digest.update(json.dumps([item,h.svg(item),h.blazon(item),h.blazons(item)],sort_keys=True).encode())
        expanded = h.design(i,context,expanded=True)
        assert h.clean_spec(expanded) == expanded == h.design(i,context,expanded=True)
        assert expanded["version"] == 2
        assert h.clean_spec(h._difference(expanded))
        assert h.blazon(expanded)
    assert digest.hexdigest() == "72f898c5295fd7deabf0bd9b0060408745008b1cf0e4a7a0b583252b5b31ddfa"
    original = spec(ornaments={"motto":"Keep me"},charge={"kind":"rose","tincture":"or"})
    variation = workshop.design(8,{},original)
    assert original != variation and original["ornaments"] == variation["ornaments"]


def test_localized_terms_and_workshop_preview_exports():
    from studio_routes.world_actions import post_arms_preview
    from world.ui_text import catalog
    o = h.options()
    for code in ("de","fr","es","pt","pl"):
        messages = catalog(code)
        for group in ("charges","shapes","ordinaries","divisions","groups","helms","coronets","compartments"):
            for key in o[group]:
                label = key[0].upper()+key[1:]
                assert label in messages or label+"|arms" in messages,(code,key)
    s = spec(charge={"kind":"lion passant","tincture":"or"})
    assert "Schreitender Löwe" in h.blazons(s)["de"]
    for action in ("random","variation"):
        result = post_arms_preview("w","",{"spec":s,"action":action},None)
        assert result.body["valid"] and result.body["spec"] != s
    result = post_arms_preview("w","",{"spec":s,"format":"png"},None)
    assert Image.open(io.BytesIO(result.body)).size == (800,960)


def test_small_ordinaries_preserve_two_rows_and_strewn_fur_uses_one_mask():
    from world.heraldry_render import placements
    for ordinary in ("canton","quarter","chief","billet","inescutcheon"):
        a,b,c,d = placements("heater",ordinary,"plain","four")
        assert max(a[1],b[1]) < min(c[1],d[1])
        assert max(a[0],c[0]) < min(b[0],d[0])
    s = spec(charge={"kind":"snowflake","arrangement":"semé","tincture":"ermine"})
    root = valid(s)
    assert len(root.findall(".//{*}clipPath")) == 2
    assert len(root.findall(".//{*}pattern")) == 1
    img = pixels(s)
    assert np.count_nonzero(img[:,:,0] > 180)>150


def test_blazon_distinguishes_strewn_field_from_strewn_ordinary_and_names_rank():
    charges = {"kind":"fleur-de-lis","arrangement":"semé","tincture":"or"}
    s = spec(charge=charges,ordinary={"kind":"pall","tincture":"argent"})
    assert h.blazon(s) == "Azure semé of fleurs-de-lis or, a pall argent."
    s = spec(charge={**charges,"tincture":"gules"},ordinary={"kind":"chief","tincture":"argent"},
             ornaments={"helm":"knight","crest":"eagle displayed","right":"unicorn"})
    assert h.blazon(s) == ("Azure, a chief argent semé of fleurs-de-lis gules. A knight’s helm, "
                           "for a crest on a torse an eagle displayed proper, to sinister a unicorn proper.")


def test_lone_beasts_fill_the_field_and_proper_has_a_sable_outline():
    for kind in ("lion rampant", "griffin", "rose", "eagle displayed"):
        s = spec(charge={"kind":kind,"tincture":"or"})
        rows, cols = np.where(pixels(s)[:,:,0] > 150)
        assert 63 <= np.ptp(cols) <= 74, kind
        assert abs((int(cols.min())+int(cols.max()))/2 - 50) <= 2
        if kind in ("lion rampant","griffin"):
            assert 75 <= np.ptp(rows) <= 88
    s = spec(field={"tinctures":["or"]},charge={"kind":"lion rampant","tincture":"proper"})
    assert np.count_nonzero(pixels(s)[10:98,18:82,0] < 130) > 80
    s["ornaments"] = {"left":"griffin", "right":"unicorn", "crest":"eagle displayed"}
    root = valid(s)
    assert len([e for e in root.findall(".//{*}path") if e.get("stroke") == h.TINCTURES["sable"]]) >= 4


def test_grouped_figures_keep_their_scale_on_pointed_and_notched_shields():
    from world.heraldry_render import field_figures
    for shape in h.options()["shapes"]:
        for arrangement in ("two","two in fess","three","four"):
            figures = field_figures(shape,"lion rampant",arrangement)
            assert min(x[2] for x in figures) > .30, (shape,arrangement)
