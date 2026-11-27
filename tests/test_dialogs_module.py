"""Shared author-input and confirmation dialog controller contracts."""

import json
import shutil
import subprocess
import textwrap
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"
NODE = shutil.which("node")


def _run_dialogs(script):
    module = (WEB / "dialogs.js").as_posix()
    source = textwrap.dedent(f"""
        const dialogs = require({json.dumps(module)});
        const result = (() => {{ {script} }})();
        Promise.resolve(result).then(value =>
          process.stdout.write(JSON.stringify(value)));
    """)
    result = subprocess.run(
        [NODE, "-e", source], capture_output=True, text=True, timeout=60,
    )
    if result.returncode != 0:
        raise AssertionError(result.stderr.strip() or "node failed")
    return json.loads(result.stdout)


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_dialog_lifecycle_focus_resolution_and_nested_modal_safety():
    result = _run_dialogs("""
        return (async () => {
          const changes = [];
          const document = {activeElement: null};
          class Control {
            constructor(id) {
              this.id = id; this.value = ''; this.attrs = {};
              this.handlers = {}; this.hidden = new Set(['hidden']);
              this.classList = {
                add: name => this.hidden.add(name),
                remove: name => this.hidden.delete(name),
                contains: name => this.hidden.has(name),
                toggle: (name, enabled) => enabled
                  ? this.hidden.add(name) : this.hidden.delete(name),
              };
            }
            addEventListener(type, handler) {
              (this.handlers[type] ||= []).push(handler);
              changes.push(['add', this.id, type]);
            }
            removeEventListener(type, handler) {
              changes.push(['remove', this.id, type]);
            }
            setAttribute(name, value) { this.attrs[name] = value; }
            removeAttribute(name) { delete this.attrs[name]; }
            getAttribute(name) { return this.attrs[name] ?? null; }
            focus() { document.activeElement = this; }
            setSelectionRange() {}
          }
          const controls = Object.fromEntries([
            'modal','form','eyebrow','title','description','value','textarea',
            'submit','cancel-one','cancel-two','return-focus','underlay',
          ].map(id => [id, new Control(id)]));
          controls.modal.querySelectorAll = () => [
            controls['cancel-one'], controls['cancel-two']];
          controls.underlay.attrs['aria-hidden'] = 'false';
          controls['return-focus'].closest = () => controls.underlay;
          document.activeElement = controls['return-focus'];
          document.addEventListener = (type, handler) => {
            (document.handlers ||= {})[type] = handler;
            changes.push(['add', 'document', type]);
          };
          document.removeEventListener = (type, handler) => {
            changes.push(['remove', 'document', type]);
          };
          const controller = dialogs.create({document, elements: {
            textInputModal: controls.modal,
            textInputEyebrow: controls.eyebrow,
            textInputForm: controls.form,
            textInputTitle: controls.title,
            textInputDescription: controls.description,
            textInputValue: controls.value,
            textInputTextarea: controls.textarea,
            textInputSubmit: controls.submit,
          }});
          const first = controller.init();
          const second = controller.init();
          const added = changes.slice();
          const confirmation = controller.confirm({
            title: 'Delete?', description: 'Recoverable for 30 days.',
            confirmLabel: 'Move to trash', eyebrow: 'Confirm deletion',
          });
          const nestedWhileOpen = {
            inert: controls.underlay.inert,
            ariaHidden: controls.underlay.attrs['aria-hidden'],
            focused: document.activeElement.id,
          };
          controls.form.handlers.submit[0]({preventDefault() {}});
          const confirmed = await confirmation;
          const afterConfirm = {
            inert: controls.underlay.inert,
            ariaHidden: controls.underlay.attrs['aria-hidden'],
            focused: document.activeElement.id,
          };
          const text = controller.text({
            title: 'Name it', initial: 'Ash Road', multiline: false,
          });
          controls['cancel-one'].handlers.click[0]();
          const cancelled = await text;
          controller.dispose();
          controller.dispose();
          return {
            same: first === controller && second === controller,
            lifecycle: ['init', 'render', 'dispose'].every(
              name => typeof controller[name] === 'function'),
            added,
            removed: changes.slice(added.length),
            nestedWhileOpen, afterConfirm, confirmed, cancelled,
          };
        })();
    """)
    assert result["same"] is True
    assert result["lifecycle"] is True
    assert len(result["added"]) == 6
    assert result["nestedWhileOpen"] == {
        "inert": True, "ariaHidden": "true", "focused": "submit",
    }
    assert result["afterConfirm"] == {
        "inert": False, "ariaHidden": "false", "focused": "return-focus",
    }
    assert result["confirmed"] is True
    assert result["cancelled"] is None
    assert result["removed"] == [
        ["remove", row[1], row[2]] for row in reversed(result["added"])
    ]


