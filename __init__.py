"""Generic ComfyUI image-sidecar and conditional control nodes.

A standard ComfyUI STRING connection accepts shootthesound's Sequential Image
Loader's 'file_path' output. Everything runs against the Python backend's
filesystem, including when the backend is hosted on a pod.

This package deliberately has no frontend-JavaScript/socket monkeypatching.
Its output types are always stable when the JSON schema changes.
"""
from .sidecar import (
    read_sidecar, typed_field, has_tag, conditional_prompt,
    append_processing_event, validate_document, load_document
)

CATEGORY = "Image Utils / Sidecars"


class ImageUtilsSidecarLoader:
    """Load a sibling JSON sidecar given an absolute image filename."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {"image_path": ("STRING", {
            "forceInput": True, "tooltip": "Absolute file_path from Sequential Image Loader."
        })}}

    RETURN_TYPES = ("STRING", "BOOLEAN", "STRING")
    RETURN_NAMES = ("json", "exists", "sidecar_path")
    FUNCTION = "load"
    CATEGORY = CATEGORY

    def load(self, image_path):
        import json
        document, exists, path = read_sidecar(image_path)
        return json.dumps(document, ensure_ascii=False), exists, path


class ImageUtilsJsonFieldExtractor:
    """One JSON path with fixed typed outputs and a found flag."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "json": ("STRING", {"forceInput": True}),
            "field_path": ("STRING", {"default": "controls.eye_detailer.enabled"}),
            "default_string": ("STRING", {"default": ""}),
            "default_boolean": ("BOOLEAN", {"default": False}),
            "default_int": ("INT", {"default": 0, "min": -2147483647, "max": 2147483647}),
            "default_float": ("FLOAT", {"default": 0.0, "min": -1000000.0, "max": 1000000.0}),
        }}

    RETURN_TYPES = ("STRING", "BOOLEAN", "INT", "FLOAT", "BOOLEAN")
    RETURN_NAMES = ("text", "boolean", "integer", "number", "found")
    FUNCTION = "extract"
    CATEGORY = CATEGORY

    def extract(self, json, field_path, default_string="", default_boolean=False,
                default_int=0, default_float=0.0):
        return typed_field(json, field_path, default_string, default_boolean,
                           default_int, default_float)


class ImageUtilsJsonTagChecker:
    """Check whether the 'tags' array contains a specific condition."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "json": ("STRING", {"forceInput": True}),
            "tag": ("STRING", {"default": "eyes-closed"}),
        }}

    RETURN_TYPES = ("BOOLEAN",)
    RETURN_NAMES = ("has_tag",)
    FUNCTION = "check"
    CATEGORY = CATEGORY

    def check(self, json, tag):
        return (has_tag(json, tag),)


class ImageUtilsConditionalPrompt:
    """Return a fully formed prompt, avoiding Any Switch None/empty semantics."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "default_prompt": ("STRING", {"forceInput": True,
                                           "tooltip": "Connect your existing default text prompt."}),
            "override_prompt": ("STRING", {"default": "Closed eyelids, natural lashes, no iris",
                                            "multiline": True}),
            "condition": ("BOOLEAN", {"forceInput": True}),
        }}

    RETURN_TYPES = ("STRING", "BOOLEAN")
    RETURN_NAMES = ("prompt", "using_override")
    FUNCTION = "select"
    CATEGORY = CATEGORY

    def select(self, default_prompt, override_prompt, condition):
        return conditional_prompt(default_prompt, override_prompt, condition)



class ImageUtilsPolygonMaskExtractor:
    """Expose mask, mask_present and AnyPaint prompt from sidecar polygons."""

    CATEGORY = CATEGORY
    FUNCTION = "extract"
    RETURN_TYPES = ("MASK", "BOOLEAN", "STRING")
    RETURN_NAMES = ("mask", "mask_present", "prompt")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",),
            "sidecar_json": ("STRING", {"forceInput": True}),
            "mask_name": ("STRING", {"default": "anypaint"}),
        }}

    def extract(self, image, sidecar_json, mask_name="anypaint"):
        import numpy as np
        import torch
        from .polygon_mask import make_polygon_image
        shape = tuple(image.shape)
        if len(shape) != 4 or shape[0] < 1 or shape[3] not in (1, 3, 4):
            raise ValueError("Expected ComfyUI IMAGE [batch, height, width, channels].")
        mask, present, text = make_polygon_image(
            sidecar_json, mask_name, int(shape[2]), int(shape[1]))
        pixels = np.asarray(mask, dtype=np.float32) / 255.0
        data = torch.from_numpy(pixels.copy()).unsqueeze(0).repeat(int(shape[0]), 1, 1)
        return data, present, text


