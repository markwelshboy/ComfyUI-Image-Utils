"""Non-output adapters for LoneCat MaskMaker's pipe detailers.

The original LoneCat nodes remain untouched and registered under their original
IDs. Resolve the upstream class when ComfyUI requests INPUT_TYPES (or execution)
rather than at module import time, so custom-node load order is irrelevant.
"""
from __future__ import annotations

from .mr_detailer_info import run_with_info
from .mr_adaptive_config import policy
from .mr_pipe_image_replace import _lc_image_tag
import json

EXPECTED_RETURNS = ("LC_PIPE", "IMAGE", "MASK")
LAZY_OVERRIDES = ("model", "vae", "positive", "inpaint_positive", "negative", "elements", "adaptive_config", "selection_mask")


def _bypass_result(pipe, image, name):
    """Return unchanged pixels and no new protection, without invoking LC."""
    import torch
    if not isinstance(pipe, dict):
        raise ValueError("MR detailer bypass requires an LC_PIPE dictionary.")
    source = image if image is not None else pipe.get("image")
    if source is None or len(getattr(source, "shape", ())) != 4:
        raise ValueError("MR detailer bypass requires an IMAGE in the pipe or image input.")
    out = pipe
    if source is not pipe.get("image"):
        out = dict(pipe)
        out["image"] = source
        # A separately wired image wins, as in LC. Keep only metadata that
        # is already valid for the replacement; never blindly retag masks.
        tag = _lc_image_tag(source)
        for key in ("lc_protect", "lc_found"):
            entry = out.get(key)
            if entry is not None and (not isinstance(entry, dict) or entry.get("tag") != tag):
                out.pop(key, None)
    b, h, w = map(int, source.shape[:3])
    mask = torch.zeros((b, h, w), dtype=torch.float32, device="cpu")
    note = "Skipped (native bypass); image and pipe passed through."
    info = json.dumps({"schema": 1, "state": "bypassed", "detailer": name,
                       "image_size": [w, h], "batch_frames": b, "regions_processed": 0,
                       "frames": [], "warnings": [], "note": note}, indent=2)
    return {"ui": {"images": [], "lc_inpaint": [], "lc_inpaint_note": [note]},
            "result": (out, source, mask, info)}



def _upstream(node_id):
    try:
        import nodes  # ComfyUI node registry; available after custom-node loading
    except ImportError as exc:
        raise RuntimeError(
            "MR lazy detailers require ComfyUI and the installed LC MaskMaker pack."
        ) from exc
    candidate = nodes.NODE_CLASS_MAPPINGS.get(node_id)
    if candidate is None:
        raise RuntimeError(
            f"Missing LoneCat node {node_id}. Install/update "
            "lonecatone23/ComfyUI_LC_MaskMaker_nodes and restart ComfyUI."
        )
    if tuple(getattr(candidate, "RETURN_TYPES", ())) != EXPECTED_RETURNS:
        raise RuntimeError(
            f"LoneCat {node_id} changed RETURN_TYPES; MR adapter expected "
            f"{EXPECTED_RETURNS}. Update the adapter before using it."
        )
    if not callable(getattr(candidate, "run", None)):
        raise RuntimeError(f"LoneCat {node_id} no longer exposes run().")
    schema = candidate.INPUT_TYPES()
    if "pipe" not in schema.get("required", {}):
        raise RuntimeError(
            f"LoneCat {node_id} no longer accepts a required LC_PIPE input."
        )
    return candidate


