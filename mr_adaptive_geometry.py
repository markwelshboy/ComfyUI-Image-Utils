"""Adaptive region orchestration; reuse LC mask operations and redraw kernel."""
from .mr_adaptive_config import mask_parameters, padded_crop, target_size
from .mr_detailer_info import _clone, _region_info, _union_box


def _native_box(lc, masks):
    return _union_box([list(map(int,b)) for m in masks if (b := lc._box(m)) is not None])


def component_boxes(mask, native):
    """8-connected native mask components, ordered by foreground pixel area.

    Work only inside the native bbox. Labels are diagnostic geometry only;
    never fill holes, remove components or change the original masks.
    """
    import numpy as np
    from scipy import ndimage
    x1,y1,x2,y2 = native
    part = mask[y1:y2,x1:x2]
    if hasattr(part, "detach"):
        part = part.detach().float().cpu().numpy()
    labels, count = ndimage.label(np.asarray(part) > .5, structure=np.ones((3,3), dtype=bool))
    areas = np.bincount(labels.ravel(), minlength=count+1)
    components = []
    for label, slices in enumerate(ndimage.find_objects(labels), 1):
        if slices is None:
            continue
        y,x = slices
        components.append({"bbox":[x1+x.start,y1+y.start,x1+x.stop,y1+y.stop],
                           "pixels":int(areas[label])})
    return sorted(components,key=lambda c:(-c["pixels"],c["bbox"]))


def adaptive_regions(lc, masks, settings, p, w, h):
    if p["geometry_mode"] == "fixed":
        for region, box in lc._regions(masks, settings["grow"], settings["feather"], settings["padding"], w, h):
            matched = [m for m in masks if bool(((m > .5) & (region > .5)).any())]
            yield region, box, matched, dict(settings)
        return
    groups = [[m] for m in masks if lc._box(m) is not None]
    paired = p.get("region_grouping") == "pair_selected" and len(groups) == 2
    union_selected = p.get("region_grouping") == "union_selected"
    if union_selected and groups:
        groups = [[m for group in groups for m in group]]
    elif paired:
        groups = [groups[0] + groups[1]]
    def prepare(group):
        native = _native_box(lc, group)
        union = group[0]
        for m in group[1:]:
            union = lc.torch.maximum(union, m)
        mode = p.get("scale_reference", "auto")
        if mode == "auto":
            mode = "largest_component" if union_selected else ("largest_detection" if paired else "combined_bbox")
        components = component_boxes(union,native) if mode == "largest_component" else []
        if mode == "largest_component":
            basis = components[0]["bbox"] if components else native
        elif mode == "largest_detection":
            basis = max((lc._box(m) for m in group), key=lambda b: (b[2]-b[0])*(b[3]-b[1]))
        else:
            basis = native
        grow, feather = mask_parameters(basis, settings, p)
        items = lc._regions([union], grow, feather, 0, w, h)
        if not items:
            return None
        region, support = items[0]
        # Negative grow must not crop away the original feature's context.
        support = _union_box([native, support])
        crop, padding = padded_crop(native, support, w, h, p)
        return region, support, crop, dict(settings, grow=grow, feather=feather, padding=padding,
                                          mr_paired=paired, mr_union_selected=union_selected,
                                          mr_scale_bbox=list(map(int,basis)), mr_scale_reference=mode,
                                          mr_components=components)
    # Merge support intersections, not mere context intersections; rebuild
    # the union geometry on each merge using its new native dimensions.
    while True:
        prepared = [(group, prepare(group)) for group in groups]
        prepared = [(group, plan) for group, plan in prepared if plan is not None]
        groups = [group for group, _ in prepared]
        pair = next(((i,j) for i in range(len(prepared)) for j in range(i+1,len(prepared))
                     if lc._touch(prepared[i][1][1], prepared[j][1][1])), None)
        if pair is None:
            break
        i,j = pair
        groups[i] += groups.pop(j)
    for group, (region, support, crop, effective) in prepared:
        yield region, crop, group, effective


def run_adaptive(lc, image, masks_per_frame, settings, p, report):
    from types import SimpleNamespace
    from .mr_adaptive_config import feature_size
    h,w = int(image.shape[1]),int(image.shape[2])
    frames, fmasks, done = [], [], 0
    for i, masks in enumerate(masks_per_frame):
        frame = image[i:i+1].float().cpu()
        fmask = lc.torch.zeros(h,w)
        entry = {"frame":i,"detected_boxes":[list(map(int,b)) for m in masks if (b:=lc._box(m)) is not None],"regions":[]}
        report["frames"].append(entry)
        if p.get("region_grouping") == "pair_selected" and len(entry["detected_boxes"]) > 2:
            report.setdefault("warnings", []).append(f"Frame {i+1}: pair_selected expects two selected detections; using normal region grouping.")
        for region, box, group, effective in adaptive_regions(lc,masks,settings,p,w,h):
            x1,y1,x2,y2 = box
            cw,ch = x2-x1,y2-y1
            native = _native_box(lc,group) or list(map(int,lc._box(region)))
            basis = effective.get("mr_scale_bbox", native)
            target, reason = target_size(cw,ch,basis,p,lc.SNAP,settings["res"])
            # Report skipped geometry too, without claiming that diffusion ran.
            diag_lc = SimpleNamespace(_box=lc._box,_target=lambda *_: target or (cw,ch))
            row = _region_info(diag_lc,group,region,box,effective)
            row["native_feature_size"] = round(feature_size(native),2)
            row["scale_reference_feature_size"] = round(feature_size(basis),2)
            row["grouping"] = "union" if effective.get("mr_union_selected") else ("paired" if effective.get("mr_paired") else "normal")
            row["scale_reference"] = effective.get("mr_scale_reference", "combined_bbox")
            row["scale_reference_bbox"] = list(map(int,basis))
            row["components"] = effective.get("mr_components", [])
            row["individual_native_boxes"] = [list(map(int,lc._box(m))) for m in group if lc._box(m) is not None]
            row["target_occupancy"] = p["target_occupancy"] if p["geometry_mode"] == "adaptive" else None
            row["status"] = "skipped" if reason else "processed"
            if reason:
                row.update(skip_reason=reason,diffusion_size=None,diffusion_megapixels=None,linear_scale=None,scale_x=None,scale_y=None)
            entry["regions"].append(row)
            if report.get("capture_crops"):
                from .mr_detailer_crops import capture_before, capture_after
                capture_before(lc, frame, group, region, box, effective, row, report, target)
            if reason:
                row.pop("_preview_prefix", None)
                continue
            lc.comfy.model_management.throw_exception_if_processing_interrupted()
            # Instance-local clone, using exact aligned dimensions rather than
            # recomputing a scalar resolution that might violate the scale cap.
            redraw = _clone(lc._inpaint_region, _target=lambda *_:target)
            frame,soft = redraw(frame,region,box,effective)
            if report.get("capture_crops"):
                capture_after(frame, box, row, report)
            fmask = lc.torch.maximum(fmask,soft)
            done += 1
        frames.append(frame)
        fmasks.append(fmask)
    report["regions_processed"] = done
    return lc.torch.cat(frames,0),lc.torch.stack(fmasks,0),done


def compatible(lc):
    import types
    fn = getattr(lc,"_inpaint_region",None)
    return (isinstance(fn,types.FunctionType) and "_target" in fn.__code__.co_names
            and all(hasattr(lc,k) for k in ("SNAP","torch","comfy","_touch","_regions","_box"))
            and isinstance(lc.SNAP,int) and lc.SNAP>0)
