"""The compiled look-alike screen passes the names NumPy's does."""
import numpy as np
import pytest

from world import name_kernel
from world.naming import LookAlikes, _SimilarityScreen

pytestmark = pytest.mark.skipif(not name_kernel.available(),
                                reason="the compiled name screen is not built here")


def _words(seed, count=300):
    rng = np.random.default_rng(seed)
    letters = np.array(list("aeioukltrnsmdhgvwyzcf"))
    return ["".join(rng.choice(letters, rng.integers(1, 12))) for _ in range(count)]


@pytest.mark.parametrize("seed", [1, 4])
def test_the_screen_is_numpys(seed, monkeypatch):
    words = _words(seed)
    screen = _SimilarityScreen(words[:200])
    used = []
    original = name_kernel.screen
    monkeypatch.setattr(name_kernel, "screen", lambda *a, **k: used.append(1) or original(*a, **k))
    for word in words[150:]:
        for threshold in (0.82, 0.72, 0.4):
            for start in (0, 37, 199, 250):
                compiled = screen.candidates(word, threshold, start)
                with name_kernel.python_only():
                    reference = screen.candidates(word, threshold, start)
                assert compiled == reference
    assert used


def test_the_look_alikes_answer_as_before():
    words = _words(9, 400)
    compiled, reference = LookAlikes(), LookAlikes()
    answers = []
    for word in words:
        answers.append((compiled.high(word), compiled.strict(word)))
        compiled.add(word)
    with name_kernel.python_only():
        for (high, strict), word in zip(answers, words):
            assert (reference.high(word), reference.strict(word)) == (high, strict)
            reference.add(word)
    assert any(high for high, _strict in answers)


def test_the_library_passes_its_self_check():
    assert name_kernel.self_check() is None
