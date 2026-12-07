"""Opt-in crop diagnostics. Save bounded previews to ComfyUI's temp directory.

No extra detector, VAE or diffusion pass. Mask previews reproduce the LC redraw
kernel's mask operations using its installed helpers. The final crop is sampled
from the actual composited output, not an approximation of the decoded patch.
"""
import uuid
from pathlib import Path

MAX_REGIONS = 16
MAX_EDGE = 1024
COLOURS = {"native": (40, 220, 120), "grown": (255, 190, 40),
           "feather": (50, 170, 255), "repaint": (240, 80, 180)}


def _array(value):
    import numpy as np
    if hasattr(value, "detach"):
        value = value.detach().float().cpu().numpy()
    return np.asarray(value)


def rgb_image(value):
    import numpy as np
    from PIL import Image
    a = _array(value)
    return Image.fromarray(np.rint(np.clip(a, 0, 1) * 255).astype("uint8"))


def margins(native, crop):
    if native is None:
        return None
    return [native[0]-crop[0], native[1]-crop[1],
            crop[2]-native[2], crop[3]-native[3]]


def mask_overlay(image, mask, colour, bbox=None):
    import numpy as np
    from PIL import Image, ImageDraw
    a = np.asarray(image, dtype=np.float32)
    m = np.clip(_array(mask), 0, 1)[..., None] * .52
    out = Image.fromarray(np.rint(a * (1-m) + np.asarray(colour)*m).astype("uint8"))
    if bbox is not None:
        x1,y1,x2,y2 = bbox
        ImageDraw.Draw(out).rectangle((x1,y1,x2-1,y2-1), outline=colour, width=1)
    return out


def _save(image, directory, key):
    from PIL import Image
    image = image.copy()
    image.thumbnail((MAX_EDGE, MAX_EDGE), Image.Resampling.LANCZOS)
    filename = key + ".png"
    image.save(directory / filename)
    return {"filename": filename, "subfolder": directory.name, "type": "temp",
            "preview_size": list(image.size)}


def _directory(report):
    import folder_paths
    if "_preview_directory" not in report:
        directory = Path(folder_paths.get_temp_directory()) / ("mr-detailer-" + uuid.uuid4().hex)
        directory.mkdir(parents=True, exist_ok=False)
        report["_preview_directory"] = str(directory)
    return Path(report["_preview_directory"])


def capture_before(lc, frame, masks, region, box, settings, row, report, target=None):
    if not report.get("capture_crops"):
        return
    if report.get("preview_count", 0) >= MAX_REGIONS:
        row["preview_warning"] = "Preview limit reached (16 regions per detailer run)."
        return
    try:
        x1,y1,x2,y2 = map(int,box)
        crop = frame[:,y1:y2,x1:x2,:3]
        image = rgb_image(crop[0])
        import numpy as np
        from PIL import ImageDraw
        native = np.zeros((y2-y1,x2-x1), dtype=np.float32)
        grown = region[y1:y2,x1:x2]
        for mask in masks:
            part = _array(mask[y1:y2,x1:x2])
            if np.any((part > .5) & (_array(grown) > .5)):
                native = np.maximum(native, part)
        bbox = row.get("native_bbox")
        local = [bbox[0]-x1,bbox[1]-y1,bbox[2]-x1,bbox[3]-y1] if bbox else None
        index = report.get("preview_count",0)
        report["preview_count"] = index+1
        directory = _directory(report)
        prefix = "region-%02d-" % index
        views = row["previews"] = {}
        def save(key, img):
            views[key] = _save(img,directory,prefix+key)
        save("original",image)
        outlined = image.copy()
        if local:
            ImageDraw.Draw(outlined).rectangle((local[0],local[1],local[2]-1,local[3]-1),
                                              outline=COLOURS["native"],width=1)
        for b in ([c["bbox"] for c in row.get("components", [])] or row.get("individual_native_boxes", [])):
            ImageDraw.Draw(outlined).rectangle((b[0]-x1,b[1]-y1,b[2]-x1-1,b[3]-y1-1),
                                              outline=(255,220,80),width=1)
        if row.get("scale_reference") == "largest_component":
            b = row["scale_reference_bbox"]
            ImageDraw.Draw(outlined).rectangle((b[0]-x1,b[1]-y1,b[2]-x1-1,b[3]-y1-1), outline=(80,200,255), width=1)
        save("bbox",outlined)
        save("native",mask_overlay(image,native,COLOURS["native"],local))
        save("grown",mask_overlay(image,grown,COLOURS["grown"]))
        # Identical crop-local operations to LC _inpaint_region. This does
        # not consume noise or modify any tensor used by the actual sampler.
        rc = grown.unsqueeze(0).unsqueeze(0)
        soft = lc.blur(rc, settings["feather"])[0,0].clamp(0,1)
        ring = lc._ring(settings["feather"])
        repaint = lc.blur(lc.grow(rc,ring),max(1.,settings["feather"]*.5))[0,0].clamp(0,1)
        repaint = lc.torch.maximum(repaint,soft)
        alpha = soft * settings["blend"]
        row["repaint_ring"] = int(ring)
        row["feather_mask_occupancy"] = float(_array(soft).mean())
        row["repaint_mask_occupancy"] = float(_array(repaint).mean())
        row["blend_mask_occupancy"] = float(_array(alpha).mean())
        save("feather",mask_overlay(image,soft,COLOURS["feather"]))
        save("repaint",mask_overlay(image,repaint,COLOURS["repaint"]))
        save("blend",rgb_image(alpha))
        if target is not None:
            tw,th = target
            up = lc.comfy.utils.common_upscale(crop.movedim(-1,1),tw,th,"lanczos","disabled").movedim(1,-1).clamp(0,1)
            save("upscaled",rgb_image(up[0]))
        row["_preview_prefix"] = prefix
    except Exception as exc:
        row["preview_warning"] = "Crop capture incomplete: " + str(exc)


def capture_after(frame, box, row, report):
    prefix = row.pop("_preview_prefix",None)
    if prefix is None:
        return
    try:
        x1,y1,x2,y2 = map(int,box)
        row["previews"]["composited"] = _save(rgb_image(frame[0,y1:y2,x1:x2,:3]),
                                             _directory(report),prefix+"composited")
    except Exception as exc:
        row["preview_warning"] = "Final crop capture failed: " + str(exc)
