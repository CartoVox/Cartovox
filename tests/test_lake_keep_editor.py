"""The editor stages lake basin protection through the existing Keep journey."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest


def test_editor_lake_keep_stages_terrain_preview_and_rejects_duplicate():
    node = shutil.which("node")
    if not node:
        pytest.skip("node is required")
    editor_path = Path(__file__).resolve().parents[1] / "web" / "editor.js"
    script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const sandbox = {window:{AtlasEditorBridge:{state:{activeWorldData:{active_revision:'r1'}}}},
  document:{},console,AbortController,setTimeout,clearTimeout};
vm.createContext(sandbox);
const Editor = vm.runInContext(fs.readFileSync(EDITOR,'utf8')+';MapEditor',sandbox);
assert.equal(vm.runInContext("keepButtonText({type:'lake'})",sandbox),'Keep its basin');
const feature = {id:'hydrology:lake:4',domain:'hydrology',type:'lake',actions:['select','keep','remove','reshape'],anchor:{latitude:0,longitude:0}};
sandbox.feature=feature;
assert.equal(vm.runInContext('keepableFeature(feature)',sandbox),true);
Editor.prototype.init=()=>{};
const editor=new Editor();
editor.currentWorldId='world';editor.selectedFeature=feature;
editor.renderFeatureSelection=()=>{};editor.syncPreviewOverlay=()=>{};
editor.flashFeedback=()=>{};editor.flashProblem=message=>{throw Error(message)};
let requests=0;
editor.request=async(url,options)=>{
 requests++;
 assert.equal(url,'/api/worlds/world/feature-keep-operation');
 assert.deepEqual(JSON.parse(options.body),{feature_id:feature.id,active_revision:'r1'});
 return {ok:true,json:async()=>({active_revision:'r1',bucket:'elevation_nudges',
   operation:{source_feature_id:feature.id,feature_type:'lake',action:'keep',mode:'protect',
     protection_scope:'terrain',feature_action_label:"Keep this lake's basin"},
   preview_overlay:'data:image/png;base64,preview'})};
};
editor.recordOperation=(bucket,operation)=>{
 const stored={...operation,id:'edit_lake_keep'};
 editor.pendingEdits[bucket].push(stored);return stored;
};
(async()=>{
 await editor.stageKeepFeatureAction();
 assert.equal(editor.pendingEdits.elevation_nudges.length,1);
 assert.equal(editor.pendingEdits.feature_removals.length,0);
 assert.equal(editor.selectedOperationIndex,0);
 assert.equal(editor.featurePreviewOverlays.get('edit_lake_keep'),'data:image/png;base64,preview');
 await editor.stageKeepFeatureAction();assert.equal(requests,1);
 await editor.stageTerrainFeatureAction('raise');
 editor.removeSelectedFeature();
 assert.equal(requests,1);assert.equal(editor.pendingEdits.feature_removals.length,0);
 editor.pendingEdits.elevation_nudges=[];
 editor.pendingEdits.feature_removals=[{feature_id:feature.id,action:'remove'}];
 await editor.stageKeepFeatureAction();await editor.stageTerrainFeatureAction('lower');
 assert.equal(requests,1);assert.equal(editor.pendingEdits.elevation_nudges.length,0);
 editor.pendingEdits.feature_removals=[];
 editor.pendingEdits.elevation_nudges=[{source_feature_id:feature.id,action:'raise'}];
 await editor.stageKeepFeatureAction();assert.equal(requests,1);
 assert.equal(editor.featureCivilizationPending,false);
})().catch(error=>{console.error(error);process.exitCode=1});
'''.replace("EDITOR", json.dumps(str(editor_path)))
    completed = subprocess.run([node, "-e", script], capture_output=True, text=True)
    assert completed.returncode == 0, completed.stderr
