"""Real pointer activation survives categorical map redraws."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_class_labels_survive_redraw_during_click_and_rapid_filters(playwright_browser):
    page = playwright_browser.new_page()
    try:
        page.set_content('<div id="legend"></div><img id="map">')
        for name in ('map-key-view.js', 'map-legend.js', 'map-catalog.js'):
            page.add_script_tag(path=str(ROOT / 'web' / name))
        page.evaluate("""() => {
          const view={id:'biomes',title:'Biomes',dynamic:{mode:'categories',
            endpoint:'/map',categories:['a','b','c'].map(key=>({key,label:key,color:'#123'}))}};
          const state={activeWorldId:'w',activeLayer:'biomes',mapCatalog:[view],
            dynamicMapFilters:{},mapClassesCollapsed:null};
          const legend=document.getElementById('legend');
          let renderer;
          const controller=AtlasMapCatalog.create({state,document,window,URL,
            origin:'http://localhost',storage:{getItem:()=>null,setItem:()=>{}},
            elements:{mapLayerLegend:legend,activeMapImg:document.getElementById('map')},
            renderMapLayerLegend:v=>renderer.render(v)});
          renderer=AtlasMapLegend.create({element:legend,
            dynamicMapFilter:controller.dynamicMapFilter,
            mapClassesAreCollapsed:()=>false});
          controller.init();renderer.render(view);
          window.redraw=()=>renderer.render(view);
          window.originalInput=legend.querySelector('[data-map-class="a"]');
        }""")
        label = page.locator('label').filter(has=page.locator('[data-map-class="a"]'))
        box = label.bounding_box()
        page.mouse.move(box['x'] + box['width'] - 2, box['y'] + box['height'] / 2)
        page.mouse.down()
        page.evaluate('redraw()')
        page.mouse.up()
        assert page.evaluate('originalInput === document.querySelector(\'[data-map-class="a"]\')')
        assert not page.locator('[data-map-class="a"]').is_checked()
        assert 'include=b%2Cc' in page.locator('#map').get_attribute('src')
        page.locator('[data-map-class="b"]').click()
        assert 'include=c' in page.locator('#map').get_attribute('src')
        page.locator('[data-map-class="c"]').click()
        assert 'include=_none' in page.locator('#map').get_attribute('src')
        page.locator('[data-map-class="a"]').click()
        page.evaluate("""() => {
          document.getElementById('map').dispatchEvent(new Event('load'));
          redraw();
        }""")
        assert 'include=a' in page.locator('#map').get_attribute('src')
        assert page.locator('[data-map-class-count]').inner_text() == '1 of 3 selected'
    finally:
        page.close()
