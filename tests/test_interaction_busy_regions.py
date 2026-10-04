"""Regression coverage for overlapping asynchronous reads of UI regions."""

import json
from pathlib import Path
import subprocess
import unittest


ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "web" / "interaction-state.js"


def run_scenario(first_finished=0, *, reject_first=False, original_busy=None,
                 original_class=False, region_lists=None):
    config = dict(firstFinished=first_finished, rejectFirst=reject_first,
                  originalBusy=original_busy, originalClass=original_class,
                  regionLists=region_lists or [["world"], ["world"]])
    script = """
const states = require(MODULE);
const config = CONFIG;
const classList = () => {
  const values = new Set();
  return {add: value => values.add(value), remove: value => values.delete(value),
          contains: value => values.has(value)};
};
const regions = new Map();
for (const names of config.regionLists) {
  for (const name of names) {
    if (regions.has(name)) continue;
    const attrs = new Map();
    if (config.originalBusy !== null) attrs.set("aria-busy", config.originalBusy);
    const region = {
      classList: classList(),
      getAttribute: name => attrs.get(name) ?? null,
      setAttribute: (name, value) => attrs.set(name, String(value)),
      removeAttribute: name => attrs.delete(name),
    };
    if (config.originalClass) region.classList.add("busy-region");
    regions.set(name, region);
  }
}
const snapshot = () => Object.fromEntries([...regions].map(([name, region]) =>
  [name, {busy: region.getAttribute("aria-busy"),
          dimmed: region.classList.contains("busy-region")}]));
const doc = {body: {classList: classList()}};
const pending = [];
const tasks = config.regionLists.map(names => {
  const promise = new Promise((resolve, reject) => pending.push({resolve, reject}));
  return states.track(doc, promise, {
    region: names.map(name => regions.get(name)), notice: false,
  }).then(value => ({value}), error => ({error: error.message}));
});
(async () => {
  const afterStart = snapshot();
  const first = config.firstFinished;
  if (config.rejectFirst) pending[first].reject(new Error("read failed"));
  else pending[first].resolve("first completed");
  const firstResult = await tasks[first];
  const afterFirst = snapshot();
  pending[1 - first].resolve("second completed");
  const secondResult = await tasks[1 - first];
  return {afterStart, afterFirst, afterAll: snapshot(), firstResult, secondResult};
})().then(result => process.stdout.write(JSON.stringify(result)),
          error => {process.stderr.write(error.stack); process.exitCode = 1;});
""".replace("require(MODULE)", f"require({json.dumps(str(MODULE))})").replace(
        "const config = CONFIG;", f"const config = {json.dumps(config)};")
    result = subprocess.run(["node", "-e", script], check=True,
                            capture_output=True, text=True, timeout=10)
    return json.loads(result.stdout)


class BusyRegionTests(unittest.TestCase):
    def test_shared_region_stays_busy_in_both_completion_orders(self):
        for first in (0, 1):
            with self.subTest(first_finished=first):
                result = run_scenario(first)
                self.assertEqual(result["afterStart"]["world"],
                                 {"busy": "true", "dimmed": True})
                self.assertEqual(result["afterFirst"]["world"],
                                 {"busy": "true", "dimmed": True})
                self.assertEqual(result["afterAll"]["world"],
                                 {"busy": None, "dimmed": False})

    def test_overlapping_lists_release_each_region_when_ready(self):
        result = run_scenario(region_lists=[["world", "atlas"], ["atlas", "other"]])
        self.assertEqual(result["afterFirst"], {
            "world": {"busy": None, "dimmed": False},
            "atlas": {"busy": "true", "dimmed": True},
            "other": {"busy": "true", "dimmed": True},
        })
        self.assertTrue(all(row == {"busy": None, "dimmed": False}
                            for row in result["afterAll"].values()))

    def test_failed_read_propagates_while_the_other_read_stays_busy(self):
        for first in (0, 1):
            with self.subTest(first_finished=first):
                result = run_scenario(first, reject_first=True)
                self.assertEqual(result["firstResult"], {"error": "read failed"})
                self.assertEqual(result["afterFirst"]["world"],
                                 {"busy": "true", "dimmed": True})
                self.assertEqual(result["afterAll"]["world"],
                                 {"busy": None, "dimmed": False})

    def test_duplicate_region_references_do_not_leave_a_busy_flag(self):
        result = run_scenario(region_lists=[["world", "world"], ["world"]])
        self.assertEqual(result["afterFirst"]["world"],
                         {"busy": "true", "dimmed": True})
        self.assertEqual(result["afterAll"]["world"],
                         {"busy": None, "dimmed": False})

    def test_preexisting_attribute_and_class_are_restored(self):
        for busy, dimmed in ((None, True), ("false", False), ("true", True)):
            for first in (0, 1):
                with self.subTest(busy=busy, dimmed=dimmed, first_finished=first):
                    result = run_scenario(first, original_busy=busy,
                                          original_class=dimmed)
                    self.assertEqual(result["afterFirst"]["world"],
                                     {"busy": "true", "dimmed": True})
                    self.assertEqual(result["afterAll"]["world"],
                                     {"busy": busy, "dimmed": dimmed})


if __name__ == "__main__":
    unittest.main()
