import { app } from "../../scripts/app.js";

const widget=(node,name)=>node.widgets?.find(w=>w.name===name);
const el=(tag,text)=>{const n=document.createElement(tag);if(text!==undefined)n.textContent=text;return n;};
const button=(text,fn)=>{const b=el("button",text);b.type="button";b.onclick=fn;return b;};
const colors={default:"#a6aab0",fallback:"#8bb7e4",sidecar:"#78c9a6",override:"#efba70"};

function readObject(value){
  const parsed=JSON.parse(value);
  if(!parsed||typeof parsed!=="object"||Array.isArray(parsed))throw Error("Enter a JSON object.");
  return parsed;
}
function canonical(value){
  return JSON.stringify(Object.fromEntries(Object.entries(value).sort(([a],[b])=>a.localeCompare(b))));
}
function pending(node,report){
  if(!report)return false;
  try{
    const mode=widget(node,"mode")?.value;
    return mode!==report.mode||widget(node,"stage")?.value!==report.stage||
      canonical(readObject(widget(node,"fallback_json")?.value))!==canonical(report.fallback_received)||
      (mode==="local overrides"&&canonical(readObject(widget(node,"overrides_json")?.value))!==canonical(report.overrides_received));
  }catch{return true;}
}
function changed(node){node.graph?.setisChangedFlag?.(node.id);node.setDirtyCanvas?.(true,true);}
function write(node,name,value){
  const w=widget(node,name);
  if(!w)throw Error("Missing widget: "+name);
  const raw=JSON.stringify(value,null,2);
  w.value=raw;
  // Keep DOM-backed widgets in sync when their serializer reads the element.
  for(const input of [w.inputEl,w.element]){
    if(input&&typeof input.value==="string")input.value=raw;
  }
  w.callback?.(raw);
  changed(node);
}
function hide(w){
  if(!w)return;
  // Preserve name, order, value and serializer for saved/API workflows.
  w.type="hidden";w.hidden=true;w.computeSize=()=>[0,0];
  if(w.element?.style)w.element.style.display="none";
  if(w.inputEl?.style)w.inputEl.style.display="none";
}
function edit(node,name,title,render){
  const d=el("dialog");
  d.style.cssText="width:min(90vw,540px);background:#20262c;color:#eee;border:1px solid #667;border-radius:8px;padding:16px";
  const input=el("textarea");
  input.rows=19;input.value=widget(node,name)?.value??"{}";
  input.style.cssText="width:100%;box-sizing:border-box;background:#131a21;color:#eee;font:13px monospace";
  const error=el("p");error.style.color="#ef9b8c";
  d.append(el("h3",title),el("p","Use a JSON object. Omitted fields retain their lower-priority values."),input,error,
    button("Apply",()=>{try{write(node,name,readObject(input.value));d.close();render();}catch(e){error.textContent=e.message;}}),
    button("Cancel",()=>d.close()));
  document.body.append(d);d.addEventListener("close",()=>d.remove(),{once:true});d.showModal();
}
function mount(node){
  const root=el("div");root.style.cssText="width:100%;box-sizing:border-box;padding:6px;display:flex;flex-direction:column;gap:5px;font:12px system-ui;color:#ddd;overflow:auto";
  let last=null,expanded=false;
  function render(){
    root.replaceChildren();
    let count;
    try{count=Object.keys(readObject(widget(node,"fallback_json")?.value)).length;}catch{count="invalid";}
    const status=el("strong",last?(pending(node,last)?"Pending local changes · queue to apply":"Last resolved · "+last.mode):"Not run yet");
    status.style.color=last&&pending(node,last)?"#efba70":"#a6c8df";
    root.append(status,el("small","Local fallback: "+count+" fields"));
    if(last){
      root.append(el("div",last.settings.geometry_mode+" geometry · "+last.settings.upscale_mode+" upscale"));
      const counts=Object.entries(last.sources).reduce((acc,[,v])=>(acc[v]=(acc[v]||0)+1,acc),{});
      const sources=el("div");
      Object.entries(counts).forEach(([source,n])=>{const x=el("span",source+": "+n+"  ");x.style.color=colors[source]||"#ddd";sources.append(x);});
      root.append(sources,el("small","Backend fallback: "+Object.keys(last.fallback_received).length+" fields · node "+(last.node_id??"?")));
      if(expanded){
        const grid=el("div");grid.style.cssText="display:grid;grid-template-columns:1.4fr 1fr auto;gap:3px;max-height:260px;overflow:auto";
        for(const [k,v] of Object.entries(last.settings)){
          const source=el("span",last.sources[k]||"");source.style.color=colors[last.sources[k]]||"#ddd";
          grid.append(el("span",k),el("span",String(v)),source);
        }
        root.append(grid);
      }
    }
    root.append(button("Edit fallback configuration",()=>edit(node,"fallback_json","Fallback configuration",render)),
      button("Edit local overrides",()=>edit(node,"overrides_json","Local overrides (active in local overrides mode)",render)));
    if(last){
      root.append(button(expanded?"Hide resolved fields":"Show resolved fields",()=>{expanded=!expanded;render();}),
        button("Copy resolved report",()=>navigator.clipboard.writeText(JSON.stringify(last,null,2))),
        button("Copy effective to fallback",()=>{write(node,"fallback_json",last.settings);render();}));
    }
    node.setDirtyCanvas?.(true,true);
  }
  const w=node.addDOMWidget("mr_adaptive_config_preview","MR_ADAPTIVE_CONFIG",root,{serialize:false,getMinHeight:()=>expanded?420:230,getMaxHeight:()=>expanded?560:280});
  if(w)w.serialize=false;
  return {render,executed(message){last=message?.mr_adaptive_config?.[0]||null;render();},reset(){last=null;render();}};
}
app.registerExtension({
  name:"ImageUtils.MRAdaptiveConfigurationUI",
  async beforeRegisterNodeDef(nodeType,data){
    if(data?.name!=="ImageUtilsMRAdaptiveConfiguration")return;
    const created=nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated=function(){
      const result=created?.apply(this,arguments);
      if(!this.addDOMWidget)return result;
      try{
        this.__mrAdaptive=mount(this);
        for(const key of ["fallback_json","overrides_json"])hide(widget(this,key));
        for(const key of ["stage","mode"]){
          const w=widget(this,key);if(!w)continue;
          const cb=w.callback;
          w.callback=(...args)=>{const result=cb?.apply(w,args);this.__mrAdaptive.render();return result;};
        }
        this.__mrAdaptive.render();
      }catch(e){console.warn("[Image Utils] Adaptive configuration UI",e);}
      return result;
    };
    const configured=nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure=function(){
      const result=configured?.apply(this,arguments);this.__mrAdaptive?.reset();return result;
    };
    const executed=nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted=function(message){
      const result=executed?.apply(this,arguments);this.__mrAdaptive?.executed(message);return result;
    };
  }
});
