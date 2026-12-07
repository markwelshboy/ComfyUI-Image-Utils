"""Versioned adaptive detailer policy and pure geometry calculations."""
import json
import math

from .sidecar import get_field, load_document
from .mr_sidecar_controls import path_for

# Flat stage controls, matching Image Playground's existing typed field system.
# Grow/feather are reference values from the existing detailer widgets unless
# explicitly supplied by the policy.
FIELDS = {
    "geometry_mode": ("fixed", ("fixed", "adaptive")),
    "region_grouping": ("independent", ("independent", "pair_selected", "union_selected")),
    "scale_reference": ("auto", ("auto", "combined_bbox", "largest_component")),
    "target_occupancy": (.65, (.10, .95)),
    "reference_size": (256, (16, 4096)),
    "grow_exponent": (.5, (0, 1)),
    "feather_exponent": (.5, (0, 1)),
    "min_padding": (0, (0, 1024)),
    "max_padding": (128, (0, 1024)),
    "upscale_mode": ("fixed", ("fixed", "relative", "adaptive")),
    "upscale_factor": (3., (1., 8.)),
    "min_upscale_factor": (1., (1., 8.)),
    "max_upscale_factor": (4., (1., 8.)),
    "upscale_exponent": (.25, (0., 1.)),
    "min_resolution": (512, (256, 4096)),
    "max_resolution": (2048, (256, 4096)),
    "min_feature_size": (32, (1, 4096)),
    "small_region_policy": ("skip", ("skip", "diffusion")),
}
OPTIONAL = {"grow": (-64, 256), "feather": (0, 128)}


def _object(raw):
    value = json.loads(raw) if isinstance(raw, str) else raw
    if not isinstance(value, dict):
        raise ValueError("Adaptive configuration must be a JSON object.")
    return value


def _validate_partial(raw):
    result = {}
    for key, value in _object(raw).items():
        if key not in FIELDS and key not in OPTIONAL:
            raise ValueError("Unknown adaptive setting: " + str(key))
        bounds = FIELDS[key][1] if key in FIELDS else OPTIONAL[key]
        if isinstance(bounds[0], str):
            if value not in bounds:
                raise ValueError(f"{key}: expected one of {bounds}")
        elif type(value) not in (int, float) or not math.isfinite(value) or not bounds[0] <= value <= bounds[1]:
            raise ValueError(f"{key}: expected number in {bounds}")
        elif key in FIELDS and type(FIELDS[key][0]) is int:
            if int(value) != value:
                raise ValueError(f"{key}: expected integer")
            value = int(value)
        result[key] = value
    return result


def policy(raw):
    result = {k: v[0] for k, v in FIELDS.items()}
    result.update(_validate_partial(raw))
    for lo, hi in (("min_padding", "max_padding"), ("min_resolution", "max_resolution"),
                   ("min_upscale_factor", "max_upscale_factor")):
        if result[lo] > result[hi]:
            raise ValueError(f"{lo} must not exceed {hi}")
    if result["region_grouping"] != "independent" and result["geometry_mode"] != "adaptive":
        raise ValueError(result["region_grouping"] + " requires adaptive geometry.")
    if result["scale_reference"] != "auto" and result["geometry_mode"] != "adaptive":
        raise ValueError("Explicit scale_reference requires adaptive geometry.")
    return result


def active(p):
    return p["geometry_mode"] != "fixed" or p["upscale_mode"] != "fixed"


def resolve_policy(stage, mode, fallback, overrides, sidecar_json=None):
    if mode not in ("auto", "force fallback", "local overrides"):
        raise ValueError("Invalid adaptive configuration source mode.")
    local = _validate_partial(fallback)
    values = {k: v[0] for k, v in FIELDS.items()}
    sources = {k: "default" for k in values}
    values.update(local)
    sources.update({k: "fallback" for k in local})
    if mode != "force fallback" and sidecar_json is not None:
        doc = load_document(sidecar_json)
        incoming, found = get_field(doc, "controls." + stage)
        if found:
            if not isinstance(incoming, dict):
                raise ValueError("Detailer stage controls must be an object")
            # Unrelated prompt, LoRA and sampler controls belong to other nodes.
            selected = _validate_partial({k: v for k, v in incoming.items() if k in FIELDS or k in OPTIONAL})
            values.update(selected)
            sources.update({k: "sidecar" for k in selected})
    if mode == "local overrides":
        local_overrides = _validate_partial(overrides)
        values.update(local_overrides)
        sources.update({k: "override" for k in local_overrides})
    return policy(values), sources


