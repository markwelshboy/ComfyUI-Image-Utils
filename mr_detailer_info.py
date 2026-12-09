"""Instance-local LC geometry instrumentation and removable information viewer.

No global patches or second SAM3 pass. LC still owns detection, region
construction, sampling, compositing and protection-mask propagation.
"""
from __future__ import annotations

import json
import types


def _clone(function, **overrides):
    """Clone a Python function with private globals, retaining its closure."""
    globals_ = {**function.__globals__, **overrides}
    clone = types.FunctionType(function.__code__, globals_, function.__name__,
                               function.__defaults__, function.__closure__)
    clone.__kwdefaults__ = function.__kwdefaults__
    return clone


def _size(box):
    return [int(box[2] - box[0]), int(box[3] - box[1])]


def _occupancy(box, crop):
    if box is None:
        return None
    w = max(0, min(box[2], crop[2]) - max(box[0], crop[0]))
    h = max(0, min(box[3], crop[3]) - max(box[1], crop[1]))
    cw, ch = _size(crop)
    return round(w * h / (cw * ch), 6)


def _union_box(boxes):
    if not boxes:
        return None
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _region_info(lc, masks, region, box, settings):
    """Measure the actual LC crop, and associate original selected masks by overlap.

    The native feature may be a union of multiple detections. Its bounding box
    is not necessarily a head box (e.g. eye pairs, hands, or merged masks).
    """
    x1, y1, x2, y2 = map(int, box)
    crop = [x1, y1, x2, y2]
    cw, ch = _size(crop)
    grown = region[y1:y2, x1:x2] > .5
    native_union = None
    boxes = []
    for mask in masks:
        part = mask[y1:y2, x1:x2] > .5
        if not bool((part & grown).any()):
            continue
        native = lc._box(mask)
        if native is not None:
            boxes.append(list(map(int, native)))
            native_union = part if native_union is None else native_union | part
    native_box = _union_box(boxes)
    tw, th = map(int, lc._target(cw, ch, settings["res"]))
    area = cw * ch
    return {
        "crop_margins": [native_box[0]-x1,native_box[1]-y1,x2-native_box[2],y2-native_box[3]] if native_box else None,
        "native_bbox": native_box,
        "native_size": _size(native_box) if native_box else None,
        "matched_detections": len(boxes),
        "native_bbox_occupancy": _occupancy(native_box, crop),
        "native_mask_occupancy": round(float(native_union.sum()) / area, 6) if native_union is not None else None,
        "grown_mask_occupancy": round(float(grown.sum()) / area, 6),
        "grown_bbox": list(map(int, lc._box(region))) if lc._box(region) is not None else None,
        "crop_bbox": crop,
        "crop_size": [cw, ch],
        "diffusion_size": [tw, th],
        "scale_x": round(tw / cw, 4),
        "scale_y": round(th / ch, 4),
        "linear_scale": round((tw * th / area) ** .5, 4),
        "diffusion_megapixels": round(tw * th / 1_000_000, 4),
        "requested_resolution": int(settings["res"]),
        "grow": float(settings["grow"]),
        "feather": float(settings["feather"]),
        "padding": int(settings["padding"]),
        "denoise": float(settings["denoise"]),
        "blend": float(settings["blend"]),
        "tone_match": bool(settings.get("tone_match", True)),
    }


