"""Resolve a stage stack from an image sidecar and apply it only on demand."""
from __future__ import annotations

import json
import logging
import math
import re

from .sidecar import load_document, validate_document

CATEGORY = "Image Utils / MR Lazy Detailers"
LOG = logging.getLogger(__name__)
STAGE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
MAX_ROWS = 128
MAX_JSON = 65536


def canonical_rows(value):
    """Validate the portable Image Playground stack, retaining its order."""
    if isinstance(value, str):
        if len(value) > MAX_JSON:
            raise ValueError("LoRA stack JSON exceeds 65,536 characters.")
        try:
            value = json.loads(value)
        except ValueError as exc:
            raise ValueError("Invalid LoRA stack JSON.") from exc
    if not isinstance(value, list) or len(value) > MAX_ROWS:
        raise ValueError("LoRA stack must be an array of at most 128 rows.")
    rows = []
    for i, row in enumerate(value, 1):
        if not isinstance(row, dict) or set(row) != {"on", "lora", "strength"}:
            raise ValueError(f"LoRA row {i} requires on, lora and strength.")
        on, name, strength = row["on"], row["lora"], row["strength"]
        if type(on) is not bool or not isinstance(name, str):
            raise ValueError(f"LoRA row {i} has invalid enabled state or filename.")
        name = name.strip().replace("\\", "/")
        if name:
            if (len(name) > 1024 or re.match(r"^[a-zA-Z]:", name)
                    or any(p in ("", ".", "..") for p in name.split("/"))
                    or any(ord(c) < 32 for c in name)
                    or not name.lower().endswith((".safetensors", ".ckpt", ".pt"))):
                raise ValueError(f"LoRA row {i} must use a relative model filename.")
        elif on:
            raise ValueError(f"Enabled LoRA row {i} has no filename.")
        if type(strength) not in (int, float) or not math.isfinite(strength):
            raise ValueError(f"LoRA row {i} strength must be finite.")
        rows.append({"on": on, "lora": name, "strength": float(strength)})
    encoded = json.dumps(rows, ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(encoded) > MAX_JSON:
        raise ValueError("LoRA stack JSON exceeds 65,536 characters.")
    return rows, encoded


class MRSidecarLoRAStack:
    """Resolve only this stage; do not load model weights or request any model."""
    CATEGORY = CATEGORY
    FUNCTION = "resolve"
    OUTPUT_NODE = False
    RETURN_TYPES = ("STRING", "BOOLEAN", "STRING")
    RETURN_NAMES = ("lora_rows", "using_override", "summary")
    DESCRIPTION = "Edit the fallback LoRAs in the selector. Use sidecar values when present, require a sidecar override, or force the fallback for A/B testing. Empty sidecar array explicitly applies no LoRAs."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "stage": ("STRING", {"default": "face_detailer"}),
            "fallback_rows": ("STRING", {"default": "[]", "multiline": True, "widgetOnly": True}),
            "missing_policy": (["use fallback", "error", "force fallback"],),
        }, "optional": {"sidecar_json": ("STRING", {"forceInput": True})}}

    def resolve(self, sidecar_json=None, stage="face_detailer", fallback_rows="[]", missing_policy="use fallback"):
        if not isinstance(stage, str) or not STAGE.fullmatch(stage):
            raise ValueError("Enter a lowercase detailer stage, e.g. face_detailer.")
        if missing_policy not in ("use fallback", "error", "force fallback"):
            raise ValueError("Unknown LoRA stack selection mode.")
        forced = missing_policy == "force fallback"
        doc = {} if forced or sidecar_json is None else validate_document(load_document(sidecar_json))
        controls = doc.get("controls", {})
        if stage in controls and not isinstance(controls[stage], dict):
            raise ValueError("Sidecar controls." + stage + " must be an object.")
        values = controls.get(stage, {})
        present = "lora_rows" in values
        if not present and missing_policy == "error":
            raise ValueError("Missing sidecar controls." + stage + ".lora_rows")
        raw = values["lora_rows"] if present else fallback_rows
        if present and not isinstance(raw, list):
            raise ValueError("Sidecar controls." + stage + ".lora_rows must be an array.")
        rows, encoded = canonical_rows(raw)
        active = [r for r in rows if r["on"] and r["strength"] != 0]
        summary = stage + (" | sidecar override" if present else " | forced fallback" if forced else " | fallback")
        summary += "\n" + ("\n".join(f'{r["lora"]}: {r["strength"]:g}' for r in active)
                            if active else "No active LoRAs")
        return {"ui": {"mr_lora_resolved": [{"stage": stage, "source": "sidecar" if present else "forced fallback" if forced else "fallback", "rows": active}]},
                "result": (encoded, present, summary)}


class MRLazyLoRALoader:
    """A non-output node: downstream lazy branches decide whether it runs."""
    CATEGORY = CATEGORY
    FUNCTION = "apply"
    OUTPUT_NODE = False
    RETURN_TYPES = ("MODEL", "CLIP")
    RETURN_NAMES = ("model", "clip")
    DESCRIPTION = "Apply one resolved LoRA stack to the incoming base MODEL and optional CLIP. Keep all consumers on the selected lazy branch."

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "model": ("MODEL",),
            "lora_rows": ("STRING", {"forceInput": True}),
            "debug": ("BOOLEAN", {"default": True}),
        }, "optional": {"clip": ("CLIP",)}}

    def apply(self, model, lora_rows, debug=True, clip=None):
        rows, _ = canonical_rows(lora_rows)
        active = [r for r in rows if r["on"] and r["strength"] != 0]
        if not active:
            if debug:
                LOG.warning("MR Lazy LoRA Loader: executed; no active LoRAs (pass-through)")
            return model, clip
        import folder_paths
        import comfy.sd
        import comfy.utils
        # Resolve all paths before patching anything. No independent weight cache;
        # let ComfyUI own the model/patch lifecycle and execution cache.
        paths = [(r, folder_paths.get_full_path_or_raise("loras", r["lora"])) for r in active]
        if debug:
            LOG.warning("MR Lazy LoRA Loader: executing %d active LoRA(s): %s", len(paths),
                        ", ".join(f'{r["lora"]}@{r["strength"]:g}' for r, _ in paths))
        for row, path in paths:
            weights = comfy.utils.load_torch_file(path, safe_load=True)
            strength = row["strength"]
            model, clip = comfy.sd.load_lora_for_models(
                model, clip, weights, strength, strength if clip is not None else 0.0)
            del weights
        return model, clip
