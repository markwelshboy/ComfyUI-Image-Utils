'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const source = fs.readFileSync(path.join(__dirname, '..', 'web', 'mr_sidecar_lora.js'), 'utf8');
let extension;
const ctx = vm.createContext({app: {registerExtension: e => extension = e}, api: {}, console});
vm.runInContext(source.replace(/^import .*;\s*$/gm, '').replace('export function', 'function'), ctx);
const valid = [{on:true, lora:'folder\\face.safetensors', strength:0.65}];
const normalized = JSON.parse(JSON.stringify(ctx.validateRows(valid)));
assert.deepEqual(normalized, [{on:true,lora:'folder/face.safetensors',strength:0.65}]);
assert.throws(()=>ctx.validateRows([{on:true,lora:'',strength:1}]));
assert.throws(()=>ctx.validateRows([{on:true,lora:'../bad.safetensors',strength:1}]));
assert.throws(()=>ctx.validateRows([{on:false,lora:'',strength:NaN}]));
assert.equal(ctx.validateRows('[]').length, 0);
(async()=>{
  class Resolver {
    constructor(){
      this.widgets=[{name:'fallback_rows',value:JSON.stringify(normalized),type:'customtext'}];
      this.inputs=[{name:"fallback_rows",link:null},{name:"sidecar_json",link:42}];
    }
    addWidget(type,name,value,callback,options){
      const w={type,name,value,callback,options};this.widgets.push(w);return w;
    }
    addCustomWidget(w){this.widgets.push(w);}
    removeInput(i){this.inputs.splice(i,1);}
    setDirtyCanvas(){}
  }
  await extension.beforeRegisterNodeDef(Resolver,{name:'ImageUtilsMRSidecarLoRAStack'});
  const node=new Resolver();
  node.onNodeCreated();
  assert.equal(node.widgets.length,3);
  assert.deepEqual(node.inputs,[{name:"sidecar_json",link:42}]);
  assert.equal(node.widgets[0].options.widgetOnly,true);
  assert.equal(node.widgets[0].value,JSON.stringify(normalized));
  assert.equal(node.widgets[0].hidden,true);
  assert.equal(node.widgets[1].serialize,false);
  assert.match(node.widgets[1].name,/1 active/);
  assert.equal(node.widgets[2].serialize,false);
  assert.match(ctx.previewLines(node).join("\n"),/face.safetensors  ·  0.65/);
  node.onExecuted({mr_lora_resolved:[{source:"sidecar",rows:[{on:true,lora:"other.safetensors",strength:1.2}]}]});
  assert.match(ctx.previewLines(node).join("\n"),/Last resolved · sidecar\nother.safetensors  ·  1.2/);
  node.widgets[0].value='[]';
  node.inputs.push({name:'fallback_rows',link:99});
  node.onConfigure({});
  assert.deepEqual(node.inputs,[{name:'sidecar_json',link:42}]);
  assert.match(node.widgets[1].name,/0 active/);
  assert.match(ctx.previewLines(node).join('\n'),/Last resolved · not run yet/);
  console.log('Fallback LoRA selector validation and widget preservation passed.');
})().catch(e=>{console.error(e);process.exitCode=1;});