def _instrument_run(lc, original_run, report, adaptive=None, selection=None):
    def run(image, masks_per_frame, settings):
        report["image_size"] = [int(image.shape[2]), int(image.shape[1])]
        report["batch_frames"] = int(image.shape[0])
        report["settings"] = {k: settings[k] for k in
                              ("res", "grow", "feather", "padding", "denoise", "blend",
                               "tone_match", "cfg", "seed", "steps", "sampler_name", "scheduler")
                              if k in settings}
        if selection is not None:
            from .mr_detailer_selection import select_masks
            masks_per_frame, summaries = select_masks(image, masks_per_frame, **selection,
                capture=report.get("capture_crops", False), report=report)
            report["selection_frames"] = summaries
        if adaptive is not None:
            from .mr_adaptive_geometry import run_adaptive
            return run_adaptive(lc, image, masks_per_frame, settings, adaptive, report)
        frame = -1
        pending = {}
        def regions(masks, grow, feather, padding, w, h):
            nonlocal frame
            frame += 1
            pending.clear()
            actual = lc._regions(masks, grow, feather, padding, w, h)
            try:
                detected = [lc._box(m) for m in masks]
                entry = {"frame": frame, "detected_boxes": [list(map(int, b)) for b in detected if b is not None],
                         "regions": []}
                report["frames"].append(entry)
                for region, box in actual:
                    try:
                        row = _region_info(lc, masks, region, box, settings)
                        entry["regions"].append(row)
                        pending[id(region)] = (masks, row)
                    except Exception as exc:
                        entry["regions"].append({"crop_bbox": list(map(int, box)), "error": str(exc)})
            except Exception as exc:
                report["warnings"].append("Geometry measurement failed: " + str(exc))
            return actual
        # Keep LC's sampling loop exactly intact. Only the private copy of
        # its region-builder reference is intercepted.
        overrides = {"_regions": regions}
        if report.get("capture_crops") and callable(getattr(lc, "_inpaint_region", None)):
            from .mr_detailer_crops import capture_before, capture_after
            def redraw(frame, region, box, settings):
                masks, row = pending.get(id(region), ([], {}))
                capture_before(lc, frame, masks, region, box, settings, row, report,
                               tuple(row["diffusion_size"]) if row.get("diffusion_size") else None)
                out, soft = lc._inpaint_region(frame, region, box, settings)
                capture_after(out, box, row, report)
                return out, soft
            overrides["_inpaint_region"] = redraw
        out = _clone(original_run, **overrides)(image, masks_per_frame, settings)
        report["regions_processed"] = int(out[2])
        return out
    return run


def instrumented_method(instance, report, adaptive=None, selection=None):
    """Return a bound, privately instrumented detection method if compatible.

    Smart calls _run directly; Character calls I._run on its lc_inpaint module.
    Neither LC's module nor another instance is ever modified.
    """
    run_names = getattr(getattr(instance.run, "__func__", None), "__code__", None)
    if run_names is None:
        return None
    for name in ("_smart", "_one"):
        if name not in run_names.co_names:
            continue
        method = getattr(instance, name, None)
        if not isinstance(method, types.MethodType):
            continue
        function = method.__func__
        g = function.__globals__
        if name == "_smart" and "_run" in function.__code__.co_names and callable(g.get("_run")):
            lc = types.SimpleNamespace(**g)
            overrides = {"_run": _instrument_run(lc, lc._run, report, adaptive, selection)}
        elif name == "_one" and "I" in function.__code__.co_names and "_run" in function.__code__.co_names:
            lc = g.get("I")
            if lc is None or not hasattr(lc, "_run"):
                continue
            proxy = types.SimpleNamespace(**vars(lc))
            proxy._run = _instrument_run(lc, lc._run, report, adaptive)
            overrides = {"I": proxy}
        else:
            continue
        run = getattr(lc, "_run", None)
        if not isinstance(run, types.FunctionType) or "_regions" not in run.__code__.co_names:
            continue
        if not all(callable(getattr(lc, n, None)) for n in ("_regions", "_box", "_target")):
            continue
        if adaptive is not None:
            from .mr_adaptive_geometry import compatible
            if not compatible(lc):
                continue
        return name, types.MethodType(_clone(function, **overrides), instance)
    return None


