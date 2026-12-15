"""The two editors share these real pointer gestures."""
import pytest


def pinch(page, delta):
    page.keyboard.down('Control')
    try:
        page.mouse.wheel(0, delta)
    finally:
        page.keyboard.up('Control')


def check_panning(page, x, y, position):
    # position is the horizontal camera offset in CSS pixels, increasing right.
    start = page.evaluate(position)
    page.mouse.move(x, y)
    page.keyboard.down('Space')
    page.mouse.down()
    page.mouse.move(x - 42, y, steps=5)
    page.mouse.up()
    page.keyboard.up('Space')
    assert page.evaluate(position) == pytest.approx(start + 42, abs=1)
    page.mouse.down(button='middle')
    page.mouse.move(x, y, steps=5)
    page.mouse.up(button='middle')
    assert page.evaluate(position) == pytest.approx(start, abs=1)
    page.mouse.wheel(28, 3)
    page.wait_for_function(f"start => Math.abs(({position}) - start - 28) < 2", arg=start)
