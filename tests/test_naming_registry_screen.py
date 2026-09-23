"""The similarity screen skips only pairs that cannot pass."""
import random

from world import naming


def _names(rng, count):
    syllables = ["ka", "tho", "rin", "ael", "mor", "qua", "sh", "ph", "ek", "ulm", "dra", "ven", "yth", "oor"]
    return ["".join(rng.choice(syllables) for _ in range(rng.randint(2, 5))).title() for _ in range(count)]


def test_the_screen_answers_exactly_as_the_pairwise_check():
    rng = random.Random(20260922)
    pool = _names(rng, 300)
    probes = _names(rng, 200) + pool[:40]
    for threshold in (0.72, 0.78, 0.9):
        screen = naming._SimilarityScreen(pool)
        for probe in probes:
            naive = [i for i, old in enumerate(pool) if naming.similar_at_least(probe, old, threshold)]
            kept = set(screen.candidates(probe, threshold))
            assert set(naive) <= kept, (probe, threshold)
            assert screen.any_similar(probe, threshold) == bool(naive)


def test_candidates_from_a_start_index_and_growing_the_screen():
    screen = naming._SimilarityScreen()
    for index, name in enumerate(["Aldora", "Aldoran", "Brekka", "Aldorra"] * 40):
        screen.add(name + str(index % 3))
    assert len(screen.names) == 160
    assert all(index >= 150 for index in screen.candidates("Aldora", 0.72, start=150))
    assert screen.candidates("Aldora", 0.72, start=500) == []
