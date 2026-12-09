"""Select native LC detections without clipping accepted anatomical masks."""
import math


def array(value):
    import numpy as np
    if hasattr(value, "detach"):
        value = value.detach().float().cpu().numpy()
    return np.asarray(value)


def select_masks(image, masks_per_frame, selection_mask, mode="include",
                 overlap=.5, empty_policy="skip", capture=False, report=None):
    import numpy as np
    from PIL import Image
    from scipy import ndimage
    if mode not in ("include", "exclude") or empty_policy not in ("skip", "unrestricted"):
        raise ValueError("Invalid detailer selection mode or empty-mask policy.")
    if not math.isfinite(overlap) or not 0 < overlap <= 1:
        raise ValueError("Selection overlap must be greater than zero and at most one.")
    b,h,w = map(int,image.shape[:3])
    selection = array(selection_mask)
    if selection.ndim == 2:
        selection = selection[None]
    if selection.ndim != 3 or not selection.size or selection.shape[0] not in (1,b):
        raise ValueError("Selection mask must be [H,W] or [B,H,W], with one mask or one per image.")
    if not np.isfinite(selection).all():
        raise ValueError("Selection mask contains non-finite values.")
    selected, summaries = [], []
    for i,masks in enumerate(masks_per_frame):
        roi = selection[0 if len(selection)==1 else i] > .5
        empty = not roi.any()
        if not empty and abs((roi.shape[1]/roi.shape[0])/(w/h)-1) > .01:
            raise ValueError("Selection mask aspect ratio differs from the detailer image; align mask and image first.")
        if roi.shape != (h,w):
            roi = np.asarray(Image.fromarray(roi.astype("uint8")).resize((w,h),Image.Resampling.NEAREST)) > 0
        empty = not roi.any()
        unrestricted = empty and empty_policy == "unrestricted"
        accepted, rows = [], []
        for j,mask in enumerate(masks):
            a = array(mask)
            if a.shape != (h,w):
                raise ValueError("Native detection mask does not match detailer image dimensions.")
            ys,xs = np.where(a > .5)
            if not len(xs):
                continue
            x1,y1,x2,y2 = int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1
            # A detector may return both eyes (or different people) in one mask.
            # Filter native connected components, retaining their full shape.
            part = a[y1:y2,x1:x2] > .5
            labels,n = ndimage.label(part,structure=np.ones((3,3),dtype=bool))
            keep = []
            local_roi = roi[y1:y2,x1:x2]
            for label,sl in enumerate(ndimage.find_objects(labels),1):
                if sl is None:
                    continue
                yy,xx = sl
                component = labels[sl] == label
                pixels = int(component.sum())
                fraction = float((component & local_roi[sl]).sum()) / pixels
                take = unrestricted or (fraction >= overlap if mode=="include" else fraction < overlap)
                if take:
                    keep.append(label)
                rows.append(dict(detection=j+1,component=label,
                    bbox=[x1+xx.start,y1+yy.start,x1+xx.stop,y1+yy.stop],
                    pixels=pixels,overlap=round(fraction,6),accepted=bool(take)))
            if len(keep)==n:
                accepted.append(mask)
            elif keep:
                # LC supplies binary native masks. Preserve selected components
                # rather than intersecting them with the hand-painted ROI.
                gate = np.zeros((h,w),dtype=np.float32)
                gate[y1:y2,x1:x2] = np.isin(labels,keep)
                accepted.append(mask * (mask.new_tensor(gate) if hasattr(mask,"new_tensor") else gate))
        summary = dict(frame=i,mode=mode,minimum_overlap=overlap,empty_policy=empty_policy,
                       empty=bool(empty),unrestricted=bool(unrestricted),detections=len(masks),
                       selected_detections=len(accepted),components=rows)
        if capture and report is not None and i < 16:
            try:
                from .mr_detailer_crops import rgb_image, mask_overlay, _directory, _save
                from PIL import ImageDraw
                base=rgb_image(image[i,:,:,:3])
                preview=mask_overlay(base,roi,(60,160,255))
                draw=ImageDraw.Draw(preview)
                for row in rows:
                    x1,y1,x2,y2=row["bbox"]
                    draw.rectangle((x1,y1,x2-1,y2-1),
                        outline=(50,230,110) if row["accepted"] else (255,80,80),
                        width=max(1,round(max(w,h)/500)))
                summary["previews"]={"selection":_save(preview,_directory(report),f"selection-{i:03d}")}
            except Exception as exc:
                summary["preview_warning"]="Selection preview unavailable: "+str(exc)
        summaries.append(summary)
        selected.append(accepted)
    return selected,summaries
