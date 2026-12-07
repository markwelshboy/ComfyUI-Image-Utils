import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const labels = {original:"Original crop", bbox:"Native bounding box", native:"SAM3 mask · green",
  grown:"Grown mask · amber", feather:"Feathered mask · blue", repaint:"Repaint mask · magenta",
  blend:"Final blend alpha", upscaled:"Lanczos input (before VAE)", composited:"Final composited crop"};

function showCrops(report) {
  const regions = (report.frames || []).flatMap(f => f.regions.map((r,i) =>
    ({label:"Frame "+(f.frame+1)+" / region "+(i+1),r}))).filter(x=>Object.keys(x.r.previews||{}).length);
  if (!regions.length) return;
  const dialog = document.createElement("dialog");
  dialog.style.cssText="background:#20262c;color:#eee;border:1px solid #667;border-radius:8px;padding:12px;width:min(94vw,1100px);max-height:94vh;overflow:auto";
  const bar=document.createElement("div");bar.style.cssText="display:flex;gap:8px;flex-wrap:wrap;align-items:center";
  const select=document.createElement("select"), view=document.createElement("select"), close=document.createElement("button");
  const zoom=document.createElement("input");zoom.type="range";zoom.min="1";zoom.max="12";zoom.step="1";zoom.value="4";
  const zoomText=document.createElement("span");
  close.textContent="Close";close.onclick=()=>dialog.close();
  function option(parent,value,label){const o=document.createElement("option");o.value=value;o.textContent=label;parent.append(o);}
  regions.forEach((x,i)=>option(select,String(i),x.label));
  const details=document.createElement("pre");details.style.cssText="white-space:pre-wrap;font:12px monospace";
  const viewport=document.createElement("div");viewport.style.cssText="overflow:auto;max-height:65vh;background:#111;padding:8px";
  const img=document.createElement("img");img.style.cssText="display:block;max-width:none;image-rendering:pixelated";
  viewport.append(img);
  function draw(){
    const r=regions[Number(select.value)].r, ref=r.previews[view.value];
    if(!ref)return;
    img.src=api.apiURL("/view?"+new URLSearchParams({filename:ref.filename,subfolder:ref.subfolder,type:ref.type}));
    const k=Number(zoom.value);
    img.style.width=ref.preview_size[0]*k+"px";img.style.height=ref.preview_size[1]*k+"px";
    zoomText.textContent=k+"× preview";
    const pct=v=>v==null?"n/a":(v*100).toFixed(1)+"%";
    details.textContent="Native: "+(r.native_size||[]).join(" × ")+"   Crop: "+(r.crop_size||[]).join(" × ")+
      "   Diffusion: "+(r.diffusion_size||[]).join(" × ")+"\nMargins L/T/R/B: "+(r.crop_margins||[]).join(" / ")+
      " px   Grow: "+r.grow+"   Feather: "+r.feather+"   Padding: "+r.padding+"   Ring: "+(r.repaint_ring??"n/a")+
      " px\nBBox: "+pct(r.native_bbox_occupancy)+"   Native mask: "+pct(r.native_mask_occupancy)+
      "   Grown: "+pct(r.grown_mask_occupancy)+"   Feather mean: "+pct(r.feather_mask_occupancy)+
      "   Repaint mean: "+pct(r.repaint_mask_occupancy)+(r.skip_reason?"\nSkipped: "+r.skip_reason:"")+
      (r.preview_warning?"\n"+r.preview_warning:"")+"\nPreview file: "+ref.preview_size.join(" × ")+" (bounded to 1024 px)";
  }
  function regionChanged(){
    const previous=view.value;view.replaceChildren();
    for(const key of Object.keys(regions[Number(select.value)].r.previews))option(view,key,labels[key]||key);
    if([...view.options].some(o=>o.value===previous))view.value=previous;
    else if([...view.options].some(o=>o.value==="bbox"))view.value="bbox";
    const ref=regions[Number(select.value)].r.previews[view.value];
    zoom.value=String(Math.max(1,Math.min(8,Math.floor(680/Math.max(...ref.preview_size)))));
    draw();
  }
  select.onchange=regionChanged;view.onchange=draw;zoom.oninput=draw;
  bar.append(select,view,zoom,zoomText,close);
  const title=document.createElement("h3");title.textContent="MR Detailer Crop Inspector";
  dialog.append(title,bar,details,viewport);document.body.append(dialog);
  dialog.addEventListener("close",()=>dialog.remove(),{once:true});
  dialog.showModal();regionChanged();
}