class ImageUtilsSidecarInitialize:
    """Capture *resolved* runtime generation text and seed in a canonical record."""

    CATEGORY = CATEGORY
    FUNCTION = "initialize"
    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("sidecar_json",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "positive_prompt": ("STRING", {"forceInput": True,
                                          "tooltip": "Connect the actual resolved prompt STRING sent to your text encoder."}),
        }, "optional": {
            "negative_prompt": ("STRING", {"default": "", "multiline": True}),
            "seed": ("INT", {"default": -1, "min": -1, "max": 0xffffffffffffffff}),
            "model_name": ("STRING", {"default": ""}),
            "settings_json": ("STRING", {"default": "{}", "multiline": True}),
        }}

    def initialize(self, positive_prompt, negative_prompt="", seed=-1,
                   model_name="", settings_json="{}"):
        import json
        from .save_naming import new_generation_document
        record = new_generation_document(positive_prompt, negative_prompt, seed,
                                         model_name, settings_json)
        return (json.dumps(record, ensure_ascii=False),)


class ImageUtilsAppendProcessingEvent:
    """Record the actual prompt chosen by the detailer, without losing origin."""

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "sidecar_json": ("STRING", {"forceInput": True}),
            "stage": ("STRING", {"default": "eye-detailer"}),
            "actual_prompt": ("STRING", {"forceInput": True}),
            "settings_json": ("STRING", {"default": "{}", "multiline": True}),
        }, "optional": {
            "input_image_path": ("STRING", {"forceInput": True}),
            "seed": ("INT", {"default": -1, "min": -1, "max": 0xffffffffffffffff}),
        }}

    RETURN_TYPES = ("STRING",)
    RETURN_NAMES = ("sidecar_json",)
    FUNCTION = "append"
    CATEGORY = CATEGORY

    def append(self, sidecar_json, stage, actual_prompt, settings_json="{}",
               input_image_path="", seed=-1):
        import json
        doc = append_processing_event(
            sidecar_json, stage=stage, actual_prompt=actual_prompt,
            settings_json=settings_json, input_image_path=input_image_path, seed=seed)
        return (json.dumps(doc, ensure_ascii=False),)


