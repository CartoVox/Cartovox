"""Small shared browser operations; assertions stay in the owning journeys."""
import json
import shutil
from pathlib import Path
import time


def manuscript_command(page, body, *, world_id='world_professionalization'):
    return page.evaluate('''async ({url, body}) => {
      const response = await fetch(url, {method:'PATCH',
        headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
      const value = await response.json();
      if (!response.ok) throw new Error(value.error);
      return value;
    }''', {'url': f'/api/worlds/{world_id}/manuscript', 'body': body})


def wait_for_saved(predicate, what, timeout=300):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if predicate():
                return
        except (OSError, ValueError, KeyError):
            pass  # A publisher may not have completed its atomic write yet.
        time.sleep(0.5)
    raise AssertionError(f'{what} did not happen in {timeout} s')


def whole_search(atlas_page, answer, endpoint='/api/search'):
    """Read the whole result, rather than one incremental poll's changes."""
    page = atlas_page.page
    token = page.locator('meta[name="atlas-session-token"]').get_attribute('content')
    response = page.request.post(atlas_page.server.url.rstrip('/') + endpoint,
        headers={'X-Atlas-Session': token}, data={'job_id': answer['job_id']})
    assert response.ok, response.text()
    return response.json()


def open_manuscript_panel(page, tab):
    side = page.locator('#manuscript-side')
    if side.evaluate("el => el.classList.contains('hidden')"):
        page.locator('#write-panel-toggle').click()
        side.wait_for(state='visible')
    page.locator(f'#manuscript-side-tabs [data-side-tab="{tab}"]').click()
    return page


def open_more_menu(page):
    """Reach a writing tool: the rarer marks live in the strip's Format menu."""
    if page.locator("#write-more").count():
        page.evaluate("document.getElementById('write-more').open = true")
    return page


def open_chapter_menu(page):
    """Reach a chapter action: they live in the strip's Chapter menu."""
    menu = page.locator("#write-chapter-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-chapter-menu').open = true")
    return page


def open_book_menu(page):
    """Reach a book-level control: they live in the strip's Book tools menu."""
    menu = page.locator("#write-book-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-book-menu').open = true")
    return page


def open_manage_books(page):
    """Reach New book, Import book, Import Scrivener, Rename or Trash book.

    With a book open they live in the column's Book group, behind Manage;
    with no book they already stand open, and opening it again is harmless.
    """
    menu = page.locator("#write-rail-book-menu")
    if menu.count():
        page.evaluate("document.getElementById('write-rail-book-menu').open = true")
    return page


def _submit_text(page, label: str, value: str) -> None:
    modal = page.locator("#text-input-modal")
    modal.wait_for(state="visible")
    field = modal.locator("#text-input-value")
    field.fill(value)
    modal.get_by_role("button", name=label, exact=True).click()
    modal.wait_for(state="hidden")


def _remove_manuscript_fixture(atlas_page, book: str, import_name: str = "") -> None:
    """Keep the shared disposable world identical across viewport runs."""
    novels = atlas_page.server.world_dir / "codex" / "novels"
    shutil.rmtree(novels / book, ignore_errors=True)
    trash = novels / ".trash"
    if trash.is_dir():
        for item in trash.iterdir():
            meta_path = item / "trash.json"
            try:
                meta = json.loads(meta_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if meta.get("book") == book:
                shutil.rmtree(item, ignore_errors=True)
    if not import_name:
        return
    stem = Path(import_name).stem
    for path in (
        atlas_page.server.world_dir / "codex" / "Author imports" / f"{stem}.md",
        atlas_page.server.world_dir / "writing_imports" / "originals" / import_name,
    ):
        try:
            path.unlink()
        except FileNotFoundError:
            pass
    manifest_path = atlas_page.server.world_dir / "writing_imports" / "manifest.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return
    manifest["imports"] = [row for row in manifest.get("imports", [])
                           if row.get("original_name") != import_name]
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
