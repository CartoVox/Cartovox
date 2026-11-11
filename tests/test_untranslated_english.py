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