class ImageUtilsSaveImageWithSidecar:
    """Save images, external/embedded sidecars and optional accumulated protection.

    All original inputs, node ID and default filenames remain compatible.
    New template/directory inputs are optional and opt-in.
    """
    OUTPUT_NODE = True
    CATEGORY = CATEGORY
    FUNCTION = "save_images"
    RETURN_TYPES = ()

    def __init__(self):
        import folder_paths
        self.output_dir = folder_paths.get_output_directory()

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "images": ("IMAGE",),
            "filename_prefix": ("STRING", {
                "default": "ImageUtils",
                "tooltip": "Legacy filename prefix, or use %prefix% in filename_template "
                           "to include it in custom names (e.g. %prefix%_%counter%)."
            }),
            "include_current_workflow_in_history": ("BOOLEAN", {"default": True}),
        }, "optional": {
            "sidecar_json": ("STRING", {"forceInput": True,
                "tooltip": "Existing lifetime JSON from Sidecar Loader, Initialize or Append Processing Event. "
                           "Optional: when absent a new record is created."}),
            "protection_mask": ("MASK", {
                "tooltip": "Optional accumulated protection mask from LC Pipe Out, "
                           "saved as a lossless <image>.protection_mask companion."
            }),
            "source_name": ("STRING", {"default": "",
                "tooltip": "Original file path or filename from Sequential Image Loader. "
                           "Use its basename (without extension) as %input_name%."}),
            "filename_template": ("STRING", {"default": "",
                "tooltip": "Leave empty for legacy ImageUtils_00001_.png behavior. "
                           "Template defines the entire basename, so include %prefix% "
                           "when you want filename_prefix in the result. "
                           "Examples: %prefix%_%counter%, %input_name%_%stage%_%tracked_count%"}),
            "output_directory": ("STRING", {"default": "",
                "tooltip": "Leave empty for ComfyUI's output directory. Relative paths are "
                           "subdirectories. Absolute paths require permission via "
                           "IMAGE_UTILS_ALLOWED_OUTPUT_DIRS."}),
            "stage": ("STRING", {"default": "detailer-pipe"}),
            "tracking_id": ("STRING", {"default": "",
                "tooltip": "Optional explicit source tracking counter; overrides origin.tracking_id. "
                           "Use digits only, preserving leading zeros."}),
            "counter_padding": ("INT", {"default": 4, "min": 1, "max": 12}),
            "counter_start": ("INT", {"default": 0, "min": 0, "max": 999999999}),
            "collision_policy": (["append_revision", "error", "increment_counter"], {
                "default": "append_revision"}),
            "seed": ("INT", {
                "default": -1, "min": -1, "max": 0xffffffffffffffff,
                # A saver must never randomize its seed at queue time. ComfyUI
                # otherwise auto-creates an orphan 'control after generate'
                # widget simply because the optional input is called seed.
                "control_after_generate": False,
                "tooltip": "Optional original generation seed for sidecar provenance "
                           "and filename token %seed%; -1 uses the sidecar's "
                           "existing generation seed when available. Never "
                           "changes image pixels or sampling."
            }),
            "positive_prompt": ("STRING", {"forceInput": True,
                "tooltip": "Optional resolved runtime prompt; used to initialize when no sidecar JSON is supplied."}),
            "negative_prompt": ("STRING", {
                "default": "", "multiline": True,
                "placeholder": "NEGATIVE PROMPT (optional) — leave empty if unused",
                "tooltip": "Actual negative generation prompt. Leave empty if you did "
                           "not use negative prompting. The first large text box."
            }),
            "model_name": ("STRING", {
                "default": "", "tooltip": "Optional name of the generation model."
            }),
            "settings_json": ("STRING", {
                "default": "{}", "multiline": True,
                "placeholder": 'GENERATION SETTINGS (JSON) — e.g. {"steps": 10}',
                "tooltip": "Optional generation parameters as a JSON object, such "
                           "as steps, sampler, and denoise. Use {} when no settings "
                           "were supplied. The second large text box."
            }),
        }, "hidden": {
            "prompt": "PROMPT", "extra_pnginfo": "EXTRA_PNGINFO",
        }}

    def save_images(self, images, sidecar_json=None, filename_prefix="ImageUtils",
                    include_current_workflow_in_history=True, prompt=None,
                    extra_pnginfo=None, protection_mask=None, source_name="",
                    filename_template="", output_directory="", stage="detailer-pipe",
                    tracking_id="", counter_padding=4, counter_start=0,
                    collision_policy="append_revision", seed=-1,
                    positive_prompt=None, negative_prompt="", model_name="",
                    settings_json="{}"):
        import copy
        import json
        import os
        import uuid
        from datetime import datetime, timezone
        from pathlib import Path
        import numpy as np
        from PIL import Image, PngImagePlugin
        import folder_paths
        from .protection_mask import masks_for_save, write_protection_file

        # A pre-existing workflow may restore old widget values by position
        # after newer widgets have been added. Fail BEFORE writing files when
        # types or option ranges prove that a saver has suffered this shift.
        # Valid-looking misplaced directory or tracking ID values cannot be
        # inferred, so the frontend also offers a deliberate repair action.
        invalid = []
        text_fields = {
            "filename_prefix": filename_prefix, "source_name": source_name,
            "filename_template": filename_template,
            "output_directory": output_directory, "stage": stage,
            "tracking_id": tracking_id, "negative_prompt": negative_prompt,
            "model_name": model_name, "settings_json": settings_json,
        }
        invalid.extend(name for name, value in text_fields.items()
                       if not isinstance(value, str))
        if type(include_current_workflow_in_history) is not bool:
            invalid.append("include_current_workflow_in_history")
        if not isinstance(stage, str) or not stage.strip():
            invalid.append("stage")
        if (isinstance(tracking_id, str) and tracking_id
                and (not tracking_id.isascii() or not tracking_id.isdigit()
                     or len(tracking_id) > 16)):
            invalid.append("tracking_id")
        if type(counter_padding) is not int or not 1 <= counter_padding <= 12:
            invalid.append("counter_padding")
        if type(counter_start) is not int or not 0 <= counter_start <= 999999999:
            invalid.append("counter_start")
        if collision_policy not in ("append_revision", "error", "increment_counter"):
            invalid.append("collision_policy")
        if type(seed) is not int or not -1 <= seed <= 0xffffffffffffffff:
            invalid.append("seed")
        if invalid:
            raise ValueError(
                "Image Utils · Save Image + Sidecar has invalid/misaligned "
                "widget values (" + ", ".join(dict.fromkeys(invalid)) + "). "
                "An older ComfyUI workflow may have shifted these fields. "
                "Use the node's 'Reset misaligned advanced settings' control, "
                "then verify output_directory, stage and tracking_id before queuing."
            )
        from .save_naming import (new_generation_document, read_tracking,
                                  allocate_save_name, output_folder)

        prepared_masks = (masks_for_save(protection_mask, tuple(images.shape))
                          if protection_mask is not None else None)
        if sidecar_json is None or (isinstance(sidecar_json, str) and not sidecar_json.strip()):
            if positive_prompt is not None:
                base = new_generation_document(positive_prompt, negative_prompt, seed,
                                               model_name, settings_json)
            else:
                base = {"version": 1, "tags": [], "controls": {},
                        "prompts": {}, "history": []}
        else:
            base = validate_document(load_document(sidecar_json))
        if prompt is not None and not isinstance(prompt, dict):
            raise ValueError("ComfyUI execution prompt must be a JSON object.")
        if not isinstance(base.get("origin", {}), dict):
            raise ValueError("Sidecar 'origin' must be a JSON object.")
        if not isinstance(stage, str) or not stage.strip():
            raise ValueError("Processing stage must be a nonempty STRING.")
        # A fresh Prompt Library Queue sidecar already contains its exact
        # resolved prompt, group and stable ID. Only at the generation stage
        # merge actual sampler/model settings without overwriting provenance.
        # Refinement stages must keep the original generation record intact.
        if stage.strip() == "generation" and "prompt_library" in base.get("origin", {}):
            from .save_naming import enrich_generation_document
            base = enrich_generation_document(
                base, positive_prompt=positive_prompt, negative_prompt=negative_prompt,
                seed=seed, model_name=model_name, settings_json=settings_json)

        original = base.get("origin", {})
        source_name = str(source_name or original.get("source_filename") or "")
        original_seed = original.get("generation", {})
        if seed < 0 and isinstance(original_seed, dict) and type(original_seed.get("seed")) is int:
            seed = original_seed["seed"]
        source_id = read_tracking(base, source_name, tracking_id)
        advanced = bool(str(filename_template or "").strip() or str(output_directory or "").strip())
        reserved = set()
        if advanced:
            folder = output_folder(self.output_dir, output_directory)
            folder.mkdir(parents=True, exist_ok=True)
            # An explicit directory without a template still uses readable names.
            template = filename_template.strip() or "%input_name%_%counter%"
            subfolder = (folder.relative_to(Path(self.output_dir).resolve()).as_posix()
                         if folder.is_relative_to(Path(self.output_dir).resolve()) else "")
            legacy_name = None
            legacy_counter = None
        else:
            folder, legacy_name, legacy_counter, subfolder, _ = folder_paths.get_save_image_path(
                filename_prefix, self.output_dir, images[0].shape[1], images[0].shape[0])
            folder = Path(folder)
            folder.mkdir(parents=True, exist_ok=True)

        # Keep a stable asset/variant identity while generating a unique
        # artifact per saved image. This is what makes before/after matching
        # reliable even after renaming, upscaling or multiple detailer runs.
        source_lineage = base.get("lineage", {})
        if not isinstance(source_lineage, dict):
            raise ValueError("Sidecar lineage must be a JSON object.")
        def lineage_id(value):
            return (isinstance(value, str) and len(value) == 32
                    and all(c in "0123456789abcdef" for c in value))
        asset_id = source_lineage.get("asset_id")
        if not lineage_id(asset_id):
            asset_id = uuid.uuid4().hex
        source_artifact_id = source_lineage.get("artifact_id")
        if not lineage_id(source_artifact_id):
            source_artifact_id = None
        variant_id = source_lineage.get("variant_id")
        if not lineage_id(variant_id):
            variant = base.get("variant", {})
            variant_id = (variant.get("id")
                          if isinstance(variant, dict) and
                          lineage_id(variant.get("id")) else None)
        processing_run_id = uuid.uuid4().hex
        results, filenames, previews = [], [], []
        # Torch IMAGE batches expose shape[0]. Test/legacy iterable wrappers
        # may expose only iteration, so keep those older callers working.
        count = int(images.shape[0]) if hasattr(images, "shape") else sum(1 for _ in images)
        for batch_number, image in enumerate(images):
            if advanced:
                file, assigned_id, output_counter, revision = allocate_save_name(
                    folder, template, source_name=source_name, tracked_count=source_id,
                    seed=seed, stage=stage, prefix=filename_prefix,
                    batch=batch_number, batch_size=count,
                    padding=counter_padding, start_counter=counter_start,
                    collision_policy=collision_policy, reserved=reserved)
            else:
                name = legacy_name.replace("%batch_num%", str(batch_number))
                file = f"{name}_{legacy_counter:05}_.png"
                output_counter, revision = legacy_counter, 1
                assigned_id = source_id or str(legacy_counter).zfill(counter_padding)
                legacy_counter += 1
            target = Path(folder) / file
            sidecar = target.with_suffix(".sidecar")
            mask_target = (target.with_suffix(".protection_mask")
                           if prepared_masks is not None else None)
            reserved.update((target, sidecar, Path(str(target) + ".sidecar")))
            if mask_target:
                reserved.add(mask_target)

            doc = copy.deepcopy(base)
            doc["lineage"] = {
                "asset_id": asset_id,
                "variant_id": variant_id,
                "artifact_id": uuid.uuid4().hex,
                "parent_artifact_id": source_artifact_id,
                "processing_run_id": processing_run_id,
            }
            origin = doc.setdefault("origin", {})
            # Once an origin has a tracking identifier, never overwrite it
            # because a later output filename happens to contain a different number.
            if advanced or sidecar_json is None:
                origin.setdefault("tracking_id", assigned_id)
                origin.setdefault("source_filename", (Path(source_name.replace("\\", "/")).name
                                                      if source_name else file))
            event = {
                "stage": "image-save",
                "processing_stage": stage,
                "timestamp": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "input_filename": source_name or None,
                "output_filename": file,
                "output_directory": str(folder),
                "tracking_id": origin.get("tracking_id", assigned_id),
                "source_artifact_id": source_artifact_id,
                "output_artifact_id": doc["lineage"]["artifact_id"],
                "processing_run_id": processing_run_id,
                "output_counter": output_counter,
                "revision": revision,
            }
            if mask_target is not None:
                event["protection_mask_file"] = mask_target.name
            if include_current_workflow_in_history:
                if prompt is not None:
                    event["execution_graph"] = prompt
                if isinstance(extra_pnginfo, dict) and "workflow" in extra_pnginfo:
                    event["workflow"] = extra_pnginfo["workflow"]
            doc.setdefault("history", []).append(event)

            content = json.dumps(doc, ensure_ascii=False)
            if len(content.encode("utf-8")) > 16 * 1024 * 1024:
                raise ValueError("Lifetime sidecar record exceeds 16 MiB.")
            if (target.exists() or sidecar.exists() or
                    Path(str(target) + ".sidecar").exists() or
                    (mask_target is not None and mask_target.exists())):
                raise FileExistsError("Image, sidecar or protection mask already exists: " + str(target))
            raw = np.clip(image.detach().cpu().numpy() * 255.0, 0, 255).astype(np.uint8)
            output = Image.fromarray(raw)
            metadata = PngImagePlugin.PngInfo()
            if prompt is not None:
                metadata.add_text("prompt", json.dumps(prompt, ensure_ascii=False))
            if extra_pnginfo:
                for key, value in extra_pnginfo.items():
                    if key in {"prompt", "krea_sidecar", "image_sidecar"}:
                        continue
                    metadata.add_text(key, json.dumps(value, ensure_ascii=False))
            metadata.add_itxt("image_sidecar", content, zip=True)
            temp_png = Path(folder) / ("." + uuid.uuid4().hex + ".png")
            temp_sidecar = Path(folder) / ("." + uuid.uuid4().hex + ".sidecar")
            temp_mask = (Path(folder) / ("." + uuid.uuid4().hex + ".protection_mask")
                         if mask_target else None)
            staged = [(temp_png, target), (temp_sidecar, sidecar)]
            if mask_target is not None:
                staged.append((temp_mask, mask_target))
            committed = []
            try:
                output.save(temp_png, pnginfo=metadata, compress_level=4)
                temp_sidecar.write_text(
                    json.dumps(doc, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8")
                if mask_target is not None:
                    write_protection_file(temp_mask, prepared_masks[batch_number])
                # Hard links publish atomically without clobbering existing files
                # if another queue worker chose the same filename meanwhile.
                for temporary, destination in staged:
                    os.link(temporary, destination)
                    committed.append(destination)
            except Exception:
                for destination in reversed(committed):
                    destination.unlink(missing_ok=True)
                raise
            finally:
                for temporary, _ in staged:
                    temporary.unlink(missing_ok=True)

            if Path(folder).is_relative_to(Path(self.output_dir).resolve()):
                reference = {"filename": file, "subfolder": subfolder, "type": "output"}
                results.append(reference)
                previews.append({**reference, "available": True,
                                 "display_path": str(target)})
            else:
                # ComfyUI's /view route cannot read arbitrary trusted output
                # directories. Use a bounded preview in ComfyUI's temporary
                # directory instead of exposing a raw filesystem path.
                preview = {"available": False, "display_path": str(target)}
                try:
                    get_temp = getattr(folder_paths, "get_temp_directory", None)
                    if callable(get_temp):
                        temp_root = Path(get_temp())
                        temp_root.mkdir(parents=True, exist_ok=True)
                        temp_name = "mr_saver_preview_" + uuid.uuid4().hex + ".png"
                        thumbnail = output.copy()
                        thumbnail.thumbnail((1024, 1024))
                        thumbnail.save(temp_root / temp_name, format="PNG")
                        preview.update({"filename": temp_name,
                                        "subfolder": "", "type": "temp",
                                        "available": True})
                except (OSError, ValueError):
                    # The final image and its sidecar have already been saved.
                    # A failed optional thumbnail must not fail the save.
                    pass
                previews.append(preview)
            filenames.append(str(target))
        return {"ui": {"images": results, "mr_saved_paths": filenames,
                       "mr_saved_preview": previews}}


class ImageUtilsLazyImageBypass:
    """Skip an expensive detailer branch when bypass is True.

    Crucially BOTH image inputs are lazy: ComfyUI only requests the selected
    image branch. Unlike a regular switch, the unselected branch does not
    need to execute unless some other output node independently requests it.
    """
    CATEGORY = CATEGORY
    FUNCTION = "route"
    RETURN_TYPES = ("IMAGE", "BOOLEAN")
    RETURN_NAMES = ("image", "bypassed")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "bypass": ("BOOLEAN", {"forceInput": True}),
            "passthrough_image": ("IMAGE", {"lazy": True}),
            "processed_image": ("IMAGE", {"lazy": True}),
        }}

    def check_lazy_status(self, bypass, passthrough_image=None, processed_image=None):
        if bypass:
            return ["passthrough_image"] if passthrough_image is None else []
        return ["processed_image"] if processed_image is None else []

    def route(self, bypass, passthrough_image=None, processed_image=None):
        image = passthrough_image if bypass else processed_image
        if image is None:
            raise ValueError(
                "Lazy Image Bypass did not receive the selected IMAGE branch. "
                "Check that the corresponding Get/Set or physical link is connected."
            )
        return image, bool(bypass)


