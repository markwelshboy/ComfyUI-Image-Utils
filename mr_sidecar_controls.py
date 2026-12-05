"""Sidecar-driven development controls. No model or image dependencies."""
import json
import math
import re

from .sidecar import get_field, load_document, validate_document, _components

MAX_CONTROLS = 32
CATEGORY = "Image Utils / MR Lazy Detailers"


class AnyOutput(str):
    def __ne__(self, other):
        return False


def path_for(stage, path):
    if not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", stage):
        raise ValueError("Invalid detailer stage.")
    if not isinstance(path, str) or not path.strip():
        raise ValueError("Enter a JSON field path.")
    path = path.strip()
    full = path[1:] if path.startswith("$") else (
        path if path.startswith("controls.") else "controls." + stage + "." + path)
    _components(full)
    return full


def typed(value, kind):
    if kind == "STRING" and isinstance(value, str):
        return value
    if kind == "BOOLEAN" and type(value) is bool:
        return value
    if kind in ("INT", "FLOAT") and type(value) in (int, float) and math.isfinite(value):
        if kind == "FLOAT":
            return float(value)
        if int(value) == value:
            return int(value)
    raise ValueError("Expected " + str(kind) + ", got " + repr(value)[:120])


def document(raw):
    return validate_document(load_document(raw if raw is not None else "{}"))


def resolve_controls(stage, rows_json, mode, sidecar_json=None):
    if mode not in ("auto", "force defaults", "local overrides"):
        raise ValueError("Unknown control source mode.")
    doc = {} if mode == "force defaults" else document(sidecar_json)
    rows = json.loads(rows_json)
    if not isinstance(rows, list) or len(rows) > MAX_CONTROLS:
        raise ValueError("Expected up to 32 control rows.")
    values, previews, seen = [], [], set()
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Invalid control row.")
        ident, name, kind = row["id"], row["name"], row["type"]
        if not isinstance(ident, str) or ident in seen:
            raise ValueError("Duplicate or invalid control ID.")
        seen.add(ident)
        full = path_for(stage, row["path"])
        default = typed(row["default"], kind)
        value, source = default, "default"
        if mode != "force defaults":
            incoming, found = get_field(doc, full)
            if found:
                value, source = typed(incoming, kind), "sidecar"
            if mode == "local overrides" and row.get("override_enabled") is True:
                value, source = typed(row["override"], kind), "override"
        values.append(value)
        previews.append({"id": ident, "name": name, "path": full, "value": value, "source": source})
    return {"ui": {"mr_controls": previews},
            "result": tuple(values + [None] * (MAX_CONTROLS - len(values)))}


class MRSidecarControlPanel:
    CATEGORY = CATEGORY
    FUNCTION = "resolve"
    OUTPUT_NODE = False
    RETURN_TYPES = (AnyOutput("*"),) * MAX_CONTROLS
    RETURN_NAMES = tuple("value_" + str(i+1) for i in range(MAX_CONTROLS))

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "stage": ("STRING", {"default": "face_detailer"}),
            "mode": (["auto", "force defaults", "local overrides"],),
            "rows_json": ("STRING", {"default": "[]", "widgetOnly": True}),
        }, "optional": {"sidecar_json": ("STRING", {"forceInput": True})}}

    def resolve(self, stage, mode, rows_json, sidecar_json=None):
        return resolve_controls(stage, rows_json, mode, sidecar_json)


class MRSidecarPromptOverride:
    CATEGORY = CATEGORY
    FUNCTION = "resolve"
    OUTPUT_NODE = False
    RETURN_TYPES = ("STRING", "STRING", "BOOLEAN")
    RETURN_NAMES = ("prompt", "source", "changed")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "stage": ("STRING", {"default": "face_detailer"}),
            "override_enabled": ("BOOLEAN", {"default": False}),
            "mode": (["append", "replace"],),
            "fallback_prompt": ("STRING", {"default": "", "multiline": True, "widgetOnly": True}),
            "append_text": ("STRING", {"default": "", "multiline": True, "widgetOnly": True}),
            "replace_text": ("STRING", {"default": "", "multiline": True, "widgetOnly": True}),
        }, "optional": {
            "sidecar_json": ("STRING", {"forceInput": True}),
            "append_prompt": ("STRING", {"forceInput": True, "lazy": True}),
            "replace_prompt": ("STRING", {"forceInput": True, "lazy": True}),
        }, "hidden": {"unique_id": "UNIQUE_ID", "dynprompt": "DYNPROMPT"}}

    def check_lazy_status(self, override_enabled, mode, append_prompt=None,
                          replace_prompt=None, unique_id=None, dynprompt=None, **kwargs):
        if not override_enabled or dynprompt is None:
            return []
        key = "append_prompt" if mode == "append" else "replace_prompt"
        val = append_prompt if mode == "append" else replace_prompt
        inputs = dynprompt.get_node(unique_id).get("inputs", {})
        return [key] if key in inputs and val is None else []

    def resolve(self, stage, override_enabled, mode, fallback_prompt="",
                append_text="", replace_text="", sidecar_json=None,
                append_prompt=None, replace_prompt=None, **kwargs):
        incoming, found = get_field(document(sidecar_json), path_for(stage, "prompt_override"))
        incoming = typed(incoming, "STRING") if found else fallback_prompt
        source = "sidecar" if found else "default"
        effective = incoming
        if override_enabled:
            if mode == "append":
                extra = append_text if append_prompt is None else append_prompt
                effective = "\n".join(p for p in (incoming, extra) if p)
            elif mode == "replace":
                effective = replace_text if replace_prompt is None else replace_prompt
            else:
                raise ValueError("Invalid prompt override mode.")
            source += " + " + mode
        return {"ui": {"mr_prompt": [{"incoming": incoming, "effective": effective, "source": source}]},
                "result": (effective, source, effective != incoming)}
