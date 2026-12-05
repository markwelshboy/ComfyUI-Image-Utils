/* Editable fallback stack, backed by the existing serialized STRING widget.
 * The dialog is UI only: it never adds serialized values or changes socket order.
 */
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const MAX_ROWS = 128;
const SUFFIX = /\.(safetensors|ckpt|pt)$/i;
const normalize = s => String(s).trim().replaceAll("\\", "/");

export function validateRows(raw) {
  const rows = typeof raw === "string" ? JSON.parse(raw) : raw;
  if (!Array.isArray(rows) || rows.length > MAX_ROWS) throw Error("Expected up to 128 LoRA rows.");
  return rows.map((r,i) => {
    if (!r || typeof r.on !== "boolean" || typeof r.lora !== "string" ||
        typeof r.strength !== "number" || !Number.isFinite(r.strength))
      throw Error("Invalid LoRA row " + (i+1));
    const lora = normalize(r.lora);
    if ((r.on && !lora) || (lora && (!SUFFIX.test(lora) || lora.length > 1024 ||
        /^[a-z]:/i.test(lora) || lora.split("/").some(p => !p || p==="." || p==="..") ||
        /[\x00-\x1f]/.test(lora)))) throw Error("Invalid LoRA filename in row " + (i+1));
    return {on:r.on,lora,strength:r.strength};
  });
}
async function catalog() {
  let names;
  const response = await api.fetchApi("/models/loras");
  if (response.ok) names = await response.json();
  else if (response.status !== 404) throw Error("LoRA catalogue HTTP " + response.status);
  if (!Array.isArray(names)) {
    const fallback = await api.fetchApi("/object_info/LoraLoader");
    if (!fallback.ok) throw Error("LoRA catalogue unavailable");
    names = (await fallback.json())?.LoraLoader?.input?.required?.lora_name?.[0];
  }
  if (!Array.isArray(names)) throw Error("ComfyUI returned no LoRA catalogue.");
  return [...new Set(names.filter(n=>typeof n==="string").map(normalize))].sort((a,b)=>a.localeCompare(b));
}
function make(tag,text) { const el=document.createElement(tag); if(text!==undefined) el.textContent=text; return el; }
function button(label,fn) { const b=make("button",label); b.type="button"; b.addEventListener("click",fn); return b; }
function find(node) { return node.widgets?.find(w=>w.name==="fallback_rows"); }
function linked(node) { return !!node.inputs?.some(i=>i.name==="fallback_rows"&&i.link!=null); }
// A hidden widget must not retain a convertible input socket. Older saved
// workflows can contain one, including an accidentally connected JSON wire.
// Remove by name using LiteGraph's API so other link indices remain valid.
function removeFallbackSocket(node) {
  for(let i=(node.inputs?.length||0)-1;i>=0;i--){
    if(node.inputs[i].name!=="fallback_rows")continue;
    node.removeInput?.(i);
  }
}
function stackLines(rows) {
  const active=rows.filter(r=>r.on&&r.strength!==0);
  return active.length?active.map(r=>r.lora.split("/").pop()+"  ·  "+r.strength):["No active LoRAs"];
}
function previewLines(node) {
  let lines;
  try{lines=["Configured fallback",...stackLines(validateRows(find(node).value))];}
  catch{lines=["Configured fallback: invalid stack"];}
  const resolved=node.__mrLoraResolved;
  if(resolved)lines.push("Last resolved · "+resolved.source,...stackLines(resolved.rows));
  else lines.push("Last resolved · not run yet");
  return lines;
}
function addStackPreview(node) {
  const widget={
    name:"mr_lora_preview",type:"mr_lora_preview",value:null,serialize:false,
    options:{serialize:false},
    computeSize(width){return [width,previewLines(node).length*17+14];},
    draw(ctx,n,width,y){
      const lines=previewLines(n);
      // LiteGraph can pass the standard single-row widget height to draw(),
      // even when computeSize reserves a larger custom widget area.
      const height=lines.length*17+14;
      ctx.save();
      ctx.beginPath();ctx.rect(10,y,width-20,height);ctx.clip();
      ctx.fillStyle="#20262c";ctx.fillRect(10,y,width-20,height);
      ctx.font="12px sans-serif";ctx.textBaseline="middle";
      lines.forEach((line,i)=>{
        const heading=line.startsWith("Configured fallback")||line.startsWith("Last resolved");
        ctx.fillStyle=heading?"#a6c8df":"#dedede";
        const divider=heading?-1:line.lastIndexOf("  ·  ");
        const strength=divider<0?"":line.slice(divider+5);
        let text=divider<0?line:line.slice(0,divider);
        const available=Math.max(0,width-34-(strength?ctx.measureText(strength).width+12:0));
        while(text.length>1&&ctx.measureText(text).width>available)text=text.slice(0,-2)+"…";
        ctx.textAlign="left";ctx.fillText(text,17,y+12+i*17);
        if(strength){ctx.textAlign="right";ctx.fillText(strength,width-17,y+12+i*17);}
      });
      ctx.restore();
    }
  };
  node.addCustomWidget?.(widget);
  node.__mrLoraPreview=widget;
}
function resizePreview(node) {
  if(!node.__mrLoraPreview||!node.computeSize||!node.setSize)return;
  const size=node.computeSize();
  if(Array.isArray(size)&&size[1]>0)node.setSize([Math.max(node.size?.[0]||0,size[0]),size[1]]);
}
function refresh(node) {
  const b=node.__mrLoraButton, w=find(node);
  if(!b||!w)return;
  try {
    const rows=validateRows(w.value);
    b.name="Fallback LoRAs · "+rows.filter(r=>r.on&&r.strength!==0).length+" active / "+rows.length+" rows";
  } catch { b.name="Fallback LoRAs · invalid JSON"; }
  resizePreview(node);
  node.setDirtyCanvas?.(true,true);
}
function openEditor(node) {
  if(linked(node)) { window.alert("Fallback rows are controlled by a connected input."); return; }
  const widget=find(node); if(!widget)return;
  const dialog=make("dialog");
  dialog.style.cssText="width:min(94vw,900px);max-height:85vh;overflow:auto;background:#202a34;color:#e2e8f0;border:1px solid #65788b;border-radius:10px;padding:16px;font:13px system-ui";
  const style=make("style"); style.textContent=".mr-lora-edit-row{display:grid;grid-template-columns:30px minmax(0,1fr) 95px auto auto auto;gap:8px;align-items:center;margin:6px 0}.mr-lora-edit-row select,.mr-lora-edit-row input[type=number]{min-width:0;width:100%;box-sizing:border-box}.mr-lora-dialog button,.mr-lora-dialog select,.mr-lora-dialog input{background:#121b24;color:#e2e8f0;border:1px solid #64748b;border-radius:4px;padding:6px}.mr-lora-dialog button:disabled{opacity:.45}.mr-lora-dialog button{cursor:pointer}.mr-lora-toolbar{display:flex;gap:8px;flex-wrap:wrap;margin:10px 0}";
  dialog.className="mr-lora-dialog";dialog.append(style,make("h2","Fallback LoRA stack"),
    make("p","Edit the default stack used when the sidecar is absent, or when missing_policy is set to force fallback. Changes are saved only with Apply."));
  const status=make("p"), list=make("div"), filter=make("input");filter.type="search";filter.placeholder="Filter available LoRA filenames";filter.style.width="95%";
  const toolbar=make("div");toolbar.className="mr-lora-toolbar";
  let rows, names=[], bad=false;
  try{rows=validateRows(widget.value);}catch(e){rows=[];bad=true;status.textContent="Invalid saved stack: "+e.message+". Reset explicitly to edit.";}
  function redraw(){
    list.replaceChildren();
    if(bad)return;
    const query=filter.value.toLowerCase();
    const visible=names.filter(n=>n.toLowerCase().includes(query));
    rows.forEach((r,i)=>{
      const line=make("div");line.className="mr-lora-edit-row";
      const on=make("input");on.type="checkbox";on.checked=r.on;on.title="Enable row "+(i+1);on.addEventListener("change",()=>r.on=on.checked);
      const sel=make("select");sel.setAttribute("aria-label","LoRA "+(i+1));sel.append(new Option("Select LoRA…",""));
      const options=new Set(visible);
      if(r.lora&&!options.has(r.lora))options.add(r.lora);
      for(const name of options)sel.append(new Option(name+(!names.includes(name)?" (saved)":""),
        name));
      sel.value=r.lora;sel.addEventListener("change",()=>r.lora=sel.value);
      const strength=make("input");strength.type="number";strength.step="0.05";strength.value=String(r.strength);strength.setAttribute("aria-label","Strength "+(i+1));
      strength.addEventListener("input",()=>r.strength=strength.value.trim()===""?NaN:Number(strength.value));
      const up=button("↑",()=>{[rows[i-1],rows[i]]=[rows[i],rows[i-1]];redraw();});up.disabled=i===0;
      const down=button("↓",()=>{[rows[i+1],rows[i]]=[rows[i],rows[i+1]];redraw();});down.disabled=i===rows.length-1;
      line.append(on,sel,strength,up,down,button("×",()=>{rows.splice(i,1);redraw();}));
      list.append(line);
    });
    if(!rows.length)list.append(make("p","No LoRAs — MODEL / CLIP pass through unchanged."));
  }
  const add=button("+ Add LoRA",()=>{if(rows.length>=MAX_ROWS)return;rows.push({on:false,lora:"",strength:1});redraw();});
  const reload=button("Refresh catalogue",async()=>{reload.disabled=true;try{names=await catalog();status.textContent=names.length+" LoRAs available on this ComfyUI backend.";redraw();}catch(e){status.textContent=e.message+" — existing filenames retained.";}finally{reload.disabled=false;}});
  const reset=button("Reset invalid stack",()=>{if(!window.confirm("Discard the invalid saved stack?"))return;bad=false;reset.hidden=true;add.disabled=false;apply.disabled=false;rows=[];redraw();});
  reset.hidden=!bad;
  const apply=button("Apply",()=>{
    try{
      if(linked(node))throw Error("Fallback input is now connected.");
      const serialized=JSON.stringify(validateRows(rows));
      if(serialized.length>65536)throw Error("Stack exceeds 65,536 characters.");
      widget.value=serialized;widget.callback?.(serialized);refresh(node);dialog.close();
    }catch(e){status.textContent=e.message;}
  });
  apply.disabled=bad;add.disabled=bad;
  const copy=button("Copy stack JSON",async()=>{try{if(bad)throw Error("Invalid stack.");await navigator.clipboard.writeText(JSON.stringify(validateRows(rows),null,2));status.textContent="Stack copied.";}catch(e){status.textContent=e.message;}});
  toolbar.append(add,reload,copy,reset);
  const footer=make("div");footer.className="mr-lora-toolbar";footer.append(apply,button("Cancel",()=>dialog.close()));
  filter.addEventListener("input",redraw);
  dialog.append(status,filter,toolbar,list,footer);
  document.body.append(dialog);dialog.addEventListener("close",()=>dialog.remove(),{once:true});
  dialog.showModal();redraw();if(!bad)reload.click();
}

