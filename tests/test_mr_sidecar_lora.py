"""Sidecar LoRA resolution and model patching without a GPU."""
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
name = "image_utils_lora_test_package"
spec = importlib.util.spec_from_file_location(
    name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
pack = importlib.util.module_from_spec(spec)
sys.modules[name] = pack
spec.loader.exec_module(pack)


def row(filename="face.safetensors", strength=0.8, on=True):
    return {"on": on, "lora": filename, "strength": strength}


class SidecarLoRATests(unittest.TestCase):
    def test_stage_isolation_fallback_and_explicit_empty(self):
        resolver = pack.MRSidecarLoRAStack()
        doc = {"controls": {"face_detailer": {"lora_rows": [row()]},
                            "eye_detailer": {"lora_rows": []}}}
        face = resolver.resolve(json.dumps(doc), "face_detailer")
        self.assertEqual(json.loads(face["result"][0]), [row()])
        self.assertTrue(face["result"][1])
        self.assertEqual(face["ui"]["mr_lora_resolved"][0],
                         {"stage": "face_detailer", "source": "sidecar", "rows": [row()]})
        eye = resolver.resolve(json.dumps(doc), "eye_detailer", json.dumps([row()]))
        self.assertEqual(json.loads(eye["result"][0]), [])
        self.assertTrue(eye["result"][1])
        hand = resolver.resolve(json.dumps(doc), "hand_detailer", json.dumps([row("hands.safetensors")]))
        self.assertEqual(json.loads(hand["result"][0]), [row("hands.safetensors")])
        self.assertFalse(hand["result"][1])
        with self.assertRaisesRegex(ValueError, "Missing sidecar"):
            resolver.resolve("{}", "face_detailer", missing_policy="error")
        self.assertFalse(resolver.OUTPUT_NODE)
        self.assertFalse(pack.MRLazyLoRALoader.OUTPUT_NODE)

    def test_manual_fallback_and_sidecar_have_identical_rows(self):
        resolver = pack.MRSidecarLoRAStack()
        fallback = json.dumps([row("face.safetensors", 0.65), row("off.safetensors", 0.3, False)])
        doc = {"controls": {"face_detailer": {"lora_rows": json.loads(fallback)}}}
        manual = resolver.resolve(stage="face_detailer", fallback_rows=fallback)
        sidecar = resolver.resolve(doc, "face_detailer", fallback)
        forced = resolver.resolve(doc, "face_detailer", fallback, "force fallback")
        self.assertEqual(manual["result"][0], sidecar["result"][0])
        self.assertEqual(forced["result"][0], sidecar["result"][0])
        self.assertFalse(manual["result"][1])
        self.assertTrue(sidecar["result"][1])
        self.assertFalse(forced["result"][1])
        self.assertEqual(forced["ui"]["mr_lora_resolved"][0]["rows"], [row("face.safetensors", 0.65)])
        self.assertIn("forced fallback", forced["result"][2])
        changed = resolver.resolve({"controls": {"face_detailer": {"lora_rows": []}}},
                                   "face_detailer", fallback, "force fallback")
        self.assertEqual(changed["result"][0], manual["result"][0])
        self.assertEqual(resolver.resolve("not JSON", "face_detailer", fallback,
                                         "force fallback")["result"][0], manual["result"][0])
        self.assertIn("sidecar_json", resolver.INPUT_TYPES()["optional"])

    def test_invalid_and_canonical_stack(self):
        resolver = pack.MRSidecarLoRAStack()
        for invalid in (None, "[]", [row("../bad.safetensors")],
                        [row("", on=True)], [row(strength=float("nan"))]):
            with self.assertRaises(ValueError):
                resolver.resolve({"controls": {"face_detailer": {"lora_rows": invalid}}}, "face_detailer")
        first = resolver.resolve({"controls": {"face_detailer": {"lora_rows": [row()]}}}, "face_detailer")
        second = resolver.resolve({"tags": ["mouth-closed"], "controls": {
            "face_detailer": {"lora_rows": [row()]}}}, "face_detailer")
        self.assertEqual(first["result"][0], second["result"][0])

    def test_no_active_rows_do_not_import_or_load_weights(self):
        model, clip = object(), object()
        with mock.patch.dict(sys.modules, {"folder_paths": None, "comfy": None}):
            self.assertEqual(pack.MRLazyLoRALoader().apply(
                model, json.dumps([row(on=False), row(strength=0)]), False, clip),
                (model, clip))

    def test_order_strength_clip_and_no_cross_stage_state(self):
        calls = []
        comfy = ModuleType("comfy")
        comfy.sd = ModuleType("comfy.sd")
        comfy.utils = ModuleType("comfy.utils")
        def patch(model, clip, weights, sm, sc):
            calls.append((weights, sm, sc))
            return (model + (weights,), clip + (weights,) if clip is not None else None)
        comfy.sd.load_lora_for_models = patch
        comfy.utils.load_torch_file = lambda path, safe_load: path
        paths = SimpleNamespace(get_full_path_or_raise=lambda category, filename: filename)
        with mock.patch.dict(sys.modules, {"comfy": comfy, "comfy.sd": comfy.sd,
                             "comfy.utils": comfy.utils, "folder_paths": paths}):
            node = pack.MRLazyLoRALoader()
            raw = json.dumps([row("a.safetensors", .5), row("off.safetensors", on=False),
                              row("b.safetensors", -.2)])
            self.assertEqual(node.apply((), raw, False, ()),
                             (("a.safetensors", "b.safetensors"), ("a.safetensors", "b.safetensors")))
            self.assertEqual(calls, [("a.safetensors", .5, .5), ("b.safetensors", -.2, -.2)])
            self.assertEqual(node.apply((), json.dumps([row("c.safetensors")]), False),
                             (("c.safetensors",), None))
            self.assertEqual(calls[-1], ("c.safetensors", .8, 0.0))


if __name__ == "__main__":
    unittest.main()
