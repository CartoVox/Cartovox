"""A map is useful before the rest is written. It isn't a verified build yet."""
from concurrent.futures import CancelledError
import threading

import pytest


def test_independent_products_overlap_but_readers_wait_for_both():
    from world.publication_work import Product, run_products

    barrier = threading.Barrier(2)
    output = []

    def draw(name):
        barrier.wait(timeout=4)
        output.append(name)

    run_products([
        Product('book', ('goods', 'arms'), lambda: output.append('book')),
        Product('goods', ('rain',), lambda: draw('goods')),
        Product('arms', ('realms',), lambda: draw('arms')),
    ], inputs={'rain', 'realms'})
    assert sorted(output[:2]) == ['arms', 'goods']
    assert output[2] == 'book'


def test_bad_dependencies_fail_before_any_writer_runs():
    from world.publication_work import Product, run_products
    for fields in [('missing',), ('vault',)]:
        with pytest.raises(ValueError):
            run_products([Product('first', (), pytest.fail), Product('vault', fields, pytest.fail)])


def test_stop_between_products_does_not_publish_dependants():
    from world.publication_work import Product, run_products
    stop = threading.Event()
    with pytest.raises(CancelledError):
        run_products([Product('goods', (), stop.set), Product('vault', ('goods',), pytest.fail)],
                     cancelled=stop.is_set)