class ImageUtilsTagPromptSelector:
    """Choose a single prompt based on tags, with explicit precedence and diagnostics."""
    CATEGORY = CATEGORY
    FUNCTION = "select"
    RETURN_TYPES = ("STRING", "STRING", "BOOLEAN", "INT")
    RETURN_NAMES = ("selected_prompt", "matched_tag", "used_default", "matched_count")

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "sidecar_json": ("STRING", {"forceInput": True}),
            "default_prompt": ("STRING", {"default": "", "multiline": True}),
            "mapping_json": ("STRING", {
                "default": (
                    '{\n'
                    '  "eyes-closed": "Natural closed eyelids, detailed eyelashes, no visible iris",\n'
                    '  "eyes-half-closed": "Natural half-closed eyelids, partial iris, delicate lashes",\n'
                    '  "bright-green-eyes": "Bright green irises, detailed pupils, natural lashes"\n'
                    '}'
                ),
                "multiline": True,
            }),
            "priority_csv": ("STRING", {
                "default": "eyes-closed, eyes-half-closed, bright-green-eyes",
                "tooltip": "First matching tag wins. Unlisted mapping keys follow JSON insertion order."
            }),
            "strict_single_match": ("BOOLEAN", {
                "default": False,
                "tooltip": "Raise an error instead of using priority when multiple mapped tags match."
            }),
        }}

    def select(self, sidecar_json, default_prompt, mapping_json,
               priority_csv="", strict_single_match=False):
        from .routing import select_tag_prompt
        return select_tag_prompt(sidecar_json, default_prompt, mapping_json,
                                 priority_csv, strict_single_match)


