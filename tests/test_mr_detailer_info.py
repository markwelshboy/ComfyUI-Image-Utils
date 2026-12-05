import importlib.util
import json
import sys
import types
import unittest
from pathlib import Path

import numpy as np

spec = importlib.util.spec_from_file_location("detailer_info_test", Path(__file__).resolve().parents[1] / "mr_detailer_info.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def _box(mask):
    ys, xs = np.where(mask > .5)
    if len(xs):
        return [int(xs.min()), int(ys.min()), int(xs.max())+1, int(ys.max())+1]
    return None


def _regions(masks, grow, feather, padding, w, h):
    return [(m, [0, 0, w, h]) for m in masks]


def _target(w, h, res):
    return (w*4, h*4)


def _run(image, masks, s):
    done = 0
    for frame in masks:
        for region, box in _regions(frame, s["grow"], s["feather"], s["padding"], image.shape[2], image.shape[1]):
            done += 1
    return image, "mask", done


I = types.SimpleNamespace(_run=_run, _regions=_regions, _box=_box, _target=_target)


class Smart:
    def _smart(self, image, masks, settings):
        return _run(image, masks, settings)

    def run(self, image, masks, settings):
        return {"result": self._smart(image, masks, settings), "ui": {"lc_inpaint_note": ["tested"]}}


class Character(Smart):
    def _one(self, image, masks, settings):
        return I._run(image, masks, settings)

    def run(self, image, masks, settings):
        return {"result": self._one(image, masks, settings)}


class InfoTests(unittest.TestCase):
    def test_geometry_preserves_original_engine(self):
        image = np.zeros((1, 100, 80, 3))
        mask = np.zeros((100, 80))
        mask[10:90, 10:70] = 1
        settings = dict(res=400, grow=4, feather=8, padding=10, denoise=.35, blend=1, cfg=1)
        for instance in (Smart(), Character()):
            with self.subTest(instance=type(instance).__name__):
                kwargs = dict(image=image, masks=[[mask]], settings=settings)
                response, info = module.run_with_info(instance, kwargs)
                data = json.loads(info)
                self.assertIs(response["result"][0], image)
                self.assertEqual(data["regions_processed"], 1)
                r = data["frames"][0]["regions"][0]
                self.assertEqual(r["native_size"], [60,80])
                self.assertEqual(r["crop_size"], [80,100])
                self.assertEqual(r["diffusion_size"], [320,400])
                self.assertEqual(r["linear_scale"], 4)
                self.assertAlmostEqual(r["native_bbox_occupancy"], .6)
                self.assertAlmostEqual(r["native_mask_occupancy"], .6)
                self.assertIn("60.0%", module.format_info(data))
                self.assertNotIn("_smart", vars(instance))
                self.assertNotIn("_one", vars(instance))
                self.assertIs(I._run, _run)
                self.assertEqual(json.loads(module.run_with_info(instance, dict(kwargs, masks=[[]]))[1])["state"], "no-regions")

    def test_viewer_bypass_and_unconnected(self):
        viewer = module.MRDetailerInfo()
        self.assertTrue(viewer.OUTPUT_NODE)
        self.assertEqual(viewer.check_lazy_status(bypass=True), [])
        self.assertEqual(viewer.check_lazy_status(enabled=False), [])
        self.assertEqual(viewer.check_lazy_status(), ["info"])
        self.assertEqual(viewer.check_lazy_status(info="{}"), [])
        dynprompt = types.SimpleNamespace(get_node=lambda _: {"inputs": {}})
        self.assertEqual(viewer.check_lazy_status(unique_id="1", dynprompt=dynprompt), [])
        self.assertEqual(viewer.show(bypass=True)["ui"]["mr_detailer_info"][0]["json"], "")
        self.assertIn("Skipped", viewer.show(bypass=True)["ui"]["mr_detailer_info"][0]["text"])


if __name__ == "__main__":
    unittest.main()
