"""Recent Library and map controls remain readable without wasting the page."""
from copy import deepcopy
import re

from e2e.map_shell import show_tasks
import pytest
from playwright.sync_api import expect
from tests.test_ui_hints_folding import scroll_into_view

pytestmark = pytest.mark.e2e


def appearance(app, theme):
    app.set_theme(theme)
    app.page.evaluate("""scale => atlasAppSettings.set({appearance:{
        textScale:scale, density:scale > 1 ? 'compact' : 'comfortable', motion:'reduced'
    }})""", 1.25 if theme == 'light' else 1)
    app.page.evaluate('document.fonts.ready')


def fits_horizontally(container):
    """Report clipping."""
    return container.evaluate("""el => {
      const outer = el.getBoundingClientRect();
      return [...el.querySelectorAll('button,input,select,h2,h3,p,label')].filter(node => {
        const r = node.getBoundingClientRect();
        return r.width && r.height && (r.left < outer.left - 1 || r.right > outer.right + 1
          || (!node.matches('input,select') && node.scrollWidth > node.clientWidth + 1));
      }).map(node => node.id || node.textContent.trim());
    }""")