class ImageUtilsInlineImagePreview:
    """Non-output IMAGE preview which runs only when its IMAGE output is consumed."""
    CATEGORY = CATEGORY
    FUNCTION = "preview"
    OUTPUT_NODE = False
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",),
            "enabled": ("BOOLEAN", {"default": True}),
            "max_preview_edge": ("INT", {"default": 1024, "min": 128, "max": 4096, "step": 64}),
            "batch_frames": ("INT", {"default": 1, "min": 1, "max": 8}),
        }}

    def preview(self, image, enabled=True, max_preview_edge=1024, batch_frames=1):
        if not enabled:
            return {"ui": {"images": []}, "result": (image,)}
        from .preview import save_inline_previews
        images = save_inline_previews(
            [("image", image, False)], max_preview_edge, batch_frames)
        return {"ui": {"images": images}, "result": (image,)}


class ImageUtilsInlineCropPreview:
    """Inline crop/mask debug preview, passing the main IMAGE through unchanged.

    The main image should be the *processed* detailer output, not its incoming
    original IMAGE, so that preview work stays inside the lazy detailer branch.
    """
    CATEGORY = CATEGORY
    FUNCTION = "preview"
    OUTPUT_NODE = False
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("image",)

    @classmethod
    def INPUT_TYPES(cls):
        return {"required": {
            "image": ("IMAGE",),
            "enabled": ("BOOLEAN", {"default": True}),
            "max_preview_edge": ("INT", {"default": 1024, "min": 128, "max": 4096, "step": 64}),
            "batch_frames": ("INT", {"default": 1, "min": 1, "max": 8}),
        }, "optional": {
            "crop_image": ("IMAGE",),
            "crop_mask": ("MASK",),
        }}

    def preview(self, image, enabled=True, max_preview_edge=1024, batch_frames=1,
                crop_image=None, crop_mask=None):
        if not enabled:
            return {"ui": {"images": []}, "result": (image,)}
        from .preview import save_inline_previews
        previews = []
        if crop_image is not None:
            previews.append(("crop", crop_image, False))
        if crop_mask is not None:
            previews.append(("mask", crop_mask, True))
        if not previews:
            previews.append(("image", image, False))
        images = save_inline_previews(previews, max_preview_edge, batch_frames)
        return {"ui": {"images": images}, "result": (image,)}