class _MRLazyLCPipeAdapter:
    """Delegate execution to the unmodified LoneCat node only if requested.

    A distinct OUTPUT_NODE=False ComfyUI node ID is essential: merely wrapping
    a standalone original OUTPUT_NODE=True instance in a Lazy Switch would
    not prevent it from running as an independent execution root.
    """

    ORIGINAL_NODE = ""
    OUTPUT_NODE = False
    CATEGORY = "Image Utils / MR Lazy Detailers"
    FUNCTION = "run"
    RETURN_TYPES = EXPECTED_RETURNS + ("STRING",)
    RETURN_NAMES = ("pipe", "image", "mask", "info")
    DESCRIPTION = (
        "LoneCat pipe detailer with optional native bypass. True passes through "
        "the input image and pipe without detection or diffusion. Optional model "
        "and conditioning overrides are lazy. Existing KJ switches remain compatible."
    )

    @classmethod
    def INPUT_TYPES(cls):
        # ComfyUI normally builds schemas after registering all custom packs.
        # A minimal schema on missing dependency allows other Image Utils nodes
        # to keep loading; run() then emits an actionable error.
        try:
            schema = _upstream(cls.ORIGINAL_NODE).INPUT_TYPES()
        except RuntimeError:
            schema = {"required": {"pipe": ("LC_PIPE",)}, "optional": {"image": ("IMAGE",)}}
        optional = dict(schema.get("optional", {}))
        optional["adaptive_config"] = ("STRING", {"forceInput": True, "tooltip": "Optional MR Adaptive Configuration; unconnected preserves original LC fixed behavior."})
        optional["selection_mask"] = ("MASK", {"forceInput": True, "tooltip": "White selects detected objects (or excludes them in exclude mode). Unconnected = unrestricted."})
        for key in LAZY_OVERRIDES:
            if key in optional:
                definition = optional[key]
                optional[key] = (definition[0], {**(definition[1] if len(definition) > 1 else {}), "lazy": True})
        optional["capture_crops"] = ("BOOLEAN", {"default": False, "tooltip": "Capture bounded crop and mask previews for MR Detailer Info. Debug only."})
        optional["bypass"] = ("BOOLEAN", {"forceInput": True, "default": False,
                              "tooltip": "True skips this detailer and returns the incoming pipe and image."})
        optional["selection_mode"] = (["include", "exclude"], {"default": "include"})
        optional["selection_overlap"] = ("FLOAT", {"default": .5, "min": .01, "max": 1., "step": .05})
        optional["selection_empty_policy"] = (["skip", "unrestricted"], {"default": "skip", "tooltip": "Empty include mask selects nothing by default. Unrestricted allows absent sidecar masks to process normally."})
        return {**schema, "optional": optional, "hidden": {**schema.get("hidden", {}),
                "mr_unique_id": "UNIQUE_ID", "mr_dynprompt": "DYNPROMPT"}}

    def check_lazy_status(self, bypass=False, mr_unique_id=None, mr_dynprompt=None, **kwargs):
        if bypass:
            return []
        # Request only linked optional inputs; unconnected sockets retain
        # their original LC fallback semantics.
        if mr_dynprompt is None or mr_unique_id is None:
            return [k for k in LAZY_OVERRIDES if k in kwargs and kwargs[k] is None]
        inputs = mr_dynprompt.get_node(str(mr_unique_id)).get("inputs", {})
        return [k for k in LAZY_OVERRIDES if k in inputs and kwargs.get(k) is None]

    @classmethod
    def VALIDATE_INPUTS(cls, sam3_model=None):
        upstream = _upstream(cls.ORIGINAL_NODE)
        validator = getattr(upstream, "VALIDATE_INPUTS", None)
        return validator(sam3_model=sam3_model) if validator else True

    def run(self, bypass=False, mr_unique_id=None, mr_dynprompt=None, capture_crops=False, selection_mask=None,
            selection_mode="include", selection_overlap=.5, selection_empty_policy="skip", **kwargs):
        if bypass:
            return _bypass_result(kwargs.get("pipe"), kwargs.get("image"), self.ORIGINAL_NODE)
        upstream = _upstream(self.ORIGINAL_NODE)
        if getattr(self, "_upstream_class", None) is not upstream:
            self._upstream_instance = upstream()
            self._upstream_class = upstream
        raw = kwargs.pop("adaptive_config", None)
        response, info = run_with_info(self._upstream_instance, kwargs, policy(raw) if raw is not None else None, capture_crops=capture_crops,
            selection_mask=selection_mask, selection_mode=selection_mode,
            selection_overlap=selection_overlap, selection_empty_policy=selection_empty_policy)
        if isinstance(response, dict):
            response = {**response, "result": tuple(response["result"]) + (info,)}
        else:
            response = tuple(response) + (info,)
        # LoneCat's custom frontend understands lc_inpaint. Standard ComfyUI
        # IMAGE preview handling expects images; provide both keys so the MR
        # node still shows a result with only the stock frontend installed.
        if isinstance(response, dict) and isinstance(response.get("ui"), dict):
            ui = dict(response["ui"])
            if "images" not in ui and isinstance(ui.get("lc_inpaint"), list):
                after = ui["lc_inpaint"]
                if after:
                    ui["images"] = after[-1:]
            return {**response, "ui": ui}
        return response


class MRLazySmartDetailerPipe(_MRLazyLCPipeAdapter):
    ORIGINAL_NODE = "LCSmartInpaintPipe"


class MRLazyCharacterDetailerPipe(_MRLazyLCPipeAdapter):
    ORIGINAL_NODE = "LCCharacterDetailerPipe"
