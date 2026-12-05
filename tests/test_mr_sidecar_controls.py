import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
name = "mr_control_test_package"
spec = importlib.util.spec_from_file_location(name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
pack = importlib.util.module_from_spec(spec)
sys.modules[name] = pack
spec.loader.exec_module(pack)


class DevelopmentControlTests(unittest.TestCase):
    def test_panel_sources_and_types(self):
        node = pack.MRSidecarControlPanel()
        rows = [
            dict(id="a", name="Grow", path="grow", type="FLOAT", default=4.0, override=1.5, override_enabled=True),
            dict(id="b", name="Enabled", path="enabled", type="BOOLEAN", default=True),
            dict(id="c", name="Feather", path="feather", type="INT", default=12),
            dict(id="d", name="Text", path="$.prompts.test", type="STRING", default="default"),
        ]
        doc = {"controls": {"eye_detailer": {"grow": 0, "enabled": False}}, "prompts": {"test": ""}}
        raw = json.dumps(rows)
        auto = node.resolve("eye_detailer", "auto", raw, doc)
        self.assertEqual(auto["result"][:4], (0.0, False, 12, ""))
        self.assertEqual([p["source"] for p in auto["ui"]["mr_controls"]], ["sidecar", "sidecar", "default", "sidecar"])
        self.assertEqual(len(auto["result"]), 32)
        self.assertEqual(node.resolve("eye_detailer", "force defaults", raw, doc)["result"][:4], (4.0, True, 12, "default"))
        self.assertEqual(node.resolve("eye_detailer", "local overrides", raw, doc)["result"][:4], (1.5, False, 12, ""))
        self.assertEqual(node.resolve("eye_detailer", "auto", raw)["result"][:4], (4.0, True, 12, "default"))
        self.assertFalse(node.OUTPUT_NODE)
        doc["controls"]["eye_detailer"]["grow"] = "bad"
        with self.assertRaisesRegex(ValueError, "Expected FLOAT"):
            node.resolve("eye_detailer", "auto", raw, doc)

    def test_prompt_modes_and_lazy_inputs(self):
        node = pack.MRSidecarPromptOverride()
        doc = {"controls": {"face_detailer": {"prompt_override": "original"}}}
        self.assertEqual(node.resolve("face_detailer", False, "replace", sidecar_json=doc, replace_prompt="other")["result"], ("original", "sidecar", False))
        self.assertEqual(node.resolve("face_detailer", True, "append", append_text="extra", sidecar_json=doc)["result"][0], "original\nextra")
        self.assertEqual(node.resolve("face_detailer", True, "replace", replace_text="internal", replace_prompt="", sidecar_json=doc)["result"][0], "")
        self.assertEqual(node.resolve("face_detailer", False, "append", fallback_prompt="fallback")["result"][0], "fallback")
        self.assertEqual(node.resolve("face_detailer", True, "append", sidecar_json=doc, append_prompt="external")["ui"]["mr_prompt"][0]["effective"], "original\nexternal")
        dyn = SimpleNamespace(get_node=lambda _: {"inputs": {"append_prompt": ["1",0], "replace_prompt": ["2",0]}})
        self.assertEqual(node.check_lazy_status(False, "append", unique_id="3", dynprompt=dyn), [])
        self.assertEqual(node.check_lazy_status(True, "append", unique_id="3", dynprompt=dyn), ["append_prompt"])
        self.assertEqual(node.check_lazy_status(True, "replace", unique_id="3", dynprompt=dyn), ["replace_prompt"])
        self.assertFalse(node.OUTPUT_NODE)


if __name__ == "__main__":
    unittest.main()
