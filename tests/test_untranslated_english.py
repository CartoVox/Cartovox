"""Visible English in the scripts goes through the interface catalogue.

tools/untranslated_english.py reads web/*.js for words a reader sees or
hears that neither t('…') nor a data-i18n marker carries. The words that
were already there when the guard began sit in its baseline
(tests/fixtures/untranslated_english.tsv); a script may lose lines from it
as they are translated, never gain one.
"""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def scanner():
    spec = importlib.util.spec_from_file_location('untranslated_english', ROOT / 'tools/untranslated_english.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def found(source, keys=frozenset()):
    return [(kind, text) for _path, kind, text, _line in scanner().scan_source(source, keys=keys)]


def test_the_scan_names_english_written_straight_to_the_page():
    assert found("""
      node.textContent = 'Saved.';
      button.title = `Open ${name}`;
      field.setAttribute('aria-label', 'Search the map');
      if (!confirm('Delete this map?')) return;
      status(busy ? 'Working…' : 'Done');
      host.innerHTML = '<p>No worlds yet</p><button title="Close">×</button>';
      list.innerHTML = `<li>${count} worlds</li>`;
      announce('failed', 'Could not save the map');
      note.textContent = 'Saved, ' + 'and checked.';
    """) == [('textContent', 'Saved.'), ('title', 'Open'), ('aria-label', 'Search the map'),
             ('confirm', 'Delete this map?'), ('status', 'Working…'), ('status', 'Done'),
             ('html-text', 'No worlds yet'), ('html-attr', 'title=Close'), ('html-text', 'worlds'),
             ('announce', 'Could not save the map'), ('textContent', 'Saved, and checked.')]


def test_the_scan_leaves_catalogue_words_code_units_and_data_alone():
    assert found("""
      node.textContent = t('Saved.');
      node.textContent = t('{count} worlds', {count});
      node.textContent = `${t('Height')}: ${metres} m`;
      node.textContent = world.name;
      node.textContent = format(value, 'long');
      node.textContent = '—';
      node.textContent = `${size} km`;
      node.className = 'btn btn-ghost';
      if (mode === 'draft') node.title = t('Draft');
      host.innerHTML = `<p data-i18n="No worlds yet">No worlds yet</p>
        <button aria-label="Close" data-i18n-attrs="aria-label">×</button>
        <span data-i18n-ignore>Author words</span><code>seed = 7</code>
        <option ${selected ? 'selected' : ''}>${escape(t('Any'))}</option>`;
      const rows = names.map(name => `<li>${escape(name)}</li>`).join('');
      dialog({title: 'Start a new brief?'});
      announce('completed', 'Start a new brief?');
      setStatus(dirty ? 'unsaved' : 'saved');
      node.textContent = ui?.t?.('{count} worlds', {count}) ?? `${count} worlds`;
      node.textContent = ['mountains', 'hills'].includes(kind) ? t('Relief') : t('Ground');
      host.innerHTML = `<input${busy ? ' disabled' : ''}>`;
    """, keys=frozenset({'Start a new brief?'})) == []


def test_the_scan_reads_alts_status_variables_line_lists_and_label_tables():
    assert found("""
      image.alt = `Seed ${seed}, drawn with your settings`;
      message = 'Import history refreshed.';
      let message = '';
      notes.push('A theme with that id already existed.');
      problems.push({kind: 'tip', text: t('Fine')}, 'mistake');
      const labels = {manual: 'Manual pair', kept: 'Kept'};
      const ROW_KINDS = {wall: {label: 'Wall', cap: 'square'}};
    """, keys=frozenset({'Kept'})) == [('alt', 'Seed , drawn with your settings'),
                                       ('message=', 'Import history refreshed.'),
                                       ('notes.push', 'A theme with that id already existed.'),
                                       ('table labels', 'Manual pair')]


def test_a_page_paragraph_around_its_own_markup_is_one_message():
    page = scanner().scan_page(
        '<p data-i18n-html="Click a place for its {c1} or {c2}.">Click a place for its '
        '<strong data-i18n="Almanac">Almanac</strong> or <em>night sky</em>.</p>'
        '<p>Read the <strong data-i18n="Key">Key</strong> before you start.</p>')
    assert [(kind, text) for _path, kind, text, _line in page] == [
        ('html-text', 'night sky'), ('html-text', 'Read the'), ('html-text', 'before you start.')]


def test_no_script_gains_english_outside_the_catalogue():
    tool = scanner()
    now = tool.keyed(tool.scan_web())
    baseline = tool.read_baseline()
    added = sorted((now - baseline).elements())
    fixed = sorted((baseline - now).elements())
    assert not added, ('Visible English outside the interface catalogue: put it through t(\'…\') or '
                       'data-i18n and add it to tools/localisation/messages.tsv:\n'
                       + '\n'.join('\t'.join(row) for row in added[:60]))
    assert not fixed, ('These are translated now: run python3 tools/untranslated_english.py '
                       '--prune-baseline to drop them from the baseline:\n'
                       + '\n'.join('\t'.join(row) for row in fixed[:60]))


def test_the_scan_follows_local_helpers_and_errors():
    assert found("""
      function tile(label, value, detail = '') {
        return `<div><b>${escapeHtml(value)}</b><span>${escapeHtml(label)}</span></div>`;
      }
      const element = (tag, className, text) => {
        const node = doc.createElement(tag);
        if (text) node.textContent = text;
        return node;
      };
      function svg(tag, attrs, parent) {
        const node = doc.createElementNS(NS, tag);
        parent?.append(node);
        return node;
      }
      function choose(rows) {
        return rows.map(row => `<option>${escapeHtml(row.title)}</option>`).join('');
      }
      function hide(state, reason = '') { setStatus(state, reason); }
      function fail(message) { throw new Error(message); }
      const parts = [tile('words', num(o.words)), tile(t('pages'), num(o.pages))];
      host.append(element('p', 'note', 'Nothing yet.'), element('p', 'note', t('Saved.')));
      svg('rect', {x: 1}, host);
      host.innerHTML = choose([{id: 'steam', title: 'Steam railway'}, {id: 'road', title: t('Road')}]);
      hide('off');
      hide('failed', 'The map could not load.');
      if (!ok) fail('Open a saved world first.');
      throw new Error(`Use at most ${limit} districts.`);
      throw Error(t('Use recipe version 1.'));
    """) == [('tile()', 'words'), ('element()', 'Nothing yet.'), ('option title', 'Steam railway'),
             ('hide()', 'The map could not load.'), ('fail()', 'Open a saved world first.'),
             ('Error', 'Use at most districts.')]


def test_a_helper_that_names_its_message_is_said_by_the_catalogue():
    assert found("""
      const marked = (element, key) => {element.textContent = key; element.dataset.i18n = key; return element;};
      function group(title) {
        const summary = marked(document.createElement('summary'), title);
        panel.append(summary);
      }
      function named(node, english) {
        node.setAttribute('aria-label', english);
        node.setAttribute('data-i18n-attrs', 'aria-label');
      }
      function metrics(rows) {
        return `<dl>${rows.map(([name, value]) => `<dt>${escape(t(name))}</dt><dd>${escape(value)}</dd>`).join('')}</dl>`;
      }
      const option = (value, label, i18n = true) => `<option value="${value}"${i18n ? ` data-i18n="${esc(label)}"` : ''}>${esc(label)}</option>`;
      group('Layers and appearance');
      named(panel, 'View options');
      host.innerHTML = metrics([['Altitude', '3°']]) + option('km', 'Miles');
      params.append('exclude', names);
    """) == []


def test_the_scan_reads_words_made_for_showing_and_where_they_are_kept():
    # A function named for its words (…Text, …Summary) is read for what it
    # returns and the lines it pushes; a sink handed a variable reads what
    # the variable was declared as and added to; a record's label or hint
    # written as a template is no message; a plan's basis lines are words.
    assert found("""
      function calibrationText(spec) {
        if (spec.points.length === 2) return `${frame(spec)} controls: two points place it.`;
        return t('Fitted to {count} points.', {count: spec.points.length});
      }
      const globeSummary = plan => `A ${plan.diameter_mm} mm globe, solid.`;
      class Review {
        technicalText(review) {
          const lines = [];
          lines.push(`Bounds ${review.south}° to ${review.north}° latitude.`, review.scope);
          return lines.filter(Boolean);
        }
      }
      function applyText(cost) {
        return { label: `Apply ${cost} changes`, kind: 'peoples', note: t('Terrain stays.') };
      }
      const tip = !radius ? 'Too coarse for a county lens' : t('Already county scale');
      button.title = tip;
      let text = t('{count} hexes', {count});
      text += ' Zoom in for a smaller region.';
      summary.textContent = text;
      const command = { id: 'goto', group: 'Go to', label: `Go to ${lat}°N`, hint: 'Centre the map there' };
      basis.push(`a hill about ${height} m high`, note('valley sides rising from the river'));
    """) == [('calibrationText()', 'controls: two points place it.'), ('globeSummary()', 'A mm globe, solid.'),
             ('technicalText()', 'Bounds ° to ° latitude.'), ('applyText()', 'Apply changes'),
             ('template label', 'Apply changes'), ('title', 'Too coarse for a county lens'), ('textContent', 'Zoom in for a smaller region.'),
             ('template label', 'Go to °N'), ('basis.push', 'a hill about m high')]


def test_words_made_for_showing_through_the_catalogue_pass():
    assert found("""
      const kmText = km => km == null ? uiText('not checked') : `${km} km`;
      function referenceSummary(ref) {
        const c = ref.calibration, parts = [t('{percent}% opacity', {percent: ref.opacity})];
        if (!ref.visible) parts.push(t('hidden'));
        return parts.join(' · ');
      }
      function queueText(behind) {
        return { text: t('Waiting'), target: behind ? 'candidates' : 'library' };
      }
      const label = collapsed ? t('Show map key') : t('Hide map key');
      toggle.title = label;
      const command = { label: 'Create · Advanced settings', hint: 'Every simulation setting' };
      basis.push(note('ground rising from the shore'));
    """) == []


def test_the_scan_reads_string_keyed_attributes_and_tooltips():
    assert found("""
      const select = element('select', null, { 'aria-label': `Applies to for ${label}`, id });
      const nav = element('nav', null, { class: 'jump', 'aria-label': 'Categories' });
      const close = make('button', 'x', { 'aria-label': t('Close minimap'), 'data-tip': 'Close the minimap' });
      button.dataset.tip = 'Keep this seed';
      handle.setAttribute('data-tip', `Back to ${tool.label}.`);
    """, keys={'Close the minimap'}) == [
        ('attribute aria-label', 'Applies to for'), ('attribute aria-label', 'Categories'),
        ('dataset.tip', 'Keep this seed'), ('data-tip', 'Back to .')]


def test_tooltips_the_catalogue_says_and_attributes_it_marks_pass():
    # The tooltip layer (ui-hints.js) says a data-tip from the catalogue; an
    # object that lists data-i18n-attrs has its attributes said too.
    assert found("""
      button.dataset.tip = 'Keep this seed';
      handle.setAttribute('data-tip', 'Drag to move the divider');
      const node = make('button', 'hud', { 'aria-label': label, 'data-tip': 'Grid',
        'data-i18n': label, 'data-i18n-attrs': 'aria-label' });
      const box = make('div', 'hud', { 'aria-label': 'Minimap', 'data-i18n-attrs': 'aria-label' });
      chip.dataset.tip = t('Saved {name}', { name });
    """, keys={'Keep this seed', 'Drag to move the divider', 'Grid'}) == []


def test_tips_outside_the_assignment_forms_are_read_too():
    # A tip written into markup, a ${…} inside a markup tip, a dataset
    # options object and a tip handed over in a variable reach the tooltip
    # layer as written, so each needs a catalogue message.
    assert found("""
      host.innerHTML = `<span data-tip="Wall time of the build">${a}</span>`;
      host.innerHTML = `<span data-tip="Keep this seed">${a}</span>`;
      host.innerHTML = `<b data-tip="${escapeHtml('Share of the land')}">${b}</b><i data-tip="Open ${name}">x</i>`;
      const card = make('div', 'row', { dataset: { tip: 'Drag to sort' } });
      const reason = 'Build it first';
      button.dataset.tip = reason;
      host.innerHTML = `<span data-tip="${escapeHtml(t('Grid'))}">${c}</span>`;
    """, keys={'Keep this seed', 'Grid'}) == [
        ('html-attr', 'data-tip=Wall time of the build'), ('html-attr', 'data-tip=Open'),
        ('data-tip', 'Share of the land'), ('dataset.tip', 'Drag to sort'), ('dataset.tip', 'Build it first')]
    page = scanner().scan_page('<a data-tip="Print and fold">x</a><a data-tip="Keep this seed">y</a>',
                               keys={'Keep this seed'})
    assert [(kind, text) for _path, kind, text, _line in page] == [('html-attr', 'data-tip=Print and fold')]
