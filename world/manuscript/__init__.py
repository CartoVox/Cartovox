"""Books and chapters written inside CartoVox.

A manuscript is author content: Markdown files under ``codex/novels/`` in the
world folder, one folder per book and one file per chapter. The vault, the
writing interchange, the storage manager and project backups already treat
``codex/`` as author-owned, so nothing here needs a new format. Nothing here
reads or writes any world field; a chapter save must leave every other file
in the world folder byte-identical.

Saving is the trust boundary. Every write goes through a temporary file and
``os.replace``; the previous text is copied into a bounded per-chapter
history before the replace; a save may carry the version it was based on and
is refused with the current text when that version is stale; and deletes
move into a trash folder rather than removing anything.
"""

from __future__ import annotations

from . import base, books, characters, export, figures, links, metrics, scene_context, scene_map, scenes, storage
from .base import (
    DEFAULT_STATUS,
    DOCX_FIGURE_MAX_PX,
    DOCX_FONTS,
    EXPORT_DIR,
    EXPORT_FORMATS,
    FIGURE_RE,
    HISTORY_DIR,
    HISTORY_KEEP,
    MANIFEST_NAME,
    MAX_CHAPTER_BATCH,
    MAX_CHAPTER_BYTES,
    MAX_DETAIL_CHARS,
    MAX_LABELS,
    MAX_LABEL_CHARS,
    MAX_NOTES_CHARS,
    MAX_SYNOPSIS_CHARS,
    MAX_TARGET_WORDS,
    MAX_TITLE_CHARS,
    ManuscriptConflict,
    ManuscriptError,
    ManuscriptNotFound,
    NOVELS_DIR,
    PAGE_MARGINS_TWIPS,
    PAGE_SIZES_TWIPS,
    SCHEMA_VERSION,
    STATUSES,
    STYLE_CHOICES,
    STYLE_DEFAULTS,
    TRASH_DIR,
    TRASH_META,
    W_NS,
    _UNSAFE_RE,
    _WORD_RE,
)
from .figures import (
    figure_options,
    is_figure_path,
    list_figures,
)
from .metrics import (
    count_words,
)
from .storage import (
    _atomic_write_text,
    _book_dir,
    _book_summary,
    _chapter_path,
    _chapter_summary,
    _clean_detail,
    _find_chapter,
    _history_key,
    _inside,
    _load_manifest,
    _move_to_trash,
    _normalise_chapter,
    _normalise_labels,
    _novels_root,
    _read_text,
    _record_history,
    _save_manifest,
    _stamp,
    _trash_folder,
    _version,
    _write_trash_meta,
    clean_title,
    list_manuscript_trash,
    normalise_style,
)
from .books import (
    list_book_text,
    replace_in_book,
    search_pattern,
    name_snapshot,
    set_annotation,
    reply_to_annotation,
    set_goal,
    log_words,
    set_scene_details,
    move_scene,
    save_report,
    REPORT_DIR,
    SHOWCASE_FILE,
    book_showcase,
    create_book,
    create_chapter,
    create_chapters,
    delete_book,
    delete_chapter,
    duplicate_chapter,
    list_manuscript,
    purge_trash,
    read_chapter,
    read_history,
    rename_book,
    rename_chapter,
    reorder_chapters,
    restore_trash,
    save_chapter,
    search_book,
    set_book_showcase,
    set_book_style,
    set_chapter_details,
    set_chapter_status,
    set_chapter_target,
    update_manuscript,
)
from .links import (
    MAX_LINK_TARGETS,
    _KIND_LABELS,
    _WIKILINK_RE,
    continuity_report,
    list_link_targets,
)
from .export import (
    _INLINE_RE,
    _book_docx,
    _book_markdown,
    _book_pages,
    _docx_para,
    _docx_runs,
    _furniture_text,
    _portable,
    export_book,
    manuscript_relative_paths,
)

__all__ = [
    "ManuscriptConflict", "ManuscriptError", "ManuscriptNotFound",
    "STATUSES", "clean_title", "count_words", "create_book", "create_chapter",
    "continuity_report", "delete_book", "delete_chapter", "export_book", "is_figure_path",
    "list_figures", "list_link_targets", "list_manuscript", "list_book_text", "manuscript_relative_paths",
    "save_report", "set_scene_details", "move_scene",
    "normalise_style", "set_book_style",
    "read_chapter", "read_history", "rename_book", "rename_chapter",
    "reorder_chapters", "save_chapter", "set_chapter_status",
    "set_chapter_target", "update_manuscript", "EXPORT_FORMATS", "STYLE_CHOICES", "STYLE_DEFAULTS",
]
