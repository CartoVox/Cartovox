#!/usr/bin/env node
/* SPDX-License-Identifier: MIT
 * The city shape suite as a bench (docs/design/city-builder-v15.md §4, §8).
 *
 *   node tools/city_shapes_bench.mjs [population ...] [shape ...]
 *
 * Generates every shape in tests/fixtures/city-shapes/ (or the ones named) at each
 * population (50,000, 300,000 and 1,000,000 by default) through the real engine and
 * prints one JSON line per run: time, pass or fail, the failures and the metrics. The
 * unit suite runs the fixtures' own populations (tests/test_city_shapes.py); the
 * million-person runs are this release check.
 */
import {runShape} from '../tests/fixtures/city-shapes/engine.mjs';
import {names} from '../tests/fixtures/city-shapes/shapes.mjs';

const args=process.argv.slice(2);
const populations=args.filter(a=>/^\d+$/.test(a)).map(Number);
const only=args.filter(a=>!/^\d+$/.test(a));
let failed=0;
for(const name of names()){
 if(only.length&&!only.includes(name))continue;
 for(const population of populations.length?populations:[50000,300000,1000000]){
  const r=await runShape(name,population);
  if(r.failures.length)failed++;
  console.log(JSON.stringify({shape:name,population,ms:r.ms,pass:!r.failures.length,failures:r.failures,metrics:r.metrics}));
 }
}
process.exitCode=failed?1:0;
