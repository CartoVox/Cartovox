"""Execute real browser modules under Node with one error/timeout policy."""
import json
import os
from pathlib import Path
import shutil
import subprocess

import pytest

WEB = Path(__file__).resolve().parents[1] / 'web'


def run_node(source, *, timeout=60):
    node = shutil.which('node')
    if not node:
        if os.environ.get('ATLAS_REQUIRE_NODE') == '1':
            pytest.fail('node is required to exercise browser modules')
        pytest.skip('node is required to exercise browser modules')
    done = subprocess.run([node, '-e', source], capture_output=True,
                          text=True, timeout=timeout)
    assert done.returncode == 0, done.stderr.strip() or 'node failed'
    return json.loads(done.stdout)


def run_commonjs(module, script, *, binding='api', timeout=60):
    # Bindings are test-owned JS identifiers, never code supplied by an author.
    if not binding.isidentifier():
        raise ValueError('Node binding must be an identifier')
    return run_node(f'''
      const {binding} = require({json.dumps(str(module))});
      (async () => {{ {script} }})()
        .then(value => process.stdout.write(JSON.stringify(value)))
        .catch(error => {{ console.error(error); process.exitCode = 1; }});
    ''', timeout=timeout)
