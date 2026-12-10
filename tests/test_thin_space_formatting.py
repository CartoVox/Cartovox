"""Display grouping preserves precision, locales and raw identity/data paths."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]
NODE = shutil.which('node')
pytestmark = pytest.mark.skipif(not NODE, reason='node is required')


def _run(script):
    result = subprocess.run([NODE, '-e', "const f=require('./web/formatting.js');const u=require('./web/units.js');" + script],
        cwd=ROOT, capture_output=True, text=True, check=True)
    return json.loads(result.stdout)


def test_the_group_separator_is_drawn_by_every_bundled_interface_face():
    # A separator missing from a face comes from a fallback font, and in a
    # DM Mono column that breaks the fixed width the figures line up on.
    from fontTools.ttLib import TTFont
    separator = _run("console.log(JSON.stringify(f.number(1234,{},'en-US')))")[1]
    fonts = sorted((ROOT / 'web/vendor/fonts').glob('*.ttf'))
    faces = [path for path in fonts if path.name.split('-')[0] in ('Archivo', 'DMMono', 'Newsreader')]
    assert len(faces) >= 5
    for path in faces:
        font = TTFont(str(path))
        assert ord(separator) in font.getBestCmap(), path.name
        if path.name.startswith('DMMono'):
            widths, cmap = font['hmtx'].metrics, font.getBestCmap()
            assert widths[cmap[ord(separator)]][0] == widths[cmap[ord('0')]][0]


def test_display_groups_only_numbers_without_touching_identity_strings_or_precision():
    result = _run("""
      const data={seed:123456789,population:1234567,area:12345.6789,elevation:-12345.625};
      const before=JSON.stringify(data);
      console.log(JSON.stringify({
        population:f.number(data.population,{},'en-US'),
        area:f.fixed(data.area,3,' km²'),negative:f.rounded(data.elevation,2,' m'),
        four:f.number(1000,{},'en-US'),small:f.number(999,{},'en-US'),
        zero:f.fixed(12345,2),trimmed:f.rounded(12345,2),
        signedZero:f.fixed(-.004,2),roundedZero:f.rounded(-.04,1,' m'),numberZero:f.number(-.004,{maximumFractionDigits:2},'en-US'),stillNegative:f.fixed(-.006,2),scientific:f.fixed(1e21,2),
        raw:[f.value(data.seed),f.value('r00012345'),f.value('12345 prose'),f.value('1.2e+24')],
        missing:[null,undefined,'',NaN,Infinity,'unknown',true,{},'   '].map(v=>f.number(v)),
        unchanged:JSON.stringify(data)===before,
      }));
    """)
    assert result == {
        'population':'1\u00a0234\u00a0567', 'area':'12\u00a0345.679 km²',
        'negative':'-12\u00a0345.63 m', 'four':'1\u00a0000', 'small':'999',
        'zero':'12\u00a0345.00', 'trimmed':'12\u00a0345', 'signedZero':'0.00',
        'roundedZero':'0 m', 'numberZero':'0', 'stillNegative':'-0.01', 'scientific':'1e+21', 'raw':['123456789','r00012345','12345 prose','1.2e+24'],
        'missing':['—']*9, 'unchanged':True,
    }


def test_locale_decimal_marks_and_signs_are_not_misread_as_grouping():
    result = _run("""
      const options={minimumFractionDigits:2,maximumFractionDigits:2};
      console.log(JSON.stringify({
        en:f.number(-12345.5,options,'en-US'),de:f.number(-12345.5,options,'de-DE'),
        fr:f.number(-12345.5,options,'fr-FR'),pl:f.number(-12345.5,options,'pl-PL'),
        polishFour:f.number(1000,{},'pl-PL'),
        ungrouped:f.number(12345.5,{...options,useGrouping:false},'de-DE'),
        exponent:f.number(1234500,{notation:'scientific',maximumFractionDigits:2},'de-DE'),
        tiny:f.number(.000125,{maximumFractionDigits:6},'en-US'),
      }));
    """)
    assert result == {'en':'-12\u00a0345.50','de':'-12\u00a0345,50','fr':'-12\u00a0345,50',
        'pl':'-12\u00a0345,50','polishFour':'1\u00a0000','ungrouped':'12345,50','exponent':'1,23E6','tiny':'0.000125'}


def test_unit_conversion_ranges_and_missing_data_keep_numeric_contract():
    result = _run("""
      const inputs=[12345.625,-12345.625];const before=JSON.stringify(inputs);
      console.log(JSON.stringify({metric:u.range('length-m',inputs,{digits:2,fixed:true}),
        imperial:u.format('length-m',12345.625,{system:'imperial',digits:2,fixed:true}),
        localized:u.format('area-km2',12345.625,{locale:'de-DE',digits:2,fixed:true}),
        plain:u.number('length-m',12345.625,{grouping:false,digits:2,fixed:true}),
        signed:u.format('length-m',12345.625,{digits:2,fixed:true,sign:true}),
        missing:u.range('length-m',[null,12345]),converted:u.convert('length-m',12345.625,'imperial'),
        unchanged:JSON.stringify(inputs)===before}));
    """)
    assert result['metric'] == '12\u00a0345.63–-12\u00a0345.63 m'
    assert result['imperial'] == '40\u00a0504.02 ft'
    assert result['localized'] == '12\u00a0345,63 km²'
    assert result['plain'] == '12345.63'
    assert result['signed'] == '+12\u00a0345.63 m'
    assert result['missing'] == '—'
    assert result['converted'] == pytest.approx(40504.019028871385)
    assert result['unchanged']


def test_application_unknown_metric_unit_uses_same_policy_and_missing_semantics():
    result = _run("""
      global.window={AtlasUnits:u};
      const app=require('./web/app-formatting.js').create({Formatting:f});
      console.log(JSON.stringify({unknown:app.displayMetricUnit(12345.625,'hPa',2,{sign:true,locale:'de-DE'}),
        missing:app.displayMetricUnit(null,'hPa'),rawSeed:app.num(123456789),
        rounded:app.rounded(12345.6,1),unit:app.displayUnit('length-m',-12345.625,2)}));
    """)
    assert result == {'unknown':'+12\u00a0345,63 hPa','missing':'—','rawSeed':'123456789',
        'rounded':'12\u00a0345.6','unit':'-12\u00a0345.63 m'}


def test_units_browser_loading_before_formatting_resolves_at_call_boundary():
    result = _run("""
      const fs=require('fs'),vm=require('vm');const context={Intl};vm.createContext(context);
      vm.runInContext(fs.readFileSync('./web/units.js','utf8'),context);
      vm.runInContext(fs.readFileSync('./web/formatting.js','utf8'),context);
      console.log(JSON.stringify(context.AtlasUnits.format('length-m',12345,{digits:0})));
    """)
    assert result == '12\u00a0345 m'


def test_lands_measurements_keep_missing_distinct_and_units_do_not_format_bad_types():
    result = _run("""
      const lands=require('./web/lands-browser.js').create();
      console.log(JSON.stringify({lands:lands.formatNumber(12345.625,2),
        missing:[null,'',true,{},'12345 prose','   '].map(v=>lands.formatNumber(v)),
        units:[true,{},'   ','12345 prose'].map(v=>u.format('length-m',v)),
        fixed:[null,'',true,{},'   ','unknown'].map(v=>f.fixed(v,2)),
        rounded:[null,'',true,{},'   ','unknown'].map(v=>f.rounded(v,2))}));
    """)
    assert result == {'lands':'12\u00a0345.63','missing':[None]*6,'units':['—']*4,
        'fixed':['—']*6,'rounded':['—']*6}


def test_paper_is_letter_only_where_the_interface_region_is_the_us():
    # The atlas's paper and a new book's page both start from this.
    sizes = _run("console.log(JSON.stringify(['en-US','en-GB','en','de-DE','fr-CA','es-MX']"
                 ".map(locale => f.paperSize(locale))))")
    assert sizes == ['letter', 'a4', 'a4', 'a4', 'a4', 'a4']


def test_figures_take_the_interface_languages_decimal_mark_and_english_is_unchanged():
    # A German reader writes 13,3 km; the groups stay the house no-break
    # space in every language. English is what it always was.
    result = _run("""
      globalThis.AtlasFormatting=f;
      const shown={};
      for (const lang of ['en','de','fr','es','pt','pl']) {
        globalThis.__atlasInterfaceLanguage={language:()=>lang};
        shown[lang]=[f.number(141.19,{maximumFractionDigits:2}),f.fixed(13.3,1,' km'),f.rounded(12345.5,1),
          f.fixed(-.004,2),f.rounded(-.04,1,' m'),f.localeString(2000),
          f.localeString(-0.3,{maximumFractionDigits:0,signDisplay:'negative'}),
          u.format('distance-km',2000),u.format('temperature-delta-c',-.2,{sign:true,digits:0}),f.bytes(2.5e9)];
      }
      console.log(JSON.stringify(shown));
    """)
    assert result['en'] == ['141.19', '13.3 km', '12\u00a0345.5', '0.00', '0 m', '2,000', '0',
                            '2\u00a0000 km', '0 °C', '2.5 GB']
    for language in ('de', 'fr', 'es', 'pt', 'pl'):
        assert result[language] == ['141,19', '13,3 km', '12\u00a0345,5', '0,00', '0 m', '2\u00a0000', '0',
                                    '2\u00a0000 km', '0 °C', '2,5 GB'], language


def test_a_figure_the_server_sent_is_written_in_the_readers_figures():
    result = _run("""
      globalThis.AtlasFormatting=f;
      const il=require('./web/interface-language.js');
      const figure={number:12345.7,digits:1,grouping:true,text:'12,345.7'};
      const shown={};
      for (const lang of ['en','de','fr']) {
        globalThis.__atlasInterfaceLanguage={language:()=>lang,t:(key,values)=>il.message({},key,values)};
        shown[lang]=[il.say(figure),il.say({key:'{distance} km away',values:{distance:figure}}),
          il.say(0.25),il.say(1200)];
      }
      delete globalThis.__atlasInterfaceLanguage;
      shown.none=[il.say(figure),il.say(0.25)];
      console.log(JSON.stringify(shown));
    """)
    assert result['en'] == ['12,345.7', '12,345.7 km away', '0.25', '1200']
    assert result['de'] == result['fr'] == ['12\u00a0345,7', '12\u00a0345,7 km away', '0,25', '1200']
    assert result['none'] == ['12,345.7', '0.25']


def test_fit_memory_text_states_the_grid_cells_equator_size_and_peak():
    result = _run("""
      const t=(key,values={})=>String(key).replace(/\\{(\\w+)\\}/g,
        (match,name)=>name in values?String(values[name]):match);
      console.log(JSON.stringify({
        chosen:f.fitMemoryText({width:2880,height:1440,cells:4147200,
          cell_km:13.8,estimate_bytes:19890000000,budget_bytes:32000000000},t),
        coarsest:f.fitMemoryText({width:360,height:180,cells:64800,
          cell_km:55.6,estimate_bytes:1660000000,budget_bytes:1000000000,
          too_small:true},t),
      }));
    """)
    assert result['chosen'].startswith('Fit to my memory: 2880 × 1440')
    assert '4\u00a0147\u00a0200 cells' in result['chosen']
    assert '13.8 km at the equator' in result['chosen']
    assert 'about 19.9 GB at peak' in result['chosen']
    assert 'even the coarsest 360 × 180' in result['coarsest']
    assert 'about 1.7 GB' in result['coarsest']
    assert 'your 1.0 GB budget is too small' in result['coarsest']