def run_with_info(instance, kwargs, adaptive=None, capture_crops=False, selection_mask=None,
                  selection_mode="include", selection_overlap=.5, selection_empty_policy="skip"):
    report = {"schema": 1, "state": "executed", "detailer": type(instance).__name__,
              "detection_prompt": str(kwargs.get("prompt", "")), "frames": [], "warnings": [],
              "regions_processed": None, "capture_crops": bool(capture_crops)}
    if adaptive is not None:
        from .mr_adaptive_config import active
        report["policy"] = adaptive
        if not active(adaptive):
            adaptive = None
    selection = None if selection_mask is None else dict(selection_mask=selection_mask,
        mode=selection_mode, overlap=selection_overlap, empty_policy=selection_empty_policy)
    try:
        instrumented = instrumented_method(instance, report, adaptive, selection)
    except Exception as exc:
        instrumented = None
        report["warnings"].append("Could not attach geometry instrumentation: " + str(exc))
    if instrumented is None:
        if selection is not None:
            raise RuntimeError("Selection mask requires compatible LC detection hooks; refusing unrestricted detailing.")
        if adaptive is not None:
            raise RuntimeError("Adaptive detailer requires compatible LC region and redraw hooks; use fixed modes or update LC MaskMaker.")
        report["warnings"].append("LC geometry hooks unavailable for this installed version; original detailer used.")
    else:
        name, method = instrumented
        had_local = name in vars(instance)
        previous = vars(instance).get(name)
        setattr(instance, name, method)
    try:
        response = instance.run(**kwargs)
    finally:
        if instrumented is not None:
            if had_local:
                setattr(instance, name, previous)
            else:
                delattr(instance, name)
    if isinstance(response, dict):
        note = response.get("ui", {}).get("lc_inpaint_note", [])
        report["note"] = str(note[0]) if note else ""
    if report["regions_processed"] == 0:
        report["state"] = "skipped-regions" if any(f["regions"] for f in report["frames"]) else "no-regions"
    elif report["regions_processed"] is None:
        report["state"] = "geometry-unavailable"
    if report["state"] == "skipped-regions":
        count = sum(len(f["regions"]) for f in report["frames"])
        report["note"] = f"{count} planned regions skipped; image passed through."
        if isinstance(response, dict) and isinstance(response.get("ui"), dict):
            response = {**response, "ui": {**response["ui"], "lc_inpaint_note": [report["note"]]}}
    if report["regions_processed"] == 0 and any(f["detections"] for f in report.get("selection_frames", [])) and not any(f["selected_detections"] for f in report.get("selection_frames", [])):
        report["state"] = "selection-rejected"
        report["note"] = "All detections rejected by selection mask; image passed through."
        if isinstance(response, dict) and isinstance(response.get("ui"), dict):
            response = {**response, "ui": {**response["ui"], "lc_inpaint_note": [report["note"]]}}
    report.pop("_preview_directory", None)
    return response, json.dumps(report, ensure_ascii=False, indent=2)


