"""A scroll-width check alone misses the mid-word breaks in a narrow Sculpt dock."""


def assert_whole_words(table):
    broken = table.evaluate(r"""table => {
        const broken = [];
        const walker = document.createTreeWalker(table, NodeFilter.SHOW_TEXT);
        const range = document.createRange();
        while (walker.nextNode()) {
            const text = walker.currentNode;
            for (const match of text.data.matchAll(/[\p{L}\p{M}\d]+/gu)) {
                range.setStart(text, match.index);
                range.setEnd(text, match.index + match[0].length);
                const lines = new Set([...range.getClientRects()].map(rect => Math.round(rect.top)));
                if (lines.size > 1) broken.push(match[0]);
            }
        }
        return broken;
    }""")
    assert not broken, f"Words split across lines in the rebuild comparison: {broken}"
    assert table.evaluate("""table => {
        const card = table.closest('.rebuild-draft-card');
        return card.scrollWidth <= card.clientWidth + 1;
    }""")