app.registerExtension({
  name: "ImageUtils.MRDetailerInfo",
  async beforeRegisterNodeDef(nodeType, data) {
    if (["ImageUtilsMRLazySmartDetailerPipe", "ImageUtilsMRLazyCharacterDetailerPipe"].includes(data?.name)) {
      const configured = nodeType.prototype.onConfigure;
      nodeType.prototype.onConfigure = function () {
        const result = configured?.apply(this, arguments);
        // Older workflows serialized three outputs. Append only, preserving
        // the original pipe/image/mask link indices and their existing links.
        if (this.outputs?.length === 3 &&
            this.outputs.map(o => o.name).join(",") === "pipe,image,mask") {
          this.addOutput("info", "STRING");
          this.setDirtyCanvas?.(true, true);
        }
        return result;
      };
      return;
    }
    if (data?.name !== "ImageUtilsMRDetailerInfo") return;
    const created = nodeType.prototype.onNodeCreated;
    nodeType.prototype.onNodeCreated = function () {
      const result = created?.apply(this, arguments);
      const root = document.createElement("div");
      root.style.cssText = "display:flex;flex-direction:column;gap:5px;width:100%;height:100%;box-sizing:border-box;padding:5px";
      const box = document.createElement("textarea");
      box.readOnly = true;
      box.value = "Not run yet";
      box.style.cssText = "width:100%;flex:1;min-height:180px;box-sizing:border-box;background:#151b21;color:#e0e6ed;font:12px monospace;resize:none;white-space:pre";
      const bar = document.createElement("div");
      bar.style.cssText = "display:flex;gap:6px;align-items:center";
      const toggle = document.createElement("button");
      const copy = document.createElement("button");
      toggle.type = copy.type = "button";
      toggle.textContent = "Show JSON";
      copy.textContent = "Copy report";
      let payload = {text:"Not run yet", json:""}, raw = false;
      const refresh = () => {
        box.value = raw ? payload.json || "(no JSON)" : payload.text;
        toggle.textContent = raw ? "Show summary" : "Show JSON";
        toggle.disabled = !payload.json;
      };
      toggle.onclick = () => {raw = !raw;refresh();};
      copy.onclick = async () => {
        try {
          await navigator.clipboard.writeText(box.value);
          copy.textContent = "Copied";
        } catch {
          box.focus();box.select();
          copy.textContent = "Select and Ctrl+C";
        }
      };
      const crops=document.createElement("button");crops.type="button";crops.textContent="Inspect crops";crops.disabled=true;
      let report=null;
      crops.onclick=()=>showCrops(report);
      bar.append(toggle, copy, crops);root.append(box, bar);
      const w = this.addDOMWidget("mr_detailer_info_display", "MR_DETAILER_INFO", root,
        {serialize:false,getMinHeight:()=>270,getMaxHeight:()=>800});
      if (w) w.serialize = false;
      this.__mrInfoUpdate = data => {payload = data;raw = false;copy.textContent = "Copy report";
        try{report=JSON.parse(data.json);}catch{report=null;}
        crops.disabled=!(report?.frames||[]).some(f=>f.regions.some(r=>Object.keys(r.previews||{}).length));
        crops.title=crops.disabled?"Enable capture_crops on the detailer and execute it":"Inspect captured crops and masks";
        refresh();};
      this.__mrInfoUpdate(payload);
      return result;
    };
    const executed = nodeType.prototype.onExecuted;
    nodeType.prototype.onExecuted = function(message) {
      const result = executed?.apply(this, arguments);
      const data = message?.mr_detailer_info?.[0];
      if (data) this.__mrInfoUpdate?.(data);
      this.setDirtyCanvas?.(true,true);
      return result;
    };
    const configured = nodeType.prototype.onConfigure;
    nodeType.prototype.onConfigure = function() {
      const result = configured?.apply(this, arguments);
      this.__mrInfoUpdate?.({text:"Not run yet",json:""});
      return result;
    };
  }
});
