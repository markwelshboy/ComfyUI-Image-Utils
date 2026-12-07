import importlib.util
import tempfile
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np
from PIL import Image

spec=importlib.util.spec_from_file_location("crop_test",Path(__file__).resolve().parents[1]/"mr_detailer_crops.py")
c=importlib.util.module_from_spec(spec)
spec.loader.exec_module(c)


class Tensor(np.ndarray):
    def unsqueeze(self,dim):
        return np.expand_dims(self,dim).view(Tensor)
    def clamp(self,lo,hi):
        return np.clip(self,lo,hi).view(Tensor)


def tensor(a):
    return np.asarray(a,dtype=np.float32).view(Tensor)


class CropTests(unittest.TestCase):
    def test_capture_disabled_and_margins(self):
        row={}
        c.capture_before(None,None,None,None,None,None,row,{})
        self.assertEqual(row,{})
        self.assertEqual(c.margins([10,20,30,40],[0,5,45,60]),[10,15,15,20])

    def test_capture_mask_layers_and_final_crop(self):
        image=tensor(np.ones((1,80,100,3))*.5)
        mask=tensor(np.zeros((80,100)))
        mask[20:40,30:60]=1
        region=mask.copy()
        box=[20,10,70,50]
        row={"native_bbox":[30,20,60,40]}
        settings={"feather":2,"blend":.5}
        lc=SimpleNamespace(blur=lambda t,s:t, grow=lambda t,s:t,
                           _ring=lambda f:8,torch=SimpleNamespace(maximum=np.maximum))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules,{"folder_paths":SimpleNamespace(get_temp_directory=lambda:tmp)}):
            report={"capture_crops":True}
            c.capture_before(lc,image,[mask],region,box,settings,row,report)
            self.assertNotIn("preview_warning",row)
            self.assertEqual(row["repaint_ring"],8)
            self.assertAlmostEqual(row["feather_mask_occupancy"],.3,places=5)
            self.assertAlmostEqual(row["blend_mask_occupancy"],.15,places=5)
            c.capture_after(image,box,row,report)
            self.assertEqual(set(row["previews"]),{"original","bbox","native","grown","feather","repaint","blend","composited"})
            for ref in row["previews"].values():
                self.assertEqual(ref["type"],"temp")
                with Image.open(Path(tmp)/ref["subfolder"]/ref["filename"]) as im:
                    self.assertEqual(im.size,(50,40))
            self.assertNotIn("_preview_prefix",row)
            limited={}
            c.capture_before(lc,image,[mask],region,box,settings,limited,{"capture_crops":True,"preview_count":16})
            self.assertIn("limit",limited["preview_warning"])

    def test_bounded_preview(self):
        with tempfile.TemporaryDirectory() as tmp:
            ref=c._save(Image.new("RGB",(2048,1024)),Path(tmp),"large")
            self.assertEqual(ref["preview_size"],[1024,512])

if __name__=="__main__":
    unittest.main()