def format_info(data):
    lines = [str(data.get("detailer", "Detailer")) + " · " + str(data.get("state", "unknown"))]
    if data.get("image_size"):
        lines.append("Image: %s × %s" % tuple(data["image_size"]))
    lines.append("Regions processed: " + str(data.get("regions_processed")))
    if data.get("policy"):
        p = data["policy"]
        lines.append(f"Geometry: {p['geometry_mode']} · Upscale: {p['upscale_mode']}")
        if p.get("region_grouping") == "pair_selected":
            lines.append("Grouping: pair selected detections")
        elif p.get("region_grouping") == "union_selected":
            lines.append("Grouping: union selected detections")
    if data.get("note"):
        lines.append(data["note"])
    for warning in data.get("warnings", []):
        lines.append("Warning: " + warning)
    def dims(value):
        return " × ".join(map(str, value)) if value else "unknown"
    def percent(value):
        return f"{value:.1%}" if value is not None else "unknown"
    for sel in data.get("selection_frames", []):
        lines.append(f"\nFrame {sel['frame']+1} selection: {sel['mode']} · overlap {percent(sel['minimum_overlap'])}")
        lines.append(f"  {sel['selected_detections']} / {sel['detections']} detections retained" + (" · empty mask, unrestricted" if sel["unrestricted"] else " · empty mask" if sel["empty"] else ""))
        for c in sel["components"]:
            lines.append(f"  Detection {c['detection']}, component {c['component']}: {percent(c['overlap'])} — " + ("accepted" if c["accepted"] else "rejected"))
        if sel.get("preview_warning"):
            lines.append("  " + sel["preview_warning"])
    for frame in data.get("frames", []):
        lines.append(f"\nFrame {frame['frame'] + 1} · {len(frame['detected_boxes'])} selected detections")
        for i, r in enumerate(frame["regions"], 1):
            lines.append(f"  Region {i}")
            if "error" in r:
                lines.append("    Geometry unavailable: " + r["error"])
                continue
            if r.get("grouping") == "paired":
                lines.append(f"    Paired region: {r['matched_detections']} detections; scale reference {r['scale_reference_feature_size']:g} px")
            if r.get("grouping") == "union":
                lines.append(f"    Union region: {r['matched_detections']} detections")
            if r.get("scale_reference") == "largest_component":
                lines.append(f"    Native components: {len(r['components'])} · scale reference {r['scale_reference_feature_size']:g} px")
                for c in r["components"]:
                    lines.append("      " + dims(_size(c["bbox"])) + f" ({c['pixels']} mask pixels)")
            if r.get("crop_margins") is not None:
                lines.append("    Crop margins L/T/R/B: " + " / ".join(map(str, r["crop_margins"])) + " px")
            if "repaint_ring" in r:
                lines.append(f"    Repaint ring: {r['repaint_ring']} px")
                lines.append("    Feather / repaint mean mask: " + percent(r["feather_mask_occupancy"]) + " / " + percent(r["repaint_mask_occupancy"]))
            if r.get("preview_warning"):
                lines.append("    " + r["preview_warning"])
            if r.get("status") == "skipped":
                lines.extend(["    Native feature: " + dims(r["native_size"]),
                              "    Padded crop: " + dims(r["crop_size"]),
                              "    SKIPPED: " + r["skip_reason"]])
                continue
            if r.get("target_occupancy") is not None:
                lines.append("    Target bbox occupancy: " + percent(r["target_occupancy"]))
            lines.extend([
                "    Native feature: " + dims(r["native_size"]),
                "    Padded crop: " + dims(r["crop_size"]),
                "    Bbox / mask occupancy: " + percent(r["native_bbox_occupancy"]) + " / " + percent(r["native_mask_occupancy"]),
                "    Grown mask occupancy: " + percent(r["grown_mask_occupancy"]),
                "    Diffusion: " + dims(r["diffusion_size"]) + f" ({r['diffusion_megapixels']:.2f} MP)",
                f"    Linear upscale: {r['linear_scale']:.2f}× (x {r['scale_x']:.2f}, y {r['scale_y']:.2f})",
                f"    Requested resolution: {r['requested_resolution']}",
                f"    Grow / feather / padding: {r['grow']:g} / {r['feather']:g} / {r['padding']}",
                f"    Denoise / blend: {r['denoise']:g} / {r['blend']:g} · Tone match: {r['tone_match']}",
            ])
    return "\n".join(lines)


class MRDetailerInfo:
    """Removable output viewer with an optional lazy bypass."""
    OUTPUT_NODE = True
    CATEGORY = "Image Utils / MR Lazy Detailers"
    FUNCTION = "show"
    RETURN_TYPES = ()
    DESCRIPTION = ("Connect info from an MR Lazy Detailer. Native detailer bypass returns "
                   "a skipped report; viewer bypass can remain disconnected. With an external "
                   "KJ Lazy Switch, connect the same bypass Boolean to this viewer. "
                   "The report can be cached.")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"enabled": ("BOOLEAN", {"default": True})},
                "optional": {"info": ("STRING", {"forceInput": True, "lazy": True}),
                             "bypass": ("BOOLEAN", {"forceInput": True})},
                "hidden": {"unique_id": "UNIQUE_ID", "dynprompt": "DYNPROMPT"}}

    def check_lazy_status(self, enabled=True, info=None, bypass=False,
                          unique_id=None, dynprompt=None):
        if not enabled or bypass or info is not None:
            return []
        if dynprompt is not None and unique_id is not None:
            if "info" not in dynprompt.get_node(str(unique_id)).get("inputs", {}):
                return []
        return ["info"]

    def show(self, enabled=True, info=None, bypass=False, **kwargs):
        if not enabled or bypass:
            text, raw = ("Disabled" if not enabled else "Skipped (bypass)"), ""
        elif info is None:
            text, raw = "Connect a detailer info output.", ""
        else:
            raw = info
            try:
                text = format_info(json.loads(info))
            except (ValueError, TypeError, KeyError, AttributeError):
                text = "Unrecognized report; see raw JSON."
        return {"ui": {"mr_detailer_info": [{"text": text, "json": raw}]}, "result": ()}