def feature_size(box):
    return math.sqrt(max(1, (box[2]-box[0]) * (box[3]-box[1])))


def mask_parameters(box, settings, p):
    ratio = feature_size(box) / p["reference_size"]
    grow = p.get("grow", settings["grow"]) * ratio ** p["grow_exponent"]
    feather = p.get("feather", settings["feather"]) * ratio ** p["feather_exponent"]
    return max(-64., min(256., grow)), max(0., min(128., feather))


def padded_crop(native, support, w, h, p):
    """Search the integer padding budget AFTER grow, feather and repaint ring.
    Image boundaries are included in the actual occupancy calculation.
    """
    area = (native[2]-native[0]) * (native[3]-native[1])
    def box_at(n):
        return [max(0, support[0]-n), max(0, support[1]-n),
                min(w, support[2]+n), min(h, support[3]+n)]
    def occupancy(b):
        return area / ((b[2]-b[0]) * (b[3]-b[1]))
    lo, hi = p["min_padding"], p["max_padding"]
    while lo < hi:
        mid = (lo + hi) // 2
        if occupancy(box_at(mid)) > p["target_occupancy"]:
            lo = mid + 1
        else:
            hi = mid
    choices = [lo, max(p["min_padding"], lo-1)]
    padding = min(choices, key=lambda n: abs(occupancy(box_at(n))-p["target_occupancy"]))
    return box_at(padding), padding


def target_size(cw, ch, native, p, snap, fixed_resolution):
    """Return target dimensions and skip reason. Never round UP beyond caps."""
    size = feature_size(native)
    if p["small_region_policy"] == "skip" and size < p["min_feature_size"]:
        return None, "native feature below minimum"
    if p["upscale_mode"] == "fixed":
        scale = fixed_resolution / math.sqrt(cw * ch)
    else:
        scale = p["upscale_factor"]
        if p["upscale_mode"] == "adaptive":
            scale *= (size / p["reference_size"]) ** p["upscale_exponent"]
        scale = max(p["min_upscale_factor"], scale)
    scale = min(scale, p["max_upscale_factor"], p["max_resolution"] / math.sqrt(cw * ch))
    tw, th = int(cw*scale/snap)*snap, int(ch*scale/snap)*snap
    if tw < snap or th < snap:
        return None, "crop too small for aligned diffusion dimensions"
    if math.sqrt(tw * th) < p["min_resolution"] and p["small_region_policy"] == "skip":
        return None, "diffusion minimum cannot be met within upscale cap"
    return (tw, th), None


class MRAdaptiveConfiguration:
    CATEGORY = "Image Utils / MR Lazy Detailers"
    FUNCTION = "resolve"
    OUTPUT_NODE = False
    RETURN_TYPES = ("STRING", "STRING")
    RETURN_NAMES = ("adaptive_config", "source_summary")
    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "stage": ("STRING", {"default": "face_detailer"}),
            "mode": (["auto", "force fallback", "local overrides"],),
            "fallback_json": ("STRING", {"default": json.dumps({"geometry_mode":"fixed","upscale_mode":"fixed"}, indent=2), "multiline":True, "widgetOnly":True}),
            "overrides_json": ("STRING", {"default":"{}", "multiline":True, "widgetOnly":True}),
        }, "optional": {"sidecar_json": ("STRING", {"forceInput":True})},
                "hidden": {"unique_id": "UNIQUE_ID"}}
    def resolve(self, stage, mode, fallback_json, overrides_json, sidecar_json=None, unique_id=None):
        path_for(stage, "geometry_mode")
        p, sources = resolve_policy(stage, mode, fallback_json, overrides_json, sidecar_json)
        report = {"stage": stage, "mode": mode, "node_id": unique_id,
                  "fallback_received": _object(fallback_json),
                  "overrides_received": _object(overrides_json) if mode == "local overrides" else None,
                  "sidecar_considered": mode != "force fallback" and sidecar_json is not None,
                  "settings": p, "sources": sources}
        summary = json.dumps(report, indent=2)
        return {"ui": {"mr_adaptive_config": [report]},
                "result": (json.dumps(p, sort_keys=True), summary)}