from .api_input import MRImageCompareInput

NODE_CLASS_MAPPINGS = {
    "MRImageCompareInput": MRImageCompareInput,
    "ImageUtilsSidecarLoader": ImageUtilsSidecarLoader,
    "ImageUtilsJsonFieldExtractor": ImageUtilsJsonFieldExtractor,
    "ImageUtilsJsonTagChecker": ImageUtilsJsonTagChecker,
    "ImageUtilsConditionalPrompt": ImageUtilsConditionalPrompt,
    "ImageUtilsSidecarInitialize": ImageUtilsSidecarInitialize,
    "ImageUtilsPolygonMaskExtractor": ImageUtilsPolygonMaskExtractor,
    "ImageUtilsAppendProcessingEvent": ImageUtilsAppendProcessingEvent,
    "ImageUtilsSaveImageWithSidecar": ImageUtilsSaveImageWithSidecar,
    "ImageUtilsLazyImageBypass": ImageUtilsLazyImageBypass,
    "ImageUtilsTagPromptSelector": ImageUtilsTagPromptSelector,
    "ImageUtilsInlineImagePreview": ImageUtilsInlineImagePreview,
    "ImageUtilsInlineCropPreview": ImageUtilsInlineCropPreview,
}
NODE_DISPLAY_NAME_MAPPINGS = {
    "MRImageCompareInput": "MR Image-Compare Input (API)",
    "ImageUtilsSidecarLoader": "Image Utils · Image Sidecar Loader",
    "ImageUtilsJsonFieldExtractor": "Image Utils · JSON Field Extractor",
    "ImageUtilsJsonTagChecker": "Image Utils · JSON Tag Checker",
    "ImageUtilsConditionalPrompt": "Image Utils · Conditional Prompt",
    "ImageUtilsSidecarInitialize": "MR Sidecar Initialize (Generation)",
    "ImageUtilsPolygonMaskExtractor": "MR Sidecar Polygon Mask Extractor",
    "ImageUtilsAppendProcessingEvent": "Image Utils · Append Processing Event",
    "ImageUtilsSaveImageWithSidecar": "Image Utils · Save Image + Sidecar (Embedded)",
    "ImageUtilsLazyImageBypass": "Image Utils · Lazy Image Bypass",
    "ImageUtilsTagPromptSelector": "Image Utils · Tag Prompt Selector",
    "ImageUtilsInlineImagePreview": "Image Utils · Inline Image Preview",
    "ImageUtilsInlineCropPreview": "Image Utils · Inline Crop Preview",
}


