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


def assert_app_commands(section: str, service: str, cases: list):
    """Execute declared dispatch, arguments and return values without source scans.

    Cases name an entry point, controller method and arguments. Optional rules
    specify transformed arguments or a command that intentionally returns no
    value. A global fallback or dispatch into another controller fails.
    """
    rows = [[entry, method, args, *rules] for entry, method, args, *rules in cases]
    result = run_app_section(section, f"""
      const cases={json.dumps(rows)},calls=[],controller={{}};
      services[{json.dumps(service)}]=controller;
      for(const [entry,method] of cases){{
        global[entry]=()=>{{throw new Error('A command used a global fallback');}};
        controller[method]=(...args)=>{{
          const record={{method,args}};calls.push(record);return record;
        }};
      }}
      const results=[];
      for(const [entry,_method,args] of cases){{
        results.push(await section[entry](...args) ?? null);
      }}
      return {{calls,results}};
    """)
    expected = [dict(method=case[1], args=(case[3].get('arguments', case[2])
                                          if len(case) > 3 else case[2])) for case in cases]
    assert result['calls'] == expected
    assert result['results'] == [record if len(case) < 4 or case[3].get('returns', True) else None
                                 for case, record in zip(cases, expected)]