app.registerExtension({
  name:"ImageUtils.MRSidecarLoRASelector",
  async beforeRegisterNodeDef(nodeType,nodeData){
    if(nodeData?.name!=="ImageUtilsMRSidecarLoRAStack")return;
    const created=nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated=function(){
      const result=created?.apply(this,arguments);
      const w=find(this);
      if(!w||typeof this.addWidget!=="function")return result;
      try{
        const b=this.addWidget("button","Fallback LoRAs",null,()=>openEditor(this),{serialize:false});
        b.serialize=false;this.__mrLoraButton=b;
        // Keep original widget and its value in workflow/API serialization.
        w.hidden=true;w.type="hidden";w.computeSize=()=>[0,0];
        w.options={...w.options,widgetOnly:true};
        removeFallbackSocket(this);
        if(w.element?.style)w.element.style.display="none";
        if(w.inputEl?.style)w.inputEl.style.display="none";
        addStackPreview(this);
        refresh(this);
      }catch(e){console.warn("[Image Utils] LoRA selector unavailable",e);}
      return result;
    };
    const executed=nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted=function(message){
      const result=executed?.apply(this,arguments);
      const data=message?.mr_lora_resolved?.[0];
      if(data&&typeof data.source==="string"&&Array.isArray(data.rows)){
        try{this.__mrLoraResolved={source:data.source,rows:validateRows(data.rows)};refresh(this);}
        catch(e){console.warn("[Image Utils] Invalid resolved LoRA preview",e);}
      }
      return result;
    };
    const connections=nodeType.prototype.onConnectionsChange;
    nodeType.prototype.onConnectionsChange=function(){
      const result=connections?.apply(this,arguments);
      // Defer until LiteGraph has finished updating the connection.
      if(this.inputs?.some(i=>i.name==="fallback_rows"))
        queueMicrotask(()=>removeFallbackSocket(this));
      return result;
    };
    const configure=nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure=function(){const result=configure?.apply(this,arguments);removeFallbackSocket(this);this.__mrLoraResolved=null;refresh(this);return result;};
  },
});