# Optional LoneCat-compatible MR nodes. Upstream classes are resolved after
# ComfyUI finishes loading its custom-node registry, never at import time.
from .mr_lazy_lc import MRLazySmartDetailerPipe, MRLazyCharacterDetailerPipe
from .mr_detailer_info import MRDetailerInfo
from .mr_adaptive_config import MRAdaptiveConfiguration
from .mr_sidecar_lora import MRSidecarLoRAStack, MRLazyLoRALoader
from .mr_sidecar_controls import MRSidecarControlPanel, MRSidecarPromptOverride
from .mr_diagnostics import MRInlineVRAMClear, MRConditionalPreviewSink
from .mr_pipe_image_replace import MRPipeImageReplaceProtect
from .mr_protection_restore import MRLoadProtectionIntoPipe

NODE_CLASS_MAPPINGS.update({
    "ImageUtilsMRDetailerInfo": MRDetailerInfo,
    "ImageUtilsMRAdaptiveConfiguration": MRAdaptiveConfiguration,
    "ImageUtilsMRSidecarControlPanel": MRSidecarControlPanel,
    "ImageUtilsMRSidecarPromptOverride": MRSidecarPromptOverride,
    "ImageUtilsMRSidecarLoRAStack": MRSidecarLoRAStack,
    "ImageUtilsMRLazyLoRALoader": MRLazyLoRALoader,
    "ImageUtilsMRLazySmartDetailerPipe": MRLazySmartDetailerPipe,
    "ImageUtilsMRLazyCharacterDetailerPipe": MRLazyCharacterDetailerPipe,
    "ImageUtilsMRInlineVRAMClear": MRInlineVRAMClear,
    "ImageUtilsMRConditionalPreviewSink": MRConditionalPreviewSink,
    "ImageUtilsMRPipeImageReplaceProtect": MRPipeImageReplaceProtect,
    "ImageUtilsMRLoadProtectionIntoPipe": MRLoadProtectionIntoPipe,
})
NODE_DISPLAY_NAME_MAPPINGS.update({
    "ImageUtilsMRDetailerInfo": "MR Detailer Info",
    "ImageUtilsMRAdaptiveConfiguration": "MR Adaptive Configuration",
    "ImageUtilsMRSidecarControlPanel": "MR Sidecar Control Panel",
    "ImageUtilsMRSidecarPromptOverride": "MR Sidecar Prompt Override",
    "ImageUtilsMRSidecarLoRAStack": "MR Sidecar LoRA Stack",
    "ImageUtilsMRLazyLoRALoader": "MR Lazy LoRA Loader",
    "ImageUtilsMRLazySmartDetailerPipe": "MR Lazy Smart Detailer (pipe)",
    "ImageUtilsMRLazyCharacterDetailerPipe": "MR Lazy Character Detailer (pipe)",
    "ImageUtilsMRInlineVRAMClear": "MR VRAM Cache Clear (Inline)",
    "ImageUtilsMRConditionalPreviewSink": "MR Conditional Preview Sink",
    "ImageUtilsMRPipeImageReplaceProtect": "MR Pipe Image Replace (Preserve Protection)",
    "ImageUtilsMRLoadProtectionIntoPipe": "MR Load Protection Into Pipe",
})
WEB_DIRECTORY = "./web"
