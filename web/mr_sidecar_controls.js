import { app } from "../../scripts/app.js";

const LIMIT=32;
const kinds=["FLOAT","INT","BOOLEAN","STRING"];
const el=(tag,text)=>{const e=document.createElement(tag);if(text!==undefined)e.textContent=text;return e;};
const btn=(text,fn)=>{const e=el("button",text);e.type="button";e.onclick=fn;return e;};
const widget=(node,name)=>node.widgets?.find(w=>w.name===name);
const read=node=>JSON.parse(widget(node,"rows_json")?.value||"[]");
const changed=node=>{node.graph?.setisChangedFlag?.(node.id);node.setDirtyCanvas?.(true,true);};
function write(node,rows){
  const w=widget(node,"rows_json");w.value=JSON.stringify(rows);w.callback?.(w.value);changed(node);
}
function hide(node,name){
  const w=widget(node,name);if(!w)return;
  w.type="hidden";w.hidden=true;w.computeSize=()=>[0,0];w.options={...w.options,widgetOnly:true};
  if(w.element?.style)w.element.style.display="none";
  if(w.inputEl?.style)w.inputEl.style.display="none";
}
function sync(node,rows){
  while((node.outputs?.length||0)>rows.length)node.removeOutput(node.outputs.length-1);
  while((node.outputs?.length||0)<rows.length)node.addOutput("value_"+(node.outputs.length+1),"*");
  rows.forEach((r,i)=>{const o=node.outputs[i];o.name="value_"+(i+1);o.label=r.name;o.type=r.type;});
  changed(node);
}
function removeRow(node,index,rows){
  // Reconnect shifted rows explicitly, preserving downstream target slots.
  const g=node.graph, moved=[];
  for(let i=index;i<rows.length;i++){
    for(const id of [...(node.outputs[i]?.links||[])]){
      const l=g?.links?.get?g.links.get(id):g?.links?.[id];
      if(l&&i>index)moved.push([i-1,l.target_id,l.target_slot]);
    }
    node.disconnectOutput?.(i);
  }
  rows.splice(index,1);write(node,rows);sync(node,rows);
  for(const [i,id,slot] of moved){const target=g?.getNodeById?.(id);if(target)node.connect(i,target,slot);}
}
function rootBox(){
  const root=el("div");
  root.style.cssText="box-sizing:border-box;width:100%;color:#ddd;background:#20262c;padding:7px;border-radius:5px;font:12px system-ui;display:flex;flex-direction:column;gap:5px;overflow:auto";
  return root;
}
function inputFor(type,value){
  const input=el(type==="STRING"?"textarea":"input");
  if(type==="BOOLEAN"){input.type="checkbox";input.checked=!!value;}
  else{if(type!=="STRING"){input.type="number";input.step=type==="INT"?"1":"any";}else input.rows=2;input.value=String(value??"");}
  input.style.cssText="box-sizing:border-box;min-width:0;max-width:100%;background:#121820;color:#eee;border:1px solid #667;padding:4px";
  return input;
}
function val(input,type){
  if(type==="BOOLEAN")return input.checked;
  if(type==="STRING")return input.value;
  const n=Number(input.value);
  if(!input.value.trim()||!Number.isFinite(n)||(type==="INT"&&!Number.isInteger(n)))throw Error("Invalid "+type+" value");
  return n;
}
function def(type){return type==="BOOLEAN"?false:type==="STRING"?"":0;}
function dialog(title){
  const d=el("dialog");d.style.cssText="width:min(90vw,480px);background:#20262c;color:#eee;border:1px solid #667;border-radius:8px;padding:16px;font:13px system-ui";
  d.append(el("h3",title));document.body.append(d);d.addEventListener("close",()=>d.remove(),{once:true});return d;
}
function labeled(d,label,input){
  const l=el("label",label);l.style.cssText="display:grid;grid-template-columns:135px 1fr;align-items:center;gap:8px;margin:8px 0";l.append(input);d.append(l);return l;
}
function settings(node,index,render){
  const rows=read(node),old=rows[index],r=old||{id:"row-"+Date.now()+"-"+Math.random().toString(36).slice(2),name:"Control",path:"grow",type:"FLOAT",default:0,override:0,override_enabled:false,min:0,max:20,step:.1};
  const d=dialog("Control settings"),name=inputFor("STRING",r.name),path=inputFor("STRING",r.path),kind=el("select");
  name.rows=path.rows=1;
  kinds.forEach(k=>{const o=el("option",k);o.value=k;kind.append(o);});kind.value=r.type;
  kind.disabled=!!(old&&node.outputs[index]?.links?.length);
  labeled(d,"Display name",name);labeled(d,"JSON path",path);labeled(d,"Output type",kind);
  let defaultInput=inputFor(r.type,r.default),overrideInput=inputFor(r.type,r.override);
  const a=labeled(d,"Default",defaultInput),b=labeled(d,"Local override",overrideInput);
  const enabled=inputFor("BOOLEAN",r.override_enabled);labeled(d,"Enable local override",enabled);
  const min=inputFor("FLOAT",r.min??0),max=inputFor("FLOAT",r.max??20),step=inputFor("FLOAT",r.step??.1);
  const numeric=[labeled(d,"Slider minimum",min),labeled(d,"Slider maximum",max),labeled(d,"Slider step",step)];
  function showNumeric(){numeric.forEach(x=>x.hidden=!["INT","FLOAT"].includes(kind.value));}
  kind.onchange=()=>{a.removeChild(defaultInput);b.removeChild(overrideInput);defaultInput=inputFor(kind.value,def(kind.value));overrideInput=inputFor(kind.value,def(kind.value));a.append(defaultInput);b.append(overrideInput);showNumeric();};showNumeric();
  const error=el("p");d.append(error);
  d.append(btn("Apply",()=>{try{
    const next={...r,name:name.value.trim(),path:path.value.trim(),type:kind.value,default:val(defaultInput,kind.value),override:val(overrideInput,kind.value),override_enabled:enabled.checked,min:val(min,"FLOAT"),max:val(max,"FLOAT"),step:val(step,"FLOAT")};
    if(!next.name||!next.path||next.max<next.min||next.step<=0)throw Error("Enter name, path and valid range.");
    if(old)rows[index]=next;else rows.push(next);write(node,rows);sync(node,rows);d.close();render();
  }catch(e){error.textContent=e.message;}}),btn("Cancel",()=>d.close()));
  if(old)d.append(btn("Delete",()=>{if(!window.confirm("Remove this control and its connections?"))return;removeRow(node,index,rows);d.close();render();}));
  d.showModal();
}
function mountPanel(node){
  const root=rootBox();let last=[];
  function render(){
    root.replaceChildren();
    let rows;try{rows=read(node);}catch(e){root.append(el("p","Invalid saved control JSON: "+e.message));return;}
    rows.forEach((r,i)=>{
      const line=el("div");line.style.cssText="display:grid;grid-template-columns:minmax(55px,1fr) minmax(65px,1fr) auto auto;align-items:center;gap:5px";
      const label=el("span",r.name);label.title=r.path;
      const mode=widget(node,"mode")?.value;
      const local=mode==="local overrides"&&r.override_enabled;
      const input=inputFor(r.type,local?r.override:r.default);if(r.type==="STRING")input.rows=1;
      input.onchange=()=>{try{r[local?"override":"default"]=val(input,r.type);write(node,rows);}catch(e){input.title=e.message;}};
      if(["FLOAT","INT"].includes(r.type)){
        input.min=r.min;input.max=r.max;input.step=r.type==="INT"?Math.max(1,Math.round(r.step)):r.step;
      }
      const p=last.find(x=>x.id===r.id);
      const status=el("small",p?String(p.value)+" · "+p.source:"not run");status.style.color="#a6c8df";status.title="Last resolved value";
      const edit=el("div");edit.style.cssText="display:flex;flex-direction:column;gap:3px";edit.append(input);
      if(["FLOAT","INT"].includes(r.type)){
        const slider=el("input");slider.type="range";slider.min=input.min;slider.max=input.max;slider.step=input.step;slider.value=input.value;
        slider.style.width="100%";
        slider.oninput=()=>{input.value=slider.value;input.onchange();};
        input.addEventListener("change",()=>slider.value=input.value);
        edit.append(slider);
      }
      const toggle=el("input");toggle.type="checkbox";toggle.checked=r.override_enabled;toggle.title="Enable local override";
      toggle.disabled=mode!=="local overrides";
      toggle.onchange=()=>{if(toggle.checked&&!r.override_enabled)r.override=p?.value??r.default;r.override_enabled=toggle.checked;write(node,rows);render();};
      const gear=el("div");gear.append(toggle,btn("⚙",()=>settings(node,i,render)));
      line.append(label,edit,status,gear);root.append(line);
    });
    const add=btn("+ Add control",()=>settings(node,rows.length,render));add.disabled=rows.length>=LIMIT;root.append(add);
    root.append(btn("Copy effective controls JSON",async()=>{
      const out={};
      for(const p of last){
        const keys=p.path.split(".");
        if(keys.some(k=>!k||["__proto__","prototype","constructor"].includes(k))||p.path.includes("["))continue;
        let target=out;for(const k of keys.slice(0,-1))target=target[k]??={};target[keys.at(-1)]=p.value;
      }
      await navigator.clipboard.writeText(JSON.stringify(out,null,2));
    }));
    changed(node);
  }
  const h=()=>{try{return Math.min(750,Math.max(80,read(node).length*65+65));}catch{return 100;}};
  const ui=node.addDOMWidget("mr_control_panel","MR_CONTROL_PANEL",root,{serialize:false,getMinHeight:h,getMaxHeight:h});
  if(ui)ui.serialize=false;
  return {render,executed(message){last=Array.isArray(message?.mr_controls)?message.mr_controls:[];render();}};
}
function mountPrompt(node){
  const root=rootBox();let last=null;
  function render(){
    root.replaceChildren();
    const source=el("small",last?"Last resolved · "+last.source:"Not run yet");root.append(source);
    for(const [label,key] of [["Incoming prompt","incoming"],["Effective prompt","effective"]]){
      const box=el("textarea");box.readOnly=true;box.rows=4;box.value=last?.[key]??"";box.style.cssText="width:100%;box-sizing:border-box;background:#121820;color:#eee;resize:vertical";
      root.append(el("strong",label),box,btn("Copy "+key,()=>navigator.clipboard.writeText(box.value)));
    }
    root.append(btn("Copy incoming to Replace",()=>{if(last){const w=widget(node,"replace_text");w.value=last.incoming;w.callback?.(w.value);changed(node);}}));
    root.append(btn("Edit fallback / experimental prompts",()=>{
      const d=dialog("Prompt settings"),fields={};
      for(const [key,label] of [["fallback_prompt","Fallback"],["append_text","Append"],["replace_text","Replace"]]){
        const input=inputFor("STRING",widget(node,key)?.value);input.rows=5;fields[key]=input;d.append(el("p",label),input);input.style.width="100%";
      }
      d.append(btn("Apply",()=>{for(const [key,input] of Object.entries(fields)){const w=widget(node,key);w.value=input.value;w.callback?.(w.value);}changed(node);d.close();}),btn("Cancel",()=>d.close()));d.showModal();
    }));changed(node);
  }
  const ui=node.addDOMWidget("mr_prompt_preview","MR_PROMPT_PREVIEW",root,{serialize:false,getMinHeight:()=>280,getMaxHeight:()=>500});
  if(ui)ui.serialize=false;
  return {render,executed(message){last=message?.mr_prompt?.[0]||null;render();}};
}
app.registerExtension({
  name:"ImageUtils.MRSidecarDevelopmentControls",
  async beforeRegisterNodeDef(nodeType,data){
    const panel=data.name==="ImageUtilsMRSidecarControlPanel";
    if(!panel&&data.name!=="ImageUtilsMRSidecarPromptOverride")return;
    const created=nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated=function(){
      const result=created?.apply(this,arguments);
      if(!this.addDOMWidget)return result;
      try{
        for(const name of panel?["rows_json"]:["fallback_prompt","append_text","replace_text"])hide(this,name);
        this.__mrDevelopment=panel?mountPanel(this):mountPrompt(this);
        if(panel)sync(this,read(this));
        this.__mrDevelopment.render();
        if(panel){const mode=widget(this,"mode");if(mode){const cb=mode.callback;mode.callback=(...args)=>{cb?.apply(mode,args);this.__mrDevelopment.render();};}}
      }catch(e){console.warn("[Image Utils] Sidecar development UI",e);}
      return result;
    };
    const configured=nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure=function(){
      const result=configured?.apply(this,arguments);
      if(panel)sync(this,read(this));
      this.__mrDevelopment?.render();return result;
    };
    const executed=nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted=function(message){
      const result=executed?.apply(this,arguments);
      this.__mrDevelopment?.executed(message);return result;
    };
  }
});
