import { app } from "../../scripts/app.js";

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
      bar.append(toggle, copy);root.append(box, bar);
      const w = this.addDOMWidget("mr_detailer_info_display", "MR_DETAILER_INFO", root,
        {serialize:false,getMinHeight:()=>270,getMaxHeight:()=>800});
      if (w) w.serialize = false;
      this.__mrInfoUpdate = data => {payload = data;raw = false;copy.textContent = "Copy report";refresh();};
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
