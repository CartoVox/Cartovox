"""Execute application composition owners with injected services in Node."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[1]


def run_app_section(section: str, script: str):
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required to exercise app composition")
    module = ROOT / "web" / f"app-{section}.js"
    source = f"""
      global.window={{}};global.document={{}};
      const state={{}},elements={{}},services={{}},actions={{}};
      const environment={{state,elements,services,actions,Formatting:{{}},InteractionState:null}};
      const section=require({json.dumps(str(module))}).create(environment);
      Object.assign(actions,section);
      (async()=>{{ {script} }})().then(value=>process.stdout.write(JSON.stringify(value)))
        .catch(error=>{{console.error(error);process.exitCode=1;}});
    """
    result = subprocess.run([node, "-e", source], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)
