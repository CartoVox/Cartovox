"""Close state without a native window or a running service."""
from pathlib import Path
import shutil
import subprocess

import pytest

NODE = shutil.which("node")
pytestmark = pytest.mark.skipif(not NODE, reason="requires node")


def run(script):
    subprocess.run([NODE, "-e", """
        const assert = require('node:assert/strict');
        require(process.argv[1]);
        const {watch, remaining, check} = CartoVoxClose;
        (async () => {
        """ + script + """
        })().catch(error => {console.error(error); process.exitCode=1;});
    """, str(Path(__file__).parents[1] / "web/close-saves.js")], check=True, timeout=5)


def test_check_reads_actual_state_after_flush_and_keeps_failed_edits():
    run("""
        let first = true, next = false, failed = true, idle = 0;
        watch('clean', () => '', () => { idle++; return false; });
        watch('saved', () => first && 'saved', async () => {
            first = false; next = true; return false;
        });
        watch('late', () => next && 'new edit', () => { next = false; });
        watch('failed', () => failed && '1 chapter in Write', manual => {
            if (!manual) throw new Error('disk full');
            failed = false;
        });
        assert.deepEqual(await check(), ['new edit', '1 chapter in Write']);
        assert.deepEqual(await check(true), []);
        assert.equal(idle, 0);
    """)


def test_delayed_write_does_not_hold_other_frames_or_duplicate_on_retry():
    run("""
        let calls = 0, done = false, finish;
        watch('slow', () => !done && 'slow', () => {
            calls++;
            return new Promise(resolve => { finish = () => {done=true;resolve();}; });
        });
        let city = true;
        const child = {entries: () => [{
            pending: () => city && ['Edits to the city {name}', {name:'Saltmere'}],
            flush: manual => { if (manual) city = false; },
        }]};
        globalThis.document = {getElementById: id => id === 'settlement-frame'
            ? {contentWindow:{CartoVoxClose: child}} : null};
        assert.deepEqual(await check(false, 20), ['slow','Edits to the city Saltmere']);
        assert.deepEqual(await check(true, 20), ['slow']);
        assert.equal(calls, 1);
        finish();
        assert.deepEqual(await check(true), []);
    """)


def test_replaced_queue_and_auxiliary_writes_do_not_lose_or_invent_edits():
    run("""
        let done, flushed = false;
        CartoVoxClose.follow('actions', 'first', Promise.resolve());
        CartoVoxClose.follow('actions', 'second', new Promise(resolve => {done=resolve;}));
        CartoVoxClose.drain('undo', async () => {flushed=true; return false;});
        await Promise.resolve();
        assert.deepEqual(await check(false, 20), ['second']);
        assert.ok(flushed);
        done();
        assert.deepEqual(await check(), []);
    """)