def test_app_commands_use_injected_controllers():
    from app_composition_probe import assert_app_commands
    assert_app_commands('shell', 'dialogsDomain', [
        ('requestConfirmation', 'confirm', [{'force': True, 'persist': False}]),
        ('requestTextInput', 'text', [{'force': True, 'persist': False}]),
    ])


def test_dialog_module_owns_escape_backdrop_cancel_and_boolean_resolution():
    source = (WEB / "dialogs.js").read_text(encoding="utf-8")
    assert "? (value === 'alternative' ? 'alternative' : value === true) : value" in source
    assert "event.target === elements.textInputModal" in source
    assert "event.key === 'Escape'" in source
    assert "[data-cancel-text-input]" in source
    assert "parentDialog.inert = true" in source


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_text_dialog_can_ask_a_second_question_and_hides_it_after():
    """Naming a place asks what the name means, in the same dialog."""
    result = _run_dialogs("""
        return (async () => {
          const make = id => ({ id, value: '', textContent: '', placeholder: '',
            hidden: new Set(['hidden']), attrs: {}, handlers: {},
            classList: null, addEventListener(type, fn) { this.handlers[type] = fn; },
            setAttribute(n, v) { this.attrs[n] = v; }, removeAttribute() {},
            getAttribute() { return null; }, focus() {}, setSelectionRange() {} });
          const controls = {};
          for (const id of ['modal','form','eyebrow','title','description','value',
                            'textarea','submit','second-label','second']) {
            const c = make(id);
            c.classList = { add: n => c.hidden.add(n), remove: n => c.hidden.delete(n),
              contains: n => c.hidden.has(n),
              toggle: (n, on) => on ? c.hidden.add(n) : c.hidden.delete(n) };
            controls[id] = c;
          }
          controls.modal.querySelectorAll = () => [];
          const document = { activeElement: null, addEventListener() {},
            removeEventListener() {},
            getElementById: id => ({ 'text-input-second-label': controls['second-label'],
                                     'text-input-second': controls.second })[id] || null };
          const controller = dialogs.create({ document, requestAnimationFrame: fn => fn(),
            elements: {
              textInputModal: controls.modal, textInputEyebrow: controls.eyebrow,
              textInputForm: controls.form, textInputTitle: controls.title,
              textInputDescription: controls.description, textInputValue: controls.value,
              textInputTextarea: controls.textarea, textInputSubmit: controls.submit } });
          controller.init();
          const asked = controller.text({ title: 'Name it', initial: 'Copper',
            second: { label: 'What it means (optional)', initial: 'red hill' } });
          const shown = { label: controls['second-label'].textContent,
                          value: controls.second.value,
                          hidden: controls.second.hidden.has('hidden') };
          controls.value.value = 'Emberfall';
          controls.second.value = 'ember + fall';
          controls.form.handlers.submit({ preventDefault() {} });
          const answer = await asked;
          const plain = controller.text({ title: 'Plain' });
          const plainHidden = controls.second.hidden.has('hidden');
          controls.value.value = 'Just this';
          controls.form.handlers.submit({ preventDefault() {} });
          return { shown, answer, plainHidden, plain: await plain };
        })();
    """)
    assert result["shown"] == {"label": "What it means (optional)",
                               "value": "red hill", "hidden": False}
    assert result["answer"] == {"value": "Emberfall", "second": "ember + fall"}
    assert result["plainHidden"] is True
    assert result["plain"] == "Just this"


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_text_dialog_offers_phrases_that_add_themselves_to_the_answer():
    """Describe a region listed thirteen phrases in a paragraph; they are chips."""
    result = _run_dialogs("""
        return (async () => {
          const make = id => ({ id, value: '', textContent: '', hidden: new Set(['hidden']),
            attrs: {}, handlers: {}, classList: null, children: [],
            addEventListener(type, fn) { this.handlers[type] = fn; },
            setAttribute(n, v) { this.attrs[n] = v; }, removeAttribute() {},
            getAttribute() { return null; }, focus() {}, setSelectionRange() {},
            appendChild(child) { this.children.push(child); },
            after(node) { placed.push(node); }, remove() { removed.push(this); } });
          const placed = [], removed = [];
          const controls = {};
          for (const id of ['modal','form','eyebrow','title','description','value',
                            'textarea','submit']) {
            const c = make(id);
            c.classList = { add: n => c.hidden.add(n), remove: n => c.hidden.delete(n),
              contains: n => c.hidden.has(n),
              toggle: (n, on) => on ? c.hidden.add(n) : c.hidden.delete(n) };
            controls[id] = c;
          }
          controls.modal.querySelectorAll = () => [];
          const document = { activeElement: null, addEventListener() {},
            removeEventListener() {}, getElementById: () => null,
            createElement: tag => make(tag) };
          const controller = dialogs.create({ document, requestAnimationFrame: fn => fn(),
            elements: {
              textInputModal: controls.modal, textInputEyebrow: controls.eyebrow,
              textInputForm: controls.form, textInputTitle: controls.title,
              textInputDescription: controls.description, textInputValue: controls.value,
              textInputTextarea: controls.textarea, textInputSubmit: controls.submit } });
          controller.init();
          const asked = controller.text({ title: 'What is here?', multiline: true,
            suggestions: [{ phrase: 'hills', hint: 'Adds modest relief.' }, 'a desert'] });
          const row = placed[0];
          const chips = row.children.map(chip => [chip.textContent, chip.title || '']);
          row.children[0].handlers.click();
          row.children[1].handlers.click();
          const value = controls.textarea.value;
          controls.form.handlers.submit({ preventDefault() {} });
          return { chips, value, answer: await asked, cleared: removed.includes(row) };
        })();
    """)
    assert result["chips"] == [["hills", "Adds modest relief."], ["a desert", ""]]
    assert result["value"] == "hills, a desert"
    assert result["answer"] == "hills, a desert"
    assert result["cleared"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_confirmation_can_offer_a_second_way_to_go_ahead():
    """The rebuild review's "Rebuild the whole world instead" (web/editor.js)."""
    result = _run_dialogs("""
        return (async () => {
          const make = id => ({ id, value: '', textContent: '', placeholder: '',
            hidden: new Set(['hidden']), attrs: {}, handlers: {},
            classList: null, addEventListener(type, fn) { this.handlers[type] = fn; },
            setAttribute(n, v) { this.attrs[n] = v; }, removeAttribute() {},
            getAttribute() { return null; }, focus() {}, setSelectionRange() {} });
          const controls = {};
          for (const id of ['modal','form','eyebrow','title','description','value',
                            'textarea','submit','alternative']) {
            const c = make(id);
            c.classList = { add: n => c.hidden.add(n), remove: n => c.hidden.delete(n),
              contains: n => c.hidden.has(n),
              toggle: (n, on) => on ? c.hidden.add(n) : c.hidden.delete(n) };
            controls[id] = c;
          }
          controls.modal.querySelectorAll = () => [];
          const document = { activeElement: null, addEventListener() {},
            removeEventListener() {},
            getElementById: id => ({ 'text-input-alternative': controls.alternative })[id] || null };
          const controller = dialogs.create({ document, requestAnimationFrame: fn => fn(),
            elements: {
              textInputModal: controls.modal, textInputEyebrow: controls.eyebrow,
              textInputForm: controls.form, textInputTitle: controls.title,
              textInputDescription: controls.description, textInputValue: controls.value,
              textInputTextarea: controls.textarea, textInputSubmit: controls.submit } });
          controller.init();
          const offered = controller.confirm({ title: 'Rebuild?',
            alternativeLabel: 'Rebuild the whole world instead' });
          const shown = { label: controls.alternative.textContent,
                          hidden: controls.alternative.hidden.has('hidden') };
          controls.alternative.handlers.click();
          const alternative = await offered;
          const hiddenAfter = controls.alternative.hidden.has('hidden');
          const plain = controller.confirm({ title: 'Rebuild?' });
          const plainHidden = controls.alternative.hidden.has('hidden');
          controls.form.handlers.submit({ preventDefault() {} });
          return { shown, alternative, hiddenAfter, plainHidden, plain: await plain };
        })();
    """)
    assert result["shown"] == {"label": "Rebuild the whole world instead", "hidden": False}
    assert result["alternative"] == "alternative"
    assert result["hiddenAfter"] is True
    assert result["plainHidden"] is True
    assert result["plain"] is True


@pytest.mark.skipif(not NODE, reason="node is required to exercise browser modules")
def test_a_confirmation_carries_its_callers_content_and_drops_it_on_close():
    """The rebuild review's facts and folded details (web/editor.js)."""
    result = _run_dialogs("""
        return (async () => {
          const make = id => ({ id, value: '', textContent: '', placeholder: '',
            hidden: new Set(['hidden']), attrs: {}, handlers: {},
            classList: null, addEventListener(type, fn) { this.handlers[type] = fn; },
            setAttribute(n, v) { this.attrs[n] = v; }, removeAttribute() {},
            getAttribute() { return null; }, focus() {}, setSelectionRange() {} });
          const controls = {};
          for (const id of ['modal','form','eyebrow','title','description','value',
                            'textarea','submit']) {
            const c = make(id);
            c.classList = { add: n => c.hidden.add(n), remove: n => c.hidden.delete(n),
              contains: n => c.hidden.has(n),
              toggle: (n, on) => on ? c.hidden.add(n) : c.hidden.delete(n) };
            controls[id] = c;
          }
          const placed = [];
          controls.description.after = node => placed.push(node);
          const content = { removed: false, remove() { this.removed = true; } };
          controls.modal.querySelectorAll = () => [];
          const document = { activeElement: null, addEventListener() {},
            removeEventListener() {}, getElementById: () => null };
          const controller = dialogs.create({ document, requestAnimationFrame: fn => fn(),
            elements: {
              textInputModal: controls.modal, textInputEyebrow: controls.eyebrow,
              textInputForm: controls.form, textInputTitle: controls.title,
              textInputDescription: controls.description, textInputValue: controls.value,
              textInputTextarea: controls.textarea, textInputSubmit: controls.submit } });
          controller.init();
          const asked = controller.confirm({ title: 'Rebuild?', description: 'Lead.', content });
          const shown = placed[0] === content && !content.removed;
          controls.form.handlers.submit({ preventDefault() {} });
          const answer = await asked;
          const plain = controller.confirm({ title: 'Again?' });
          const placedAgain = placed.length;
          controls.form.handlers.submit({ preventDefault() {} });
          await plain;
          return { shown, answer, removed: content.removed, placedAgain };
        })();
    """)
    assert result == {"shown": True, "answer": True, "removed": True, "placedAgain": 1}
