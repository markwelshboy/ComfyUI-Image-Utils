import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
import numpy as np

ROOT=Path(__file__).resolve().parents[1]
name="mr_selection_test_package"
spec=importlib.util.spec_from_file_location(name,ROOT/"__init__.py",submodule_search_locations=[str(ROOT)])
pack=importlib.util.module_from_spec(spec)
sys.modules[name]=pack
spec.loader.exec_module(pack)
from mr_selection_test_package.mr_detailer_selection import select_masks
from mr_selection_test_package.mr_detailer_info import run_with_info, format_info, _instrument_run
from mr_selection_test_package.mr_adaptive_config import policy

class Tensor(np.ndarray):
    def float(self): return self
    def cpu(self): return self

def tensor(a): return np.asarray(a,dtype=np.float32).view(Tensor)
def _box(m):
    ys,xs=np.where(m>.5)
    return [int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1] if len(xs) else None
def _regions(masks,grow,feather,padding,w,h):
    return [(m,_box(m)) for m in masks]
def _target(*_): return (32,32)
def _inpaint_region(frame,region,box,settings):
    _target(0,0,0)
    return frame,region
def _run(image,masks_per_frame,settings):
    out=[]
    for masks in masks_per_frame:
        out.extend(_regions(masks,0,0,0,100,60))
    return image,out,len(out)
class Smart:
    def _smart(self,image):
        return _run(image,self.masks,self.settings)
    def run(self,image):
        result=self._smart(image)
        return {"result":result,"ui":{"lc_inpaint_note":["Nothing found"]}}

class SelectionTests(unittest.TestCase):
    def setUp(self):
        self.image=tensor(np.zeros((1,60,100,3)))
        self.left=tensor(np.zeros((60,100)));self.left[10:30,10:30]=1
        self.right=tensor(np.zeros((60,100)));self.right[10:30,65:85]=1
        self.roi=tensor(np.zeros((60,100)));self.roi[5:35,5:25]=1

    def test_include_exclude_and_preserve_full_native_shape(self):
        masks=[[self.left,self.right]]
        selected,report=select_masks(self.image,masks,self.roi)
        self.assertIs(selected[0][0],self.left)
        self.assertEqual(len(selected[0]),1)
        self.assertEqual(report[0]["components"][0]["overlap"],.75)
        self.assertEqual(report[0]["selected_detections"],1)
        selected,_=select_masks(self.image,masks,self.roi,mode="exclude")
        self.assertIs(selected[0][0],self.right)
        selected,_=select_masks(self.image,masks,self.roi,overlap=.8)
        self.assertEqual(selected,[[]])

    def test_combined_mask_partial_selection_does_not_mutate_cache(self):
        combined=np.maximum(self.left,self.right)
        original=combined.copy()
        selected,report=select_masks(self.image,[[combined]],self.roi)
        np.testing.assert_array_equal(selected[0][0],self.left)
        np.testing.assert_array_equal(combined,original)
        self.assertEqual([r["accepted"] for r in report[0]["components"]],[True,False])
        selected,_=select_masks(self.image,[[combined]],np.ones((60,100)))
        self.assertIs(selected[0][0],combined)

    def test_empty_resize_batch_and_alignment(self):
        masks=[[self.left,self.right]]
        selected,_=select_masks(self.image,masks,np.zeros((64,64)))
        self.assertEqual(selected,[[]])
        selected,report=select_masks(self.image,masks,np.zeros((64,64)),empty_policy="unrestricted")
        self.assertEqual(len(selected[0]),2)
        self.assertTrue(report[0]["unrestricted"])
        selected,_=select_masks(self.image,masks,np.zeros((64,64)),mode="exclude")
        self.assertEqual(len(selected[0]),2)
        selected,_=select_masks(self.image,masks,self.roi[::2,::2])
        self.assertIs(selected[0][0],self.left)
        with self.assertRaisesRegex(ValueError,"aspect ratio"):
            select_masks(self.image,masks,np.ones((40,40)))
        with self.assertRaises(ValueError):
            select_masks(self.image,masks,np.full((60,100),np.nan))
        images=np.repeat(self.image,2,axis=0)
        selected,_=select_masks(images,masks*2,np.stack([self.roi,np.ones_like(self.roi)]))
        self.assertEqual([len(m) for m in selected],[1,2])

    def test_fixed_hook_filters_before_region_construction_and_reports_rejection(self):
        node=Smart()
        node.masks=[[self.left,self.right]]
        node.settings=dict(res=32,grow=0,feather=0,padding=0,denoise=.25,blend=1)
        response,info=run_with_info(node,{"image":self.image},selection_mask=self.roi)
        data=json.loads(info)
        self.assertEqual(response["result"][2],1)
        self.assertEqual(data["frames"][0]["detected_boxes"],[[10,10,30,30]])
        self.assertIn("75.0% — accepted",format_info(data))
        response,info=run_with_info(node,{"image":self.image},selection_mask=np.zeros_like(self.roi))
        self.assertEqual(json.loads(info)["state"],"selection-rejected")
        self.assertEqual(response["result"][2],0)
        response,_=run_with_info(node,{"image":self.image})
        self.assertEqual(response["result"][2],2)

    def test_adaptive_selection_precedes_union(self):
        lc=SimpleNamespace(_box=_box,_regions=_regions,_inpaint_region=_inpaint_region,SNAP=32,
            _touch=lambda a,b:False,
            torch=SimpleNamespace(maximum=np.maximum,zeros=lambda *s:tensor(np.zeros(s)),
                cat=lambda xs,axis:np.concatenate(xs,axis),stack=lambda xs,axis:np.stack(xs,axis)),
            comfy=SimpleNamespace(model_management=SimpleNamespace(throw_exception_if_processing_interrupted=lambda:None)))
        p=policy(dict(geometry_mode="adaptive",region_grouping="union_selected",upscale_mode="relative",
            upscale_factor=4,small_region_policy="diffusion"))
        report={"frames":[]}
        selection=dict(selection_mask=self.roi,mode="include",overlap=.5,empty_policy="skip")
        run=_instrument_run(lc,_run,report,p,selection)
        _,mask,done=run(self.image,[[self.left,self.right]],dict(res=1024,grow=0,feather=0,padding=0,denoise=.25,blend=1))
        self.assertEqual(done,1)
        np.testing.assert_array_equal(mask[0],self.left)
        self.assertEqual(report["frames"][0]["regions"][0]["native_bbox"],[10,10,30,30])

    def test_preview_exists_even_when_all_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(sys.modules,{"folder_paths":SimpleNamespace(get_temp_directory=lambda:tmp)}):
            _,rows=select_masks(self.image,[[self.left]],np.zeros_like(self.roi),capture=True,report={})
            ref=rows[0]["previews"]["selection"]
            self.assertTrue((Path(tmp)/ref["subfolder"]/ref["filename"]).exists())

if __name__=="__main__":
    unittest.main()
