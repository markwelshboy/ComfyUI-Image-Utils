import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const labels = {selection:"Selection overview · blue ROI / green accepted / red rejected",original:"Original crop", bbox:"Native bounding box", native:"SAM3 mask · green",
  grown:"Grown mask · amber", feather:"Feathered mask · blue", repaint:"Repaint mask · magenta",
  blend:"Final blend alpha", upscaled:"Lanczos input (before VAE)", composited:"Final composited crop"};

function availableViews(previews) {
  const keys=Object.keys(previews);
  return previews.original && previews.composited ? ["compare",...keys] : keys;
}

function comparisonSize(ref, zoom) {
  return ref.preview_size.map(n=>Math.round(n*zoom));
}

function showCrops(report) {
  const regions = (report.frames || []).flatMap(f => f.regions.map((r,i) =>
    ({label:"Frame "+(f.frame+1)+" / region "+(i+1),r}))).filter(x=>Object.keys(x.r.previews||{}).length);
  for(const f of report.selection_frames||[])if(f.previews?.selection)regions.unshift({label:"Frame "+(f.frame+1)+" / selection overview",r:{...f,selectionOverview:true}});
  if (!regions.length) return;
  const dialog=document.createElement("dialog");
  dialog.style.cssText="background:#20262c;color:#eee;border:1px solid #667;border-radius:8px;padding:12px;width:min(94vw,1500px);max-height:94vh;overflow:auto";
  const bar=document.createElement("div");bar.style.cssText="display:flex;gap:8px;flex-wrap:wrap;align-items:center";
  const select=document.createElement("select"), view=document.createElement("select"), close=document.createElement("button");
  const zoom=document.createElement("input");zoom.type="range";zoom.min=".25";zoom.max="12";zoom.step=".25";zoom.value="1";
  select.setAttribute("aria-label","Region");view.setAttribute("aria-label","Preview view");zoom.setAttribute("aria-label","Shared zoom");
  const zoomText=document.createElement("span");
  const fit=document.createElement("button");fit.textContent="Fit";
  close.textContent="Close";close.onclick=()=>dialog.close();
  function option(parent,value,label){const o=document.createElement("option");o.value=value;o.textContent=label;parent.append(o);}
  regions.forEach((x,i)=>option(select,String(i),x.label));
  const details=document.createElement("pre");details.style.cssText="white-space:pre-wrap;font:12px monospace";
  const grid=document.createElement("div");grid.style.cssText="display:grid;gap:8px;grid-template-columns:minmax(0,1fr)";
  function panel() {
    const root=document.createElement("div");root.style.cssText="min-width:0";
    const label=document.createElement("div");label.style.cssText="font-weight:600;margin:5px 0";
    const viewport=document.createElement("div");viewport.style.cssText="overflow:auto;height:min(65vh,700px);background:#111";
    const img=document.createElement("img");img.style.cssText="display:block;max-width:none;image-rendering:pixelated";
    const error=document.createElement("div");error.style.cssText="padding:8px;color:#fbb";
    error.hidden=true;error.textContent="Preview unavailable. Re-run the detailer with capture_crops enabled.";
    img.onerror=()=>{error.hidden=false;};img.onload=()=>{error.hidden=true;};
    viewport.append(img,error);root.append(label,viewport);grid.append(root);
    return {root,label,viewport,img,error};
  }
  const left=panel(),right=panel();
  function sync(a,b) {
    if(right.root.hidden)return;
    if(b.viewport.scrollLeft!==a.viewport.scrollLeft)b.viewport.scrollLeft=a.viewport.scrollLeft;
    if(b.viewport.scrollTop!==a.viewport.scrollTop)b.viewport.scrollTop=a.viewport.scrollTop;
  }
  left.viewport.onscroll=()=>sync(left,right);right.viewport.onscroll=()=>sync(right,left);
  function setImage(panel,ref,label,k) {
    panel.label.textContent=label;panel.img.alt=label;
    const url=api.apiURL("/view?"+new URLSearchParams({filename:ref.filename,subfolder:ref.subfolder,type:ref.type}));
    if(panel.img.getAttribute("src")!==url){panel.error.hidden=true;panel.img.src=url;}
    const [w,h]=comparisonSize(ref,k);
    panel.img.style.width=w+"px";panel.img.style.height=h+"px";
  }
  const current=()=>regions[Number(select.value)].r;
  function draw(){
    const r=current(),compare=view.value==="compare",ref=r.previews[compare?"original":view.value];
    if(!ref)return;
    const k=Number(zoom.value);
    grid.style.gridTemplateColumns=compare?"repeat(2,minmax(0,1fr))":"minmax(0,1fr)";
    right.root.hidden=!compare;
    setImage(left,ref,compare?"Before detailing":labels[view.value]||view.value,k);
    if(compare)setImage(right,r.previews.composited,"After detailing · composited",k);
    zoomText.textContent=k+"× preview";
    const pct=v=>v==null?"n/a":(v*100).toFixed(1)+"%";
    const num=v=>v==null?"n/a":Number(v).toFixed(2);
    if(r.selectionOverview){
      details.textContent="Selection: "+r.mode+" · minimum overlap "+pct(r.minimum_overlap)+" · "+r.selected_detections+" / "+r.detections+" detections retained"+(r.unrestricted?" · empty mask, unrestricted":"")+"\n"+r.components.map(c=>"Detection "+c.detection+" / component "+c.component+": "+pct(c.overlap)+" · "+(c.accepted?"accepted":"rejected")).join("\n");
      return;
    }
    details.textContent="Native: "+(r.native_size||[]).join(" × ")+"   Crop: "+(r.crop_size||[]).join(" × ")+
      "   Diffusion: "+(r.diffusion_size||[]).join(" × ")+"\nMargins L/T/R/B: "+(r.crop_margins||[]).join(" / ")+
      " px   Grow: "+num(r.grow)+"   Feather: "+num(r.feather)+"   Padding: "+r.padding+"   Ring: "+(r.repaint_ring??"n/a")+
      " px\nBBox: "+pct(r.native_bbox_occupancy)+"   Native mask: "+pct(r.native_mask_occupancy)+
      "   Grown: "+pct(r.grown_mask_occupancy)+"   Feather mean: "+pct(r.feather_mask_occupancy)+
      "   Repaint mean: "+pct(r.repaint_mask_occupancy)+
      (r.scale_reference?"\nScale basis: "+r.scale_reference+" · "+num(r.scale_reference_feature_size)+" px":"")+
      (r.components?.length?" · "+r.components.length+" components (cyan = scale reference)":"")+
      (r.skip_reason?"\nSkipped: "+r.skip_reason:"")+
      (r.preview_warning?"\n"+r.preview_warning:"")+"\nPreview file: "+ref.preview_size.join(" × ")+" (bounded to 1024 px)";
    if(compare)sync(left,right);
  }
  function fitView(){
    const compare=view.value==="compare",ref=current().previews[compare?"original":view.value];
    if(!ref)return;
    const width=Math.max(1,left.viewport.clientWidth-4),height=Math.max(1,left.viewport.clientHeight-4);
    zoom.value=String(Math.max(.25,Math.min(12,Math.floor(4*Math.min(width/ref.preview_size[0],height/ref.preview_size[1]))/4)));
    left.viewport.scrollLeft=left.viewport.scrollTop=0;
    right.viewport.scrollLeft=right.viewport.scrollTop=0;
    draw();
  }
  function regionChanged(){
    const previous=view.value;view.replaceChildren();
    const keys=availableViews(current().previews);
    for(const key of keys)option(view,key,key==="compare"?"Before / after":labels[key]||key);
    view.value=keys.includes(previous)?previous:keys.includes("compare")?"compare":keys.includes("bbox")?"bbox":keys[0];
    draw();fitView();
  }
  select.onchange=regionChanged;view.onchange=()=>{draw();fitView();};zoom.oninput=draw;fit.onclick=fitView;
  bar.append(select,view,zoom,zoomText,fit,close);
  const title=document.createElement("h3");title.textContent="MR Detailer Crop Inspector";
  dialog.append(title,bar,details,grid);document.body.append(dialog);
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
        crops.disabled=!(report?.frames||[]).some(f=>f.regions.some(r=>Object.keys(r.previews||{}).length)) && !(report?.selection_frames||[]).some(f=>f.previews?.selection);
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
