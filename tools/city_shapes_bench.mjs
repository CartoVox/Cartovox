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
import {SITES} from '../web/cartovox-city-sites.js';
import {runSite,runShape} from '../tests/fixtures/city-shapes/engine.mjs';
import {names} from '../tests/fixtures/city-shapes/shapes.mjs';

// --sites [population ...] [site ...] measures one-click town sites.
const sites=process.argv.includes('--sites');
const args=process.argv.slice(2).filter(a=>a!=='--sites');
const populations=args.filter(a=>/^\d+$/.test(a)).map(Number);
const only=args.filter(a=>!/^\d+$/.test(a));
let failed=0;
for(const name of sites?SITES:names()){
 if(only.length&&!only.includes(name))continue;
 for(const population of populations.length?populations:sites?[3000,30000]:[50000,300000,1000000]){
  if(sites){
   const row=await runSite(name,population);
   console.log(JSON.stringify(row));
   if(!row.buildings||row.on_land<row.buildings||row.ms>200)failed++;
   continue;
  }
  const r=await runShape(name,population);
  if(r.failures.length)failed++;
  console.log(JSON.stringify({shape:name,population,ms:r.ms,pass:!r.failures.length,failures:r.failures,metrics:r.metrics}));
 }
}
process.exitCode=failed?1:0;
