# ComfyUI Image Utils

PNG provenance backup: `image_sidecar` iTXt (legacy `krea_sidecar` reads remain supported).

Generic sidecar-driven ComfyUI utility nodes. Works directly with the full **file_path** STRING output of the [shootthesound Sequential Image Loader](https://github.com/shootthesound/ComfyUI-SequentialImageLoader); no change to that node is required.

## Image-Compare API-controlled input and companion uploads

**MR Image-Compare Input (API)** is a stateless replacement for the
[shootthesound Sequential Image Loader](https://github.com/shootthesound/ComfyUI-SequentialImageLoader)
when Image-Compare is driving the ComfyUI `/prompt` queue.

The node appears under **Image Utils / Sidecars**, accepts a single
`image_name` STRING (relative to ComfyUI's input directory), and returns the
same six output sockets as the Sequential Image Loader:

| Output | Type | Detail |
| --- | --- | --- |
| `image` | IMAGE | RGB source image |
| `mask` | MASK | Alpha inverted; zeros without alpha |
| `filename` | STRING | Original basename |
| `index` | INT | 0 (one API job per image) |
| `total` | INT | 1 (one API job per image) |
| `file_path` | STRING | Absolute input path for the existing Image Sidecar Loader |

Connect `file_path` to **Image Sidecar Loader** and pass that node's JSON
through your existing tag, override, polygon and saver workflow. The
`image_name` widget is set in each submitted API-format workflow by
Image-Compare; no ComfyUI browser frontend automation is required. Keep one
**Image Utils · Save Image + Sidecar (Embedded)** as the output and wire
`sidecar_json` to preserve source/variant lineage. Leave
`output_directory` as a widget; the controller sets a per-run relative
subdirectory of the normal ComfyUI output directory.

Image-Compare uploads images using ComfyUI's ordinary `/upload/image`
endpoint. This package additionally registers
`POST /image_compare/upload_companion` for `.sidecar` and
`.protection_mask` files. Companion uploads are bounded (16 MiB), limited
to `image-compare/<run-id>/...` under ComfyUI's input directory, written
atomically and never overwrite different existing content. ComfyUI's
standard `/view` endpoint supplies the saved PNGs and companions back to
Image-Compare.

### Recover saved outputs if ComfyUI history disappears

Image Playground uses ComfyUI's `/history/<prompt-id>` and `/queue` as
normal completion signals. Those records are transient; if they disappear
during a restart, the controller may otherwise be unable to download a
perfectly valid image that the saver already wrote.

This node package now provides a **read-only** endpoint:

`GET /image_compare/output_manifest?run_id=<32-character run ID>`

It lists completed PNG + sidecar pairs **only** in the scoped
`<ComfyUI-output>/image-compare/<run-id>` directory, returning their
source parent artifact ID, asset/variant identity and output reference.
A missing or invalid sidecar is not listed. Paths outside that directory,
temporary files, and arbitrary user-provided filesystem paths are refused.

The controller uses this to locate a uniquely matching finished image,
downloads it via ComfyUI's normal `/view` endpoint, **re-validates the
sidecar lineage**, and attaches it to Review without submitting a second
GPU prompt. Ambiguous matches are never adopted automatically.

Updating this node pack and **restarting the ComfyUI process** is necessary
to expose the new endpoint. Older versions still work for normal processing,
but Image Playground cannot recover outputs from missing ComfyUI history
without the manifest endpoint.

The closed-loop processing controller, settings and live progress are
implemented in [Image-Compare](https://github.com/markwelshboy/Image-Compare).
Use a loopback SSH forward to reach a pod; no wide-open ComfyUI service is
needed.

---

## Install

    cd /opt/ComfyUI/custom_nodes
    git clone https://github.com/markwelshboy/ComfyUI-Image-Utils.git

Restart ComfyUI. For updates, run git pull origin main inside the repository, then restart.

The nodes appear under **Image Utils / Sidecars**. No extra dependencies are required beyond standard Python and ComfyUI.

## Sidecar filename and schema

    /workspace/input/img1.png
    /workspace/input/img1.sidecar

    /workspace/input/image with spaces.png
    /workspace/input/image with spaces.sidecar

Each .sidecar is a UTF-8 JSON file. A useful example:

    {
      "version": 1,
      "tags": ["eyes-closed", "face-detailer"],
      "controls": {
        "eye_detailer": {"enabled": false, "denoise": 0.2},
        "face_detailer": {"enabled": true, "denoise": 0.35}
      },
      "prompts": {
        "eye_detailer": "Closed eyelids, natural eyelashes, no visible iris"
      }
    }

The schema is extensible. You may add other nested keys without changing the sidecar loader. **Tags** describe visible conditions; **controls** and **prompts** specify desired pipeline actions.

If two images share a stem (for example img.png and img.jpg in one folder), Image-Compare writes img.png.sidecar and img.jpg.sidecar to avoid overwriting one. The loader looks for the full-filename variant first, then the conventional stem.sidecar name.

If no sidecar exists, the loader returns exists=false and a valid empty document (version 1, empty tags/controls/prompts). Malformed JSON raises an error identifying the file; it is never silently ignored.

## Core sidecar nodes

| Node | Inputs | Outputs |
| --- | --- | --- |
| **Image Sidecar Loader** | image_path STRING | json STRING, exists BOOLEAN, sidecar_path STRING |
| **JSON Field Extractor** | json STRING, field_path STRING, typed defaults | text STRING, boolean BOOLEAN, integer INT, number FLOAT, found BOOLEAN |
| **JSON Tag Checker** | json STRING, tag STRING | has_tag BOOLEAN |
| **Conditional Prompt** | default_prompt STRING, override_prompt STRING, condition BOOLEAN | prompt STRING, using_override BOOLEAN |

### Eye-detailer routing

    Sequential Image Loader
      ├── image ─────────────────────────────────────────> eye detailer
      └── file_path → Image Sidecar Loader → json → JSON Tag Checker
                                                       tag: eyes-closed
                                                       │ has_tag
                                                       ▼
                                                 Conditional Prompt
                                   default_prompt: "detailed iris..."
                                   override_prompt: "Closed lids, no iris..."
                                                       │ prompt STRING
                                                       ▼
                                                  CLIP Text Encode
                                                       │ CONDITIONING
                                                       ▼
                                                   eye detailer

A separate eyes-half-closed tag can select an intermediate prompt using a second Conditional Prompt. The final prompt is always a STRING; there is no dependence on Any Switch's None or empty-string handling.

### JSON field paths

Use JSON Field Extractor for arbitrary structured controls:

- controls.eye_detailer.enabled → BOOLEAN
- controls.face_detailer.denoise → FLOAT
- prompts.eye_detailer → STRING
- tags[0] → first tag
- controls["eye detailer"].enabled → keys containing spaces

All outputs have stable types, regardless of what each image's JSON contains. Missing values yield the user-configured typed defaults plus found=false. A JSON boolean false is correctly interpreted as False (not as a truthy string).

The outputs can be connected to existing compatible rgthree, KJNodes, and detailer controls. ComfyUI's usual widget-to-input conversion may be necessary for some external nodes.

## Lazy detailer bypass, per-tag prompt selection, and inline previews

Four more nodes are available under **Image Utils / Sidecars**:

| Node | Key inputs | Outputs |
| --- | --- | --- |
| **Lazy Image Bypass** | bypass BOOLEAN, passthrough_image IMAGE, processed_image IMAGE | image IMAGE, bypassed BOOLEAN |
| **Tag Prompt Selector** | sidecar_json STRING, default_prompt STRING, mapping_json STRING, priority_csv STRING, strict_single_match BOOLEAN | selected_prompt STRING, matched_tag STRING, used_default BOOLEAN, matched_count INT |
| **Inline Image Preview** | image IMAGE, enabled BOOLEAN, max_preview_edge INT, batch_frames INT | image IMAGE (unchanged) + ComfyUI UI thumbnail |
| **Inline Crop Preview** | image IMAGE, optional crop_image IMAGE and/or crop_mask MASK, same preview controls | image IMAGE (unchanged) + UI thumbnail(s) |

### Skip face detailer entirely for no-face

Connect the incoming full image to **passthrough_image** and the output of your
face detailer group to **processed_image**. Feed **JSON Tag Checker** with tag
`no-face` into the bypass's **bypass** BOOLEAN input.

```text
Sequential Image Loader
  image ────────────────────────────────> [Get/Set: FACE_IN] ────────┐
  file_path → Image Sidecar Loader                                  │
                  │ json                                            │
                  └── JSON Tag Checker (tag: no-face)               │
                             │ has_tag                              │
                             ▼                                      ▼
                      Lazy Image Bypass  ← passthrough_image ── Get: FACE_IN
                       bypass = has_tag
                       processed_image ← Get: FACE_DETAILED
                             │ image
                             ▼
                        next stage

Inside FACE DETAILER GROUP:
    Get: FACE_IN → Face Detailer → Inline Crop Preview → Set: FACE_DETAILED
                                          ▲
                                          └── optional crop_image / crop_mask
```


- With **no-face present**, the bypass requests only `passthrough_image`.
  The detailer and its inline preview aren't evaluated.
- Otherwise the bypass requests `processed_image`, which executes the
  detailer (and inline preview) before continuing.
- The regular **rgthree group bypass control** can remain as a separate
  *manual* override for debugging; per-image routing is handled by this node.

ComfyUI's **lazy input** mechanism requests only the selected input branch.
**Important:** Other independent output nodes can still force a detailer
to execute. Standard **Preview Image**, Save Image or a standalone preview-crop
output connected to an internal detailer result will defeat lazy skipping.
Remove/mute those independent outputs, and replace them with an inline preview
node placed **in the path to processed_image**. The inline preview must have
its IMAGE output connected onward: unconnected inline previews do not run.

KJNodes Get/Set and similar virtual wiring can be used **as long as the
connections become normal graph dependencies when the prompt is submitted**.
Physical wires are not required. You can confirm behavior by queueing a
`no-face` image and checking that the face sampler isn't executed.
This has been exercised in unit tests without a live GPU ComfyUI canvas.

### Select one eye detailer prompt from image tags

Send the **json** output of Image Sidecar Loader to **Tag Prompt Selector**.
Set **mapping_json** to, for example:

```json
{
  "eyes-closed": "Naturally closed eyelids, detailed eyelashes, delicate lash roots, no visible iris",
  "eyes-half-closed": "Half-closed eyelids, subtle iris visible beneath lashes, natural skin texture",
  "bright-green-eyes": "Bright green irises, accurate pupils, detailed sclera, natural eyelashes"
}
```


Set **priority_csv** to `eyes-closed, eyes-half-closed, bright-green-eyes`.

The selector chooses the *first matching tag in priority order*. Unlisted keys
in mapping_json follow the order in the JSON object. When none match, it emits
**default_prompt**. If more than one mapping matches, **matched_count** reports
the ambiguity and the first priority match wins. Enable
**strict_single_match** to fail instead. Tags are exact and case-sensitive;
`no-eyes` can independently control a bypass while the selected prompt
controls the eye detailer when present.

```text
Image Sidecar Loader.json ───> Tag Prompt Selector
                                   │ selected_prompt (STRING)
                                   ├──────────> CLIP Text Encode ──> eye detailer
                                   └──────────> Append Processing Event.actual_prompt
```


You can keep the prompt default as editable node text, or convert the
default_prompt widget to an input and connect a Get node for an existing
prompt. The selector produces **prompt text**, not CONDITIONING directly.

### Inline previews for image, crop and mask debugging

**Inline Image Preview** shows whichever image flows through it and returns
*the same IMAGE tensor* unchanged. **Inline Crop Preview** passes through
the full processed IMAGE while showing the optional crop image and/or mask
used internally by the detailer. Both return ComfyUI UI image previews, **but
neither is marked OUTPUT_NODE**, so they are only evaluated when their
passthrough IMAGE is needed downstream. They do not themselves require their
upstream branch when the lazy bypass selects something else.

Use **max_preview_edge** (default 1024) and **batch_frames** (default 1)
to bound temporary preview size. Diagnostic files go into ComfyUI's temp
directory; the forwarded IMAGE is never resized or re-encoded. Set
**enabled=false** to avoid temporary preview writes. Unlike a standard
Preview Image, merely placing one of these inline nodes in a group does not
create an independently requested output endpoint.

## Image lineage for automatic before/after review

Each **Save Image + Sidecar (Embedded)** output now records a stable
`lineage` object inside both the external `.sidecar` and PNG
`image_sidecar` metadata:

```json
{
  "lineage": {
    "asset_id": "4fa4b1cf4d5c46dbaadf60f469c7906c",
    "variant_id": "c5ceea7c1b2b4fbc8d9875ee3cb1b346",
    "artifact_id": "c8434a764fd545b9bb82b2d02d490e99",
    "parent_artifact_id": "728f33cba3b04b59bdb0097f47c37b56",
    "processing_run_id": "1dde43d7a5654f5ba49f48c219709fec"
  }
}
```

Values above are illustrative. `asset_id` identifies the original
image for its lifetime, and `variant_id` identifies the independently
configured Refine variant (null for the original). The new
`artifact_id` uniquely identifies **this saved result**, while
`parent_artifact_id` points to the input artifact. A batch shares one
`processing_run_id` but gets distinct artifact IDs for each output.
The original `origin` generation prompt/seed/workflow and prior
`history` remain unchanged.

When the saver receives a sidecar JSON with `lineage`, it keeps the
asset and variant IDs and creates a new child artifact. This enables
Image-Compare to match the *right* detailer or upscaler result even when
the file is renamed. To use automatic review, **wire the corresponding
incoming `sidecar_json` into the saver**; without that input, the
saver must treat the output as a new asset, so older results fall back
to conservative filename/history matching or manual pairing.

For initial generation without a sidecar, the saver creates a new asset
and artifact ID. Source-sidecar initialization in Image-Compare can
also add missing lineage for older generated images before processing.

## AnyPaint masks from Image-Compare polygons

**MR Sidecar Polygon Mask Extractor** appears under **Image Utils / Sidecars**.

Connect:
- `image` to the full-resolution IMAGE from the Sequential Image Loader.
- `sidecar_json` to the JSON STRING from **Image Sidecar Loader**.
- `mask_name` to `anypaint` (default).

It returns exactly three typed outputs:
- `mask` **MASK** — standard float32 [batch, height, width], black = don't edit,
  white = editable region. Additive polygons and subtractive holes are composed
  in saved order.
- `mask_present` **BOOLEAN** — true only if enabled and at least one additive
  region survives rasterization; false for absent, disabled or empty masks.
- `prompt` **STRING** — associated AnyPaint inpaint prompt, or empty string
  when no valid active mask exists.

Sidecars contain editable, normalized polygon coordinates and reference
dimensions, not raster masks:

```json
{
  "masks": {
    "anypaint": {
      "enabled": true,
      "reference_size": [1024, 1536],
      "prompt": "Remove misplaced tattoo and restore natural skin texture",
      "regions": [
        {"operation": "add", "points": [[0.22,0.34],[0.33,0.32],[0.35,0.42],[0.21,0.44]]}
      ]
    }
  }
}
```

The extractor renders the mask at the incoming IMAGE resolution. Matching
aspect ratio is required (within 1%); crops/reframing are deliberately rejected
because stale polygons could cover the wrong region. Scaling the same composition
is allowed. Image batches receive identical masks when the image geometry is
shared. Missing masks produce an all-black MASK and `mask_present=false`.

**Lazy AnyPaint:** Route `mask_present` to a KJ lazy switch choosing the
unprocessed input IMAGE when false and AnyPaint output when true. Ensure
AnyPaint's own output and preview nodes do not have independent connections
that force the expensive branch. The prompt goes into your inpaint text encoder.
These polygons are independent of the LoneCat accumulated `lc_protect` mask
and do not modify that protection data.

## Initial generation: canonical resolved prompt and seed

**MR Sidecar Initialize (Generation)** is available under **Image Utils /
Sidecars**. Connect the actual final resolved prompt STRING (the same one fed
into your Krea2/WAN/CLIP/text encoder). Optionally connect the actual seed,
negative prompt, model name and a `settings_json` object. It produces an
ordinary `sidecar_json` STRING for **Image Utils · Save Image + Sidecar
(Embedded)**, without requiring an incoming sidecar.

```text
PromptLibrary resolved STRING ──┬──→ Text Encoder ──→ Generation → IMAGE ┐
                                └──→ MR Sidecar Initialize              │
                                           ▲ seed, model, settings       │
                                           └──→ sidecar_json ────────────┤
                                                      Save + Sidecar ←───┘
```

The canonical fields are:

```json
{
  "version": 1, "tags": [], "controls": {},
  "prompts": {"generation": {
    "positive": "The actual resolved generation prompt",
    "negative": "Optional negative text"
  }},
  "origin": {"generation": {
    "model": "Krea 2", "seed": 123, "settings": {"steps": 10}
  }},
  "history": []
}
```

The prompt comes from the actual resolved node output, **not inferred from
the saved ComfyUI workflow graph**. The full current workflow stays in the
normal ComfyUI PNG metadata, while the compact original prompt and seed live
in `image_sidecar` (embedded PNG) and the companion JSON `.sidecar`.

For simple pipelines you can **omit sidecar_json entirely** from the Save
node and connect its optional `positive_prompt` / `seed` inputs directly.
It constructs the same canonical JSON. If no JSON or prompt is supplied, it
creates an empty but valid lifetime sidecar, without pretending to know the
resolved prompt. If an existing JSON is supplied, its original generation
prompt and provenance are preserved rather than overwritten by detailer text.


### Sequential Prompt Library Queue (no Initialize node needed)

The **📚 Prompt Library Queue** in ComfyUI-PromptLibrary emits a canonical
`sidecar_json` for the *current* selected prompt, including
`origin.prompt_library.library`, `group_name`, `group_id`,
`group_index` (zero-based), `group_position` (one-based), stable
`prompt_id`, and the queue index/total. Imported source metadata is
also preserved when present.

Connect its single `prompt` output to the generation text encoder and
its `sidecar_json` output **directly** to
**Image Utils · Save Image + Sidecar (Embedded)**. You can remove
**MR Sidecar Initialize (Generation)** from this new-generation flow.
Set the save node's `stage` to **generation**, and connect the actual
sampler seed to the saver's `seed` input (do not assume the Prompt Library
`source_seed` is the sampler's seed). Supply `positive_prompt` only if
the final prompt differs from the queue output; model, negative and
generation settings are optional.

For a generation-stage Prompt Library sidecar, the saver merges actual
runtime seed, model, negative prompt and supplied settings into
`origin.generation` / `prompts.generation`, without replacing
`origin.prompt_library`. Missing optional values do not clear fields.
Subsequent detail/refinement saves should use a non-generation `stage`
and an existing sidecar: the original generation provenance remains
unchanged and processing history is appended.

### Intelligent filenames for generation and detailer output

The existing **Image Utils · Save Image + Sidecar (Embedded)** node has
optional controls; the old `filename_prefix` + ComfyUI counter behavior is
unchanged if **filename_template** and **output_directory** are left blank.
Both old and new workflows keep the same node ID, PNG workflow metadata, and
PNG + .sidecar + optional .protection_mask output.

For your detailer flow, connect the full source `file_path` from Sequential
Image Loader to **source_name**, and set:

```text
output_directory: /workspace/ComfyUI/output_gpu0/Final
stage: after_detailer_pipe_and_upscaled
filename_template: %input_name%_%stage%_%tracked_count%
counter_padding: 4
collision_policy: append_revision
```

For source `culled_for_detailing_0087.png` the result is:

```text
culled_for_detailing_0087_after_detailer_pipe_and_upscaled_0087.png
culled_for_detailing_0087_after_detailer_pipe_and_upscaled_0087.sidecar
culled_for_detailing_0087_after_detailer_pipe_and_upscaled_0087.protection_mask  (optional)
```

| Token | Meaning |
| --- | --- |
| `%prefix%` | The `filename_prefix` widget value (basename), included explicitly in custom templates |
| `%input_name%` | Source filename stem, without directory or extension |
| `%tracked_count%` | Immutable `origin.tracking_id`, otherwise numeric source suffix, otherwise allocated ID starting 0000 |
| `%aligned_counter%` | Counter parsed from current source filename suffix, falling back to tracked ID; useful when curated numbering differs from original generation order |
| `%counter%` | Independent collision-aware sequential output counter, starting at `counter_start` |
| `%stage%` | Current saver processing-stage name |
| `%seed%` | Connected seed, or original `origin.generation.seed`; `unknown` when unavailable |
| `%date%` / `%time%` | Server-local current date / time |
| `%batch%` | Three-digit current batch index |

**Curated renumbering:** If the image was originally `generated_0001.png`
but Image-Compare exported it as `curated_set_0087.png`, the original
`origin.tracking_id` might still be `0001`. To produce
`curated_set_0087_after_detailer_pipe_and_upscaled_0087.png` while
**preserving original lineage**, use `%aligned_counter%` instead of
`%tracked_count%`. These two tokens are intentionally different.

**Important: custom templates replace legacy prefix behavior.** If
`filename_template` is set, the saver uses it as the *entire filename*, and
does not automatically prepend `filename_prefix`. To include that field,
use `%prefix%` in your template. For example:

```text
filename_prefix: image_gen_2k
filename_template: %prefix%_%counter%
output_directory: trial2k
→ trial2k/image_gen_2k_0000.png
→ trial2k/image_gen_2k_0001.png
```

The preview now offers a **+ Filename prefix** button and explains when
the field is unused. Templates that deliberately use
`%input_name%_%stage%_%tracked_count%` are unchanged, and clearing the
template still uses ComfyUI's original `filename_prefix` behavior.

The optional explicit `tracking_id` input accepts 1–16 digits. If an
existing sidecar already has `origin.tracking_id`, a conflicting ID raises
an error rather than silently rewriting the original identity. Legacy
source filenames without a trailing numeric suffix receive increasing
IDs (0000, 0001, ...). Counter padding is preserved when the incoming
source has leading zeros. Batch outputs without `%batch%` automatically
receive distinct `_b000`, `_b001` suffixes.

The **collision policy** defaults to `append_revision`: a repeated save
of a tracked image becomes `..._v02.png`, while its tracking ID remains
unchanged. `error` refuses collisions; `increment_counter` advances
`%counter%` for filenames containing that token. Existing image,
sidecar, and mask companions are never knowingly overwritten. Each save
adds a compact `image-save` event including input filename, output
filename and directory, tracking ID, revision and stage. The full workflow
is included in history only when `include_current_workflow_in_history`
is enabled; **disable this for compact long-lived sidecars**, because
ComfyUI's standard PNG workflow metadata is still saved separately.

**Directory safety:** Relative `output_directory` values are resolved
below the configured ComfyUI output directory. Absolute paths work if
they are inside that root. To allow another location explicitly, set
`IMAGE_UTILS_ALLOWED_OUTPUT_DIRS` to a platform-separated list of trusted
absolute roots before starting ComfyUI. Symlink escapes outside permitted
roots are rejected. Files written to additional roots are saved, but their
image thumbnails may not appear in ComfyUI's normal output viewer.

A small on-node **filename-token picker and live estimate** appears in
the frontend. When dynamic inputs are connected, the estimate is only
illustrative: **Last save** displays the actual resolved path returned by
the backend after execution. As with other ComfyUI DOM widgets, a frontend
restart/refresh may be needed after upgrading the extension.

**Optional seed in the saver:** The saver never generates or changes image pixels.
Its `seed` input is only used to record the actual upstream generation seed when
initializing a sidecar, or to expand `%seed%` in a filename template. With the
default `-1`, it reuses `origin.generation.seed` from an incoming sidecar when
available. If you already use **MR Sidecar Initialize (Generation)**, you normally
do not need to connect the seed to the saver again.

ComfyUI automatically creates a *control after generate* widget for integer
inputs named `seed`. This is useful on **samplers** but not on a save node:
the saver now explicitly disables that auto-control, and the compact frontend
also hides the obsolete control if it is present in an older workflow.
The seed's underlying input is kept for backward compatibility.

### Compact saver panel with permanent image preview

**Image Utils · Save Image + Sidecar (Embedded)** now uses a compact
Pixaroma-style frontend. The native IMAGE / sidecar / protection / prompt
input **sockets** and all Python-side parameters are unchanged.

- **▾ Settings** expands or collapses the output/name/processing controls
  within a scrollable panel. It starts collapsed. Normal filename-prefix,
  template, directory, source filename, stage, tracking ID, counters and
  collision mode are available as editable fields, with token buttons and
  an estimated save-name preview.
- **PROVENANCE / ADVANCED** contains model, seed, optional negative
  prompt, generation settings JSON and workflow-history toggle. You do
  not need to scroll past these controls on every generation.
- An **always-visible preview area** below the toolbar shows the most recent
  saved image. Click the preview for a larger view. If a batch is saved,
  use the small previous/next controls below the preview.
- **⚙** opens a separate preferences dialog for preview height and
  whether settings are expanded. Preferences are kept in the node's
  workflow properties (not in the image sidecar), so they survive saving
  and reopening the workflow without creating extra input widgets.
- After execution, the node shows the actual saved filename/path. Before
  execution, the filename estimate may differ if a connected input,
  sidecar tracking ID or collision revision changes the result.

For images in ComfyUI's normal output folder, the preview uses the standard
`/view` endpoint. For explicitly allowed external output folders, the
backend attempts to generate a bounded 1024-pixel thumbnail in ComfyUI's
temporary folder, without modifying the original output image. If this
optional thumbnail cannot be created, the actual file is still saved and
the UI displays a clear preview-unavailable message.

**Workflow compatibility:** The custom HTML controls are a frontend
facade over the **existing original widgets**, which remain in the node
and retain their exact order, names, values, connected inputs and
serialization. The long native controls are visually hidden, not removed.
The custom preview is non-serializable and only presentation settings are
added to the existing node's properties. The existing name-keyed snapshot
and migration warning/repair functionality remain active.

### Text-area labels and safe workflow widget migration

The saver has two multiline fields that ComfyUI ordinarily renders without
a heading. They are now visibly labeled **NEGATIVE PROMPT · optional**
(the upper large text box, before `model_name`) and
**GENERATION SETTINGS · JSON** (the lower box, after `model_name`).
The original widget names and order do **not** change, so existing graph
connections remain intact. You can leave the negative prompt blank and
the settings field at `{}`. Both fields matter only when the saver
initializes a new generation sidecar; an incoming `sidecar_json` takes
precedence.

Older ComfyUI versions can restore a workflow's `widgets_values`
positionally instead of by input name. If a saver gained new fields
between saves, its values might be shifted, e.g. `output_directory`
accidentally showing `generation`, an empty `stage`,
`counter_padding=0`, `counter_start=NaN`, or
`collision_policy=-1`.

For future saves, the saver now records a **name-keyed widget snapshot**
in its existing node `properties`. On load it uses this named mapping
(or ComfyUI's native `widgets_values_named` when available) to restore
values regardless of widget position. The non-serializable filename
preview is also explicitly excluded from positional saved widget lists.
No extra input widgets are added.

**Important limitation:** An already corrupted positional workflow
may contain plausible-looking but incorrect values, especially
`output_directory`, `stage` or `tracking_id`. The saver **will not
guess** what your original settings were. If it detects invalid
settings, an amber warning appears in the filename preview panel.
Select **Reset misaligned advanced settings** to deliberately reset
optional fields, keeping `filename_prefix`, `filename_template` and
existing connections. Review your desired output directory, stage,
tracking ID and counters before queueing, then save the workflow.
The backend refuses invalid settings before writing any files.

For an older workflow without obviously invalid values, the preview
also reminds you to check the settings once; re-saving it records the
named snapshot for future imports. A fresh node should load normally.

## Lifetime provenance and embedded backup (new)

A sidecar is a **persistent lifetime record**, not just a temporary prompt
override. The original generation metadata is captured by Image-Compare on the
first cull/export and stored under `origin`, including saved ComfyUI execution
graph, workflow, seed input values, and prompt inputs where available. Some
dynamic prompt nodes only save their inputs rather than the final expanded text;
the record makes this distinction clear rather than inventing a resolved prompt.

Two additional nodes make the record follow processed images:

**Image Utils · Append Processing Event** takes `sidecar_json` from Image
Sidecar Loader, the *actual prompt text* used in a detailer, a stage label
(e.g. `eye-detailer`), optional settings JSON, input filename and seed. It
appends an entry to `history` and passes the complete sidecar JSON onward
without replacing `origin`.

**Image Utils · Save Image + Sidecar (Embedded)** takes the processed IMAGE
and optional updated `sidecar_json` and saves both the new PNG and its JSON `.sidecar`.
It ALSO embeds a compressed PNG iTXt backup with key `image_sidecar`, and
preserves ComfyUI's usual `prompt` and `workflow` PNG metadata. It can
optionally archive the current execution graph and UI workflow in the
`image-save` history entry (enabled by default). Select it as your Save Image
node for this stage.

For example:

```text
Sequential Image Loader IMAGE ────────────────> detailer ──────> Save Image + Sidecar (Embedded)
                     file_path                   ▲                      ▲
                         │                       │                      │
                         ▼                       │                      │
                 Image Sidecar Loader            │                      │
                         │ json                  │                      │
                         ├────> Tag Checker ────> Prompt Selector       │
                         │                              │               │
                         │                         actual prompt        │
                         │                              │               │
                         └──────> Append Processing Event <─────────────┘
                                  stage=eye-detailer
                                  settings_json={"denoise":0.2}
```

(The selected prompt connects to your text encoder **and** Append Processing
Event. The output from Append Processing Event connects to the Save node's
`sidecar_json` input.)

If the external sidecar goes missing, **Image Sidecar Loader automatically
recovers the embedded `image_sidecar`** from the PNG. An external sidecar takes
precedence when present because it may contain later edits. Image-Compare also
uses the same precedence and has a **Provenance** viewer and explicit **Restore
Sidecar** action.

Sample lifetime record:

```json
{
  "version": 1,
  "tags": ["eyes-closed"],
  "controls": {},
  "prompts": {},
  "origin": {
    "source_filename": "original.png",
    "seeds": [{"value": "12345"}],
    "metadata": {"workflow": {"nodes": ["original-generation"]}}
  },
  "history": [
    {"stage": "select-sort", "timestamp": "2026-11-12T12:00:00+00:00"},
    {
      "stage": "eye-detailer",
      "timestamp": "2026-11-12T12:10:00+00:00",
      "actual_prompt": "Naturally closed eyelids, no iris",
      "settings": {"denoise": 0.2}
    },
    {"stage": "image-save", "output_filename": "detailer_00001_.png"}
  ]
}
```

**Save is currently PNG-only** for embedded backups. Images and external
sidecars are saved together; the PNG itself also contains the recovery copy.
Removing both the PNG metadata and the external sidecar is irreversible.
The existing nodes remain read-only; only Save Image + Sidecar writes new
output images. This node doesn't modify input images.

## Persistent protection masks: save and resume later

The existing **Image Utils · Save Image + Sidecar (Embedded)** node now has
an **optional `protection_mask: MASK` input**. Connect the accumulated
`protect_mask` output from **LC Pipe Out** (not an individual detailer's
per-stage MASK) to save the protection regions built up by all previous
LoneCat / MR pipe detailers.

For a saved image named `detailer_00001_.png`, the three companion records are:

```text
detailer_00001_.png             ← rendered image + embedded sidecar JSON
detailer_00001_.sidecar         ← editable JSON provenance, prompts, controls
detailer_00001_.protection_mask ← accumulated mask (lossless binary)
```

The `.protection_mask` file is a **compressed NPZ archive with a custom
extension**, containing a single **float32 (H,W) mask** and format version,
not a PNG or plain-text JSON. This preserves mask strengths and soft
feathered edges without the quantization of an 8-bit image. A batch of
images saves **one matching mask per output image**. Batch size and spatial
dimensions must match the saved images; mismatches fail instead of
silently broadcasting a mask onto the wrong image. Without an attached
mask, the Save node's original PNG + JSON behavior is unchanged.

### Save the accumulated mask

```text
Final MR Lazy Detailer ── LC_PIPE ─────► LC Pipe Out
                                           │           │
                                      IMAGE│           │protect_mask
                                           │           │
                                           ▼           ▼
                                    Save Image + Sidecar (Embedded)
                                           ▲
                                           │sidecar_json (as before)
```

Saving an explicit protection mask also records its companion filename in
the saved JSON's `image-save` history entry. **The mask itself is stored
only in the binary companion file**: PNG embedded metadata backs up the
JSON sidecar, not the protection mask. Transfer all three files if moving
to another machine or GPU pod.

### Read the mask and place it back in an LC pipe

Add **MR Load Protection Into Pipe** under
**Image Utils / MR Lazy Detailers**. Connect the current loaded image
and its **full filename STRING** from Sequential Image Loader:

```text
Sequential Image Loader ── file_path ────────────────────┐
                         IMAGE ────────────────────┐     │
                                                  ▼     ▼
Existing LC Pipe (in/edit) ── LC_PIPE (optional) ─► MR Load Protection Into Pipe
                                                           │
                                                           ├─ LC_PIPE → next MR Lazy Detailer
                                                           ├─ MASK    → optional mask preview
                                                           └─ found   → BOOLEAN
```

The loader reads `<stem>.protection_mask` (or the unambiguous
`<image filename>.protection_mask` variant). It attaches the saved mask
under `lc_protect` and calculates a **new LoneCat image fingerprint for
the current loaded IMAGE**. This is necessary because a saved 8-bit PNG
may have slightly different pixel values from the in-memory IMAGE that
was originally detailed. The stored mask is not altered.

You can pass an **optional existing LC_PIPE** to preserve your model, VAE,
conditioning, seed and sampler settings. Without it, the node creates a
minimal pipe holding just the image and protection; downstream detailers
still need their required sampling/model settings from an earlier LC Pipe.
When replacing a pipe's image, the node clears old cached `lc_found`
SAM3 detections. Existing protection in the input pipe is **replaced by
the saved mask**, rather than accidentally mixing protection from
different processing sessions.

The loader's **missing_policy** defaults to `error` to avoid silently
losing protections. Select `empty` only if a mixed folder intentionally
contains some images without mask companions: then `found=false` and the
pipe carries no protection for those images. Read and restore are
single-image operations because each companion belongs to one saved
image; feed one image at a time when iterating a folder.

Mask restore requires the same image geometry and spatial alignment.
Resizing, cropping, or moving features after saving would need a
corresponding mask transform; this loader intentionally refuses
dimension mismatches instead of retagging a misaligned mask.

## Operational notes

- The reader looks for files on the **ComfyUI backend's filesystem**. If ComfyUI runs on a GPU pod, you must copy the images and matching sidecars to that pod.
- Spaces and Unicode characters in image names work normally. Filenames are handled as file paths, not shell commands.
- The Image Sidecar Loader follows normal ComfyUI dependency caching. Loading a different image path refreshes its metadata; editing an existing sidecar at the same path does **not** automatically invalidate the cached result. This is intentional for immutable per-image sidecars, and avoids unnecessary re-execution of tag/prompt/detailer branches.
- The loader, extractors, routing, and inline previews do not modify input images or sidecars.
- A configurable **Add Output** node with dynamically typed sockets can be developed later. It requires synchronized Python/backend and JavaScript/frontend socket definitions to behave reliably with differing images.


## MR lazy LoneCat pipe detailers (experimental)

This is an **additive** integration with
[lonecatone23/ComfyUI_LC_MaskMaker_nodes](https://github.com/lonecatone23/ComfyUI_LC_MaskMaker_nodes).
It does **not** edit, unregister, monkeypatch, or replace the original LoneCat
detailers. Existing workflows using the original node IDs remain unchanged.

Five additional nodes are available under **Image Utils / MR Lazy Detailers**:

| Node | Purpose |
| --- | --- |
| **MR Lazy Smart Detailer (pipe)** | Runs the installed LC Smart Detailer (pipe) without being an independent OUTPUT_NODE |
| **MR Lazy Character Detailer (pipe)** | Equivalent adapter for LC Character Detailer (pipe) |
| **MR VRAM Cache Clear (Inline)** | Passes any value through unchanged; clears caches **only if requested by downstream** |
| **MR Conditional Preview Sink** | Conditional multi-input IMAGE/MASK previews plus on-node SKIPPED/SELECTED lamp |
| **MR Pipe Image Replace (Preserve Protection)** | Replaces LC_PIPE's image after an external processing stage while retaining accumulated LC protection |

### Preserve accumulated protection across a SEGS detailer

Use **MR Pipe Image Replace (Preserve Protection)** when an external
image-only processing stage changes pixels without changing the image's
shape or alignment. The node takes exactly **two required inputs**:
`pipe: LC_PIPE` and `image: IMAGE` (the processed result), and returns
**one `LC_PIPE` output**. It is a non-output node and doesn't force
an otherwise bypassed lazy branch.

```text
MR Lazy Detailer 1 → MR Lazy Detailer 2 → MR Lazy Detailer 3
                                                │ LC_PIPE
                                                ▼
                                            LC Pipe Out
                                            │         │
                                            │ pipe    └─ IMAGE → SEGS Detailer ── IMAGE ─┐
                                            │                                          │
                                            ▼                                          ▼
                                          MR Pipe Image Replace (Preserve Protection)
                                                               │ LC_PIPE
                                                               ▼
                                                       Final MR Lazy Detailer
```

**Connect `LC Pipe Out.pipe` to the MR node's `pipe` and the output
image from SEGS to its `image` input.** The separate LC Pipe Out
`protect_mask` output and the SEGS mask output are **not needed**.
The SEGS edit does not contribute any new protection; only the masks
from prior LC detailers are retained. The final LC/MR detailer then
merges its newly processed region with those existing masks.

Why this is necessary: LC MaskMaker stores the accumulated mask under
`pipe["lc_protect"]` as both a tensor and a fingerprint of the image
it protects. LC Pipe (in/edit) preserves that dictionary but doesn't
update its fingerprint when a new image is inserted. The following
detailer therefore treats the old protection as stale and uses only
its own mask. The MR replacement node:

1. Verifies the existing pipe's original image is well formed.
2. Verifies the original protection fingerprint is **valid for the
   original image** (refuses to revive a preexisting stale mask).
3. Validates that the updated image has **identical batch, dimensions,
   and channels**, and the old mask exactly matches batch/height/width.
4. Copies the pipe, substitutes the processed image, and updates only
   the protection fingerprint using **LoneCat's exact fingerprint
   calculation**. The accumulated mask tensor and its pixels are unchanged.
5. Removes `lc_found` (cached SAM3 finds for the previous image);
   fresh detections can be computed as needed. All other pipe settings
   remain unchanged.

If the incoming pipe has **no previous protection mask**, image
replacement still works normally. If the SEGS stage resizes the image,
changes batch size, moves the subject substantially, or produces a stale
original mask, the safe approach is to reject the replacement or to
realign the mask separately—not to retag it blindly.

### Wiring with KJ Lazy Switch

For a stage controlled by a `no-face` tag:

```text
Get LC_PIPE from previous stage ───────────────┐
           │                                   │
           ▼                                   ▼
 MR Lazy Smart Detailer (pipe)               on_true
           │
           ├─ IMAGE ───────> MR Conditional Preview Sink.image_1
           ├─ MASK ────────> MR Conditional Preview Sink.mask_1
           │
           ▼
 MR VRAM Cache Clear (Inline)  [optional]
           │
           ▼
       on_false
           ├──────────► Lazy Switch KJ ──────► next LC pipe detailer
 JSON Tag Checker(has_tag: no-face) ── switch
           └──────────► MR Conditional Preview Sink.bypass
```

**KJ Lazy Switch:**
- `switch=true` / tag `no-face`: `on_true` (the original input LC_PIPE).
- `switch=false`: `on_false` (the processed output LC_PIPE).

**MR Conditional Preview Sink:**
- `bypass` must be connected to the **same** tag Boolean as the KJ switch.
- Optional lazy inputs: `image_1`, `image_2`, `mask_1`, `mask_2`.
- `bypass=true` requests **none** of the image/mask previews, reports SKIPPED.
- `bypass=false` requests only the **connected** preview inputs, then reports
  SELECTED and displays their resized temp PNGs.
- The preview UI status light indicates **selected vs skipped**; a selected
  detailer might have used ComfyUI cache rather than rerunning diffusion.
  It does not claim that a model was freshly executed.
- The sink is intentionally `OUTPUT_NODE=True` so that SKIPPED can be shown
  for every queued image. Its preview inputs are lazy, so this does not force
  the bypassed detailer branch. It is an independent **conditional** output.

The MR pipe detailers are **non-output nodes**, even though the LoneCat
originals are independent outputs. The MR adapters delegate the entire
execution to the actual installed LoneCat Python classes at runtime; they
retain its LC_PIPE updated image, protect mask, SAM3 hits, IMAGE/MASK outputs,
and internal preview UI. The adapters add an `images` UI alias for the
processed result to support the stock ComfyUI preview renderer.

**Important: avoid any independent output roots inside the lazy branch.**
LoneCat's existing **LC Preview Image**, **LC Preview Mask**, and **LC VRAM
Cache Clear** are marked `OUTPUT_NODE=True`. A standalone node of those types
connected to an MR detailer result can still force the detailer to execute,
regardless of the KJ switch. Replace with **MR Conditional Preview Sink**
for mask/image preview and **MR VRAM Cache Clear (Inline)** for cleanup.
The older Image-Utils inline preview nodes are also safe, provided their
passthrough IMAGE is consumed by the selected branch.

**Load order and safety:** Image-Utils does not import LoneCat at package
import time. The adapters resolve the original ComfyUI node IDs when their
schema is requested and on execution. If LoneCat is missing, no other Image
Utils node is affected and the MR adapter raises an actionable error if used.
The adapter validates that upstream still exposes `LC_PIPE, IMAGE, MASK` and
an LC_PIPE input, and uses an upstream class instance for its normal detail
logic. If a LoneCat update changes the interface, update the adapter.

**Testing:** Unit tests mock LoneCat and exercise schema resolution,
pipe-result preservation, skip/active lazy input requests, preview writes,
and inline VRAM pass-through. GPU execution and the actual classic/Nodes 2.0
frontend still require verification on your ComfyUI instance.

### Suggested smoke test

1. Upgrade both Image-Utils and LoneCat, restart ComfyUI.
2. Add an **MR Lazy Smart Detailer (pipe)** and a **KJ Lazy Switch** with the
   incoming pipe wired to `on_true`, MR processed pipe to `on_false`.
3. Wire `no-face` into both `switch` and **MR Conditional Preview Sink.bypass**.
4. Wire MR detailer IMAGE and MASK outputs into the preview sink's image/mask
   inputs. Use MR inline VRAM-clear if desired.
5. Queue an image with `no-face`. Check the sink is SKIPPED, the MR
   detailer does not run, and the original LC pipe reaches the next stage.
6. Queue one without `no-face`. Check the detailer runs (or is cached)
   and the pipe image/protect masks reach the next stage.

If an MR detailer still runs on a bypassed image, look for extra output roots
connected to that branch, including LC Preview Mask and older VRAM-clear
nodes.


## Standalone sidecar-driven detailer LoRAs

Use **MR Sidecar LoRA Stack** and **MR Lazy LoRA Loader** (Image Utils / MR Lazy Detailers).
Connect the Sequential Image Loader's file_path to Image Utils · Image Sidecar Loader,
then connect its json output to MR Sidecar LoRA Stack. Set stage to the exact
sidecar controls key, e.g. face_detailer, eye_detailer, hand_detailer, or a custom stage.
Connect lora_rows to MR Lazy LoRA Loader, and connect the intended base MODEL
and optional CLIP. Use the returned MODEL/CLIP in that stage's pipe or detailer.

The sidecar contract is controls.<stage>.lora_rows: an ordered JSON array of
objects with on (boolean), lora (relative filename), and strength (number).
Missing uses fallback_rows (default []), or set missing_policy to error to
verify exported images contain the expected override. Explicit [] is a valid
override and applies no LoRAs. Disabled and zero-strength rows are skipped.
The resolver's summary and using_override outputs can be inspected without
loading any models.

Click **Fallback LoRAs** on the resolver to open a model-selector dialog. It reads
ComfyUI's live LoRA catalogue, supports enabled toggles, strengths, row addition,
removal and ordering, and saves to the existing fallback_rows widget. No manual
JSON editing is needed; Copy stack JSON is available for comparison. Set
missing_policy to **force fallback** to ignore connected sidecar overrides, or
disconnect the optional sidecar_json socket to work with defaults alone. Set it
to **error** to require an exported sidecar override. For an A/B test, keep the
same input image, seed, prompt, model and all detailer controls constant and
compare the resolved lora_rows output in both modes before comparing the images. The loader uses native ComfyUI model patching; both model
and connected CLIP receive the same strength. If CLIP is omitted, only MODEL
is patched. Start each stage from its intended base model, not the previous
stage's patched model unless accumulation is intentional.

Both nodes are non-output nodes. For lazy execution keep the loader, pipe
construction and detailer exclusively on the processed branch of your lazy
switch; an independent consumer of the patched model can force execution.
The loader logs actual execution and enabled rows with debug enabled.
A cached result may produce no new execution log. For testing a bypass, use
an uncached image/stack and verify the stage loader is not executed; then
enable the stage and vary a strength. ComfyUI owns execution caching; this
implementation does not introduce a separate model or LoRA weight cache.
No LC loader title convention or Image Playground API injection is required.


### MR Detailer Info (geometry diagnostics)

Both MR Lazy Detailer (pipe) nodes now append a fourth, STRING `info`
output. Existing pipe, image and mask output indices remain unchanged.
Connect it to **MR Detailer Info** to inspect the native selected detection
boxes, actual padded crop, estimated original-feature occupancy, grown mask
occupancy, LC target dimensions, linear scale and effective sampler settings.
The viewer supports copying a formatted report or raw versioned JSON.

The viewer is an output node: when enabled, it independently requests its
connected detailer. Connect its optional `bypass` input to the same Boolean
used by the detailer's KJ Lazy Switch, or disable/remove the viewer when
not debugging. The reported geometry may be served from ComfyUI's cache.

Diagnostics reuse LC's actual region-builder output with no additional SAM3
or diffusion pass, no global patch, and no change to the fixed-resolution
sampling path. Native mask association is based on overlap with the grown
region, so a merged region can contain multiple original detections. For an
unsupported LC implementation the detailer runs unchanged and reports
geometry unavailable. Adaptive geometry and learned upscaling are not enabled
by this diagnostic change.


### MR Adaptive Configuration (experimental)

Connect the `adaptive_config` STRING output to either MR Lazy Detailer.
The resolver accepts `sidecar_json` and a stage name such as
`face_detailer`, `eye_detailer`, or `hand_detailer`. Auto mode overlays
stage controls on the local fallback JSON; force fallback ignores the
sidecar; local overrides additionally applies the sparse overrides JSON.
The `source_summary` output contains the value and provenance of each field.

Example fallback JSON (experimental, not calibrated defaults):

```json
{
  "geometry_mode": "adaptive",
  "target_occupancy": 0.65,
  "reference_size": 256,
  "grow_exponent": 0.5,
  "feather_exponent": 0.5,
  "min_padding": 0,
  "max_padding": 128,
  "upscale_mode": "adaptive",
  "upscale_factor": 3.0,
  "min_upscale_factor": 1.0,
  "max_upscale_factor": 4.0,
  "upscale_exponent": 0.25,
  "min_resolution": 512,
  "max_resolution": 2048,
  "min_feature_size": 32,
  "small_region_policy": "skip"
}
```

The same keys are exported flat in `controls.<stage>` by Image Playground.
Native feature size is the square root of its bounding-box area. In adaptive
geometry, the grow and feather widget values are references at reference_size,
unless the policy explicitly supplies grow or feather. LC's grown-mask and
repaint margins are budgeted before adaptive padding. Merged support regions
are recomputed as a group; boundary clipping and mandatory support may prevent
the occupancy target from being reached.

Relative upscale uses a constant factor; adaptive upscale applies the size
ratio to the configured exponent. Both are bounded by max_upscale_factor and
max_resolution (square root of diffusion area). Fixed upscale with adaptive
geometry also respects these caps. Dimensions are snapped down to LC's
alignment. Skip policy leaves tiny or under-resolution regions unchanged and
does not add them to the protection mask; diffusion policy waives the minimum
size/resolution checks but never the maximum caps. No learned upscaler yet.

Unconnected config, or both modes fixed, retains the original LC path.
Adaptive mode requires compatible LC internals; incompatible versions fail
explicitly rather than silently changing the requested policy. The Info output
contains the resolved policy, actual crop, effective grow/feather/padding and
per-region processing or skip reason. The original redraw kernel still
handles Lanczos, diffusion, tone match and compositing.


### Native MR detailer bypass

Both MR Lazy Detailer (pipe) nodes accept an optional BOOLEAN `bypass`.
True skips the upstream LC implementation before SAM3 detection, adaptive
geometry, VAE or diffusion. False or unconnected retains normal detailing.
Connect the existing KJ bypass Boolean directly to the detailer and use its
pipe output directly for the next stage; an external KJ switch is no longer
needed for this branch.

On bypass, the output image is unchanged, the incoming pipe is returned
unchanged when using its image, the stage MASK is all zeros (one per input
frame), and info reports `bypassed`. Existing accumulated protection and
SAM3 cache remain in the pipe. A separately wired image takes precedence;
the pipe is copied and any protection/detection metadata whose fingerprint
does not match that image is discarded, not retagged.

Optional model, VAE, conditioning, elements and adaptive configuration sockets
are lazy and requested only when detailing is selected. Required input
connections and other independent output roots can still execute, and normal
ComfyUI graph validation still applies. The detailer itself is still a
non-output node.

With native bypass, leave MR Detailer Info's bypass unconnected to see the
actual bypass report. Its optional bypass is still useful with legacy external
KJ switches or when you do not want to request the report at all.


### Crop inspector and paired-eye detailing

Enable the optional `capture_crops` Boolean widget on an MR lazy detailer,
run it, and click **Inspect crops** on its connected MR Detailer Info.
Choose a frame/region, preview layer and zoom. The report includes actual
crop margins (left/top/right/bottom), effective grow/feather/padding,
the LC repaint ring and mean feather/repaint mask values.

Views include the native crop, detection bounding box, original and grown
masks, feathered compositing mask, repaint mask, blend alpha, reconstructed
Lanczos input before VAE encoding, and actual final composited crop. The
mask and Lanczos previews reproduce the installed LC kernel's calculations;
they do not run another detector, VAE or sampler. Mask occupancies for soft
masks are mean weights, not binary area. Previews are temporary PNGs,
limited to 16 regions per execution and 1024 pixels on the longest side.
Disable capture when not debugging; old preview references can expire
when ComfyUI clears its temp directory.

For a single-subject eye detailer using detection prompt `eye:2`, set
`"region_grouping": "pair_selected"` in the adaptive configuration (requires
`"geometry_mode": "adaptive"`). Exactly two selected masks share one
crop and sampler invocation. Their masks are unioned without filling the
bounding rectangle; grow and feather scale from the larger individual
detection, not the gap between them. Normal LC repaint and compositing
still apply. Occupancy uses the combined bounding box, including the gap;
native mask occupancy remains the union of the actual eye masks. One
detection is handled normally; more than two fall back to normal grouping
with a warning. This does not identify which person a mask belongs to:
use it only on images where the two selected eyes belong to the same
subject. The default `independent` preserves prior behaviour.


### Connected-component scaling and crop comparison

For single-subject eye detailing, use the detection prompt `eye` and
set the adaptive policy to:

```json
{
  "region_grouping": "union_selected",
  "scale_reference": "largest_component"
}
```

Adaptive geometry is required. All selected masks in each frame are unioned
into one shared crop and redraw. Native connected components are measured
before grow, using 8-connectivity and SciPy (already a ComfyUI dependency).
The largest component by foreground pixel count supplies its bounding-box
equivalent size for grow, feather and adaptive upscale. The combined box
still controls crop occupancy and the overall diffusion area cap still applies.
No holes are filled and no component is removed by this measurement.
Relative upscale is unchanged by the scale reference itself.

The default `scale_reference: auto` uses component scaling for
`union_selected` but preserves the previous behavior for other grouping modes.
Explicit `combined_bbox` uses the whole region; `largest_component` may
also be used with adaptive independent or pair-selected grouping.
Union grouping does not validate subject identity or filter erroneous masks.
Use it on a single subject only.

The crop inspector now defaults to Before / after when both captures exist.
The two panes share zoom and scroll position; Fit restores a common fit scale.
Other mask views remain selectable. Yellow bounding boxes show native components
when component scaling is active, and cyan identifies the scale reference.
Comparison uses the actual native crop immediately before and after that
region's redraw, including tone matching and compositing, not the decoded patch.
Existing temporary preview size and region limits still apply.


### Restrict detailers with a painted selection mask

Both MR Lazy pipe detailers expose a lazy optional `selection_mask` MASK
socket, `selection_mode` (include/exclude), `selection_overlap` (0.01–1,
default 0.5), and `selection_empty_policy` (skip/unrestricted).
White pixels select an object in include mode or reject it in exclude mode.
Overlap is measured against each native connected component's foreground
area, before adaptive grouping, growth and feathering. Accepted components
retain their entire native shape; crop context and feathering can extend
outside the selection. This is not a hard compositing boundary.
A combined detection containing several people can be partially selected
without modifying cached SAM3 masks. Detection still runs on the full image.

Unconnected means unrestricted. An all-black connected include mask selects
nothing unless empty policy is unrestricted (useful for optional sidecar
polygons); empty exclude masks exclude nothing. A single mask broadcasts
across a batch; otherwise mask and image batch counts must match. Nonempty
masks are resized only when aspect ratios agree within 1%; cropping or
reframing still requires an aligned mask. No automatic reading of the pipe's
generic mask or lc_protect occurs.

Wire a Load Image MASK or a named sidecar polygon extractor MASK into the
socket. For a manually selected face, use include and draw a generous blob.
For an optional named focus mask from Image Playground, choose unrestricted
empty policy if images without a focus mask should detail normally.
With capture_crops enabled, the inspector includes a full-frame selection
overview (blue selection, green accepted, red rejected), even if all
detections are rejected. The report contains per-component overlap and
acceptance. Unsupported upstream detection hooks fail closed when a mask
is supplied. Native bypass does not request the selection mask.
