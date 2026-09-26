"""Executable contracts for the World map legend renderer."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run(script):
    module = (WEB / "map-legend.js").as_posix()
    source = textwrap.dedent(f"""
      const legendModule=require({json.dumps(module)});
      const classes=new Set(['hidden']);
      const target={{innerHTML:'',classList:{{
        add(...names){{names.forEach(name=>classes.add(name));}},
        remove(...names){{names.forEach(name=>classes.delete(name));}},
        contains(name){{return classes.has(name);}}
      }}}};
      const units={{kindForMetricUnit:unit=>unit==='km2'?'area-km2':null,
        unit:kind=>kind==='precipitation-mm'?'mm':'km²',
        convert:(_kind,value)=>Number(value),current:()=> 'metric'}};
      const filters=new Map();
      const base={{element:target,units,escapeHtml:value=>String(value),
        displayUnitNumber:(_kind,value,digits)=>Number(value).toLocaleString(
          undefined,{{maximumFractionDigits:digits}}),
        dynamicMapFilter:view=>filters.get(view.id),
        mapClassesAreCollapsed:()=>false}};
      {script}
    """)
    result = subprocess.run([NODE, "-e", source], capture_output=True,
                            text=True, timeout=60)
    if result.returncode:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_continuous_scale_preserves_logarithmic_low_end_and_units():
    result = _run("""
      const controller=legendModule.create(base);
      controller.render({id:'drainage',dynamic:{mode:'scalar',value_scale:{
        label:'Upstream area',unit:'km2',minimum:0.001,maximum:1000,
        gradient:['#111','#eee'],log:true}}});
      process.stdout.write(JSON.stringify({html:target.innerHTML,
        classes:[...classes].sort()}));
    """)
    assert "Scale" in result["html"]
    assert "Upstream area · logarithmic" in result["html"]
    assert "0.001" in result["html"]
    assert "1,000 km²" in result["html"]
    assert "linear-gradient(90deg, #111, #eee)" in result["html"]
    assert result["classes"] == ["is-interactive", "is-variant"]


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_variant_category_static_and_missing_legends_keep_distinct_contracts():
    result = _run("""
      const controller=legendModule.create(base);
      const variants={id:'resources',title:'Resources',dynamic:{mode:'variants',
        variants:[
          {key:'a',label:'Potential',minimum:0,maximum:1,gradient:['#000','#fff']},
          {key:'b',label:'Diversity',minimum:1,maximum:9,gradient:['#123','#abc']}
        ],parameters:[{key:'season',label:'Season',default:'annual',options:[
          {key:'annual',label:'Typical year'},{key:'spring',label:'Spring'}]}]}};
      filters.set('resources',{variant:'b',parameters:{season:'spring'}});
      controller.render(variants);
      const variantHtml=target.innerHTML;
      const categories={id:'biomes',title:'Biomes',dynamic:{mode:'categories',
        categories:[{key:'forest',label:'Forest',color:'#183'}],
        overlays:[{key:'rivers',label:'Rivers'}]}};
      filters.set('biomes',{selected:new Set(['forest']),expanded:false,
        overlays:{rivers:true}});controller.render(categories);
      const categoryHtml=target.innerHTML;
      controller.render({id:'precipitation'});const precipitation=target.innerHTML;
      controller.render({id:'unknown'});
      process.stdout.write(JSON.stringify({variantHtml,categoryHtml,
        precipitation,missingHtml:target.innerHTML,
        missingHidden:classes.has('hidden')}));
    """)
    assert 'data-map-variant="b"' in result["variantHtml"]
    assert 'data-map-parameter="season"' in result["variantHtml"]
    assert 'value="spring"' in result["variantHtml"]
    assert "Spring" in result["variantHtml"]
    assert "Diversity" in result["variantHtml"]
    assert 'data-map-class="forest"' in result["categoryHtml"]
    assert 'data-map-overlay="rivers"' in result["categoryHtml"]
    assert 'data-map-filter-action="collapse"' in result["categoryHtml"]
    assert result["precipitation"].count("--swatch:") == 15
    assert "10,005+ mm" in result["precipitation"]
    assert result["missingHtml"] == ""
    assert result["missingHidden"] is True


def test_module_loads_before_catalog_and_app_keeps_private_render_shims():
    index = (WEB / "index.html").read_text(encoding="utf-8")
    app = (WEB / "app.js").read_text(encoding="utf-8")
    source = (WEB / "map-legend.js").read_text(encoding="utf-8")
    assert index.index('src="map-legend.js"') < index.index(
        'src="map-catalog.js"')
    assert "const mapLegendDomain = window.AtlasMapLegend.create({" in app
    for name, method in (
        ("mapScaleDisplay", "scaleDisplay"),
        ("precipitationLegendEntries", "precipitationEntries"),
        ("renderMapLayerLegend", "render"),
    ):
        assert f"function {name}" in app
        assert f"mapLegendDomain.{method}" in app
    assert "addEventListener" not in source
    assert "MAP_LAYER_LEGENDS" in source
    assert "PRECIPITATION_LEGEND" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_grouped_parameter_is_a_picker_with_optgroups_and_its_own_note():
    result = _run("""
      const controller=legendModule.create(base);
      const view={id:'species_ranges',title:'Species & varieties',dynamic:{mode:'variants',
        variants:[{key:'suitability',label:'Habitat suitability',minimum:0,maximum:1,gradient:['#fff','#040']}],
        parameters:[{key:'species',label:'Species',default:'cattle',note:'General note',options:[
          {key:'coffee',label:'Coffee',group:'Crops',note:'Frost-free highlands',
           metrics:[{label:'Thrives on',value:1.2,unit:'% of land'}]},
          {key:'tea',label:'Tea',group:'Crops',metrics:[{label:'Thrives on',value:4,unit:'% of land'}]},
          {key:'cattle',label:'Cattle',group:'Livestock',metrics:[{label:'Thrives on',value:37,unit:'% of land'}]}]}]}};
      filters.set('species_ranges',{variant:'suitability',parameters:{species:'coffee'}});
      controller.render(view);
      process.stdout.write(JSON.stringify({html:target.innerHTML}));
    """)
    html = result["html"]
    assert html.count("<optgroup") == 2
    assert '<optgroup label="Crops">' in html and '<optgroup label="Livestock">' in html
    assert html.index("Coffee") < html.index("Livestock")
    assert "Frost-free highlands" in html, "the chosen species' own note"
