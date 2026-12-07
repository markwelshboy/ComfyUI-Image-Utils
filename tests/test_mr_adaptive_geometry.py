import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
name = "mr_adaptive_test_package"
spec = importlib.util.spec_from_file_location(name, ROOT / "__init__.py", submodule_search_locations=[str(ROOT)])
pack = importlib.util.module_from_spec(spec)
sys.modules[name] = pack
spec.loader.exec_module(pack)
from mr_adaptive_test_package.mr_adaptive_config import policy, mask_parameters, padded_crop, target_size, resolve_policy
from mr_adaptive_test_package.mr_adaptive_geometry import adaptive_regions, run_adaptive


class Tensor(np.ndarray):
    def float(self):
        return self
    def cpu(self):
        return self


def tensor(a):
    return np.asarray(a).view(Tensor)


def box(m):
    ys,xs = np.where(m > .5)
    return [int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1] if len(xs) else None


def regions(masks,grow,feather,padding,w,h):
    # Fake LC: use a known support margin, so occupancy math is testable.
    result=[]
    for m in masks:
        x1,y1,x2,y2=box(m)
        edge=int(max(0,grow)+feather)+padding
        result.append((m,[max(0,x1-edge),max(0,y1-edge),min(w,x2+edge),min(h,y2+edge)]))
    return result


def _target(*args):
    raise AssertionError("Adaptive kernel should use the selected target")


def redraw(frame, region, crop, settings):
    tw,th=_target(0,0,0)
    assert tw>0 and th>0
    return frame,region


class AdaptiveTests(unittest.TestCase):
    def test_policy_precedence(self):
        p, src=resolve_policy("face_detailer","local overrides",
            '{"target_occupancy":0.6,"geometry_mode":"adaptive"}',
            '{"target_occupancy":0.7}',
            {"controls":{"face_detailer":{"target_occupancy":.65,"grow":2,"prompt_override":"ignored"},
                         "eye_detailer":{"target_occupancy":.4}}})
        self.assertEqual(p["target_occupancy"],.7)
        self.assertEqual(p["grow"],2)
        self.assertEqual(src["grow"],"sidecar")
        self.assertEqual(src["target_occupancy"],"override")
        self.assertEqual(resolve_policy("face_detailer","force fallback","{}","{}", "bad")[0]["geometry_mode"],"fixed")
        with self.assertRaises(ValueError):
            policy({"min_padding":100,"max_padding":10})
        with self.assertRaises(ValueError):
            policy({"upscale_factor":True})

    def test_node_resolves_same_fallback_in_both_modes(self):
        node = pack.MRAdaptiveConfiguration()
        fallback = json.dumps({"geometry_mode":"adaptive","upscale_mode":"adaptive",
                               "target_occupancy":.65,"upscale_factor":3})
        for mode in ("force fallback","auto"):
            response = node.resolve("face_detailer", mode, fallback, "{}",
                                    '{"controls":{"face_detailer":{"prompt_override":"test"}}}',
                                    unique_id="42")
            config, summary = map(json.loads,response["result"])
            report = response["ui"]["mr_adaptive_config"][0]
            self.assertEqual(summary,report)
            self.assertEqual(config,report["settings"])
            self.assertEqual(config["geometry_mode"],"adaptive")
            self.assertEqual(config["upscale_mode"],"adaptive")
            self.assertEqual(report["sources"]["geometry_mode"],"fallback")
            self.assertEqual(report["fallback_received"],json.loads(fallback))
            self.assertEqual(report["mode"],mode)
            self.assertEqual(report["node_id"],"42")
        result = node.resolve("face_detailer","auto","{}","{}")
        report = result["ui"]["mr_adaptive_config"][0]
        self.assertEqual(report["fallback_received"],{})
        self.assertEqual(report["settings"]["geometry_mode"],"fixed")
        self.assertTrue(all(v=="default" for v in report["sources"].values()))

    def test_node_reports_active_override(self):
        node = pack.MRAdaptiveConfiguration()
        result = node.resolve("face_detailer","local overrides",
            '{"upscale_factor":3}', '{"upscale_factor":2.5}',
            '{"controls":{"face_detailer":{"upscale_factor":4}}}')
        report = result["ui"]["mr_adaptive_config"][0]
        self.assertEqual(report["settings"]["upscale_factor"],2.5)
        self.assertEqual(report["sources"]["upscale_factor"],"override")
        self.assertEqual(report["overrides_received"],{"upscale_factor":2.5})

    def test_padding_and_scale(self):
        p=policy({"geometry_mode":"adaptive","upscale_mode":"relative","target_occupancy":.65,
                  "upscale_factor":4,"max_upscale_factor":3,"min_resolution":256})
        crop,pad=padded_crop([200,200,400,400],[196,196,404,404],1000,1000,p)
        self.assertAlmostEqual(40000/((crop[2]-crop[0])*(crop[3]-crop[1])),.65,delta=.01)
        self.assertGreater(pad,0)
        self.assertEqual(mask_parameters([0,0,64,64],{"grow":4,"feather":12},p),(2,6))
        target,reason=target_size(250,300,[0,0,200,200],p,16,2048)
        self.assertIsNone(reason)
        self.assertLessEqual(target[0]/250,3)
        self.assertLessEqual(target[1]/300,3)
        self.assertEqual(target_size(40,40,[0,0,20,20],p,16,2048)[0],None)

    def test_paired_eye_masks_remain_disjoint(self):
        lc=SimpleNamespace(_box=box,_regions=regions,_inpaint_region=redraw,SNAP=32,
            _touch=lambda a,b:a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3],
            torch=SimpleNamespace(maximum=np.maximum,zeros=lambda *s:tensor(np.zeros(s)),
                cat=lambda xs,axis:np.concatenate(xs,axis),stack=lambda xs,axis:np.stack(xs,axis)),
            comfy=SimpleNamespace(model_management=SimpleNamespace(throw_exception_if_processing_interrupted=lambda:None)))
        image=tensor(np.zeros((1,200,300,3)))
        left=tensor(np.zeros((200,300)));left[70:97,40:78]=1
        right=tensor(np.zeros((200,300)));right[73:97,170:202]=1
        settings=dict(res=2048,grow=2,feather=4,padding=0,denoise=.25,blend=1)
        p=policy(dict(geometry_mode="adaptive",region_grouping="pair_selected",
            reference_size=64,upscale_mode="relative",upscale_factor=5,
            max_upscale_factor=5,small_region_policy="diffusion",target_occupancy=.5))
        report={"frames":[]}
        _,protect,done=run_adaptive(lc,image,[[left,right]],settings,p,report)
        self.assertEqual(done,1)
        self.assertEqual(protect.sum(),left.sum()+right.sum())
        self.assertEqual(protect[0,80,125],0)
        row=report["frames"][0]["regions"][0]
        self.assertEqual(row["grouping"],"paired")
        self.assertEqual(row["matched_detections"],2)
        self.assertEqual(row["native_size"],[162,27])
        self.assertAlmostEqual(row["scale_reference_feature_size"],(38*27)**.5,places=2)
        self.assertLessEqual(row["scale_x"],5)
        self.assertAlmostEqual(row["grow"],2*((38*27)**.5/64)**.5)
        self.assertEqual(len(list(adaptive_regions(lc,[left,right],settings,dict(p,region_grouping="independent"),300,200))),2)
        self.assertFalse(list(adaptive_regions(lc,[left],settings,p,300,200))[0][3]["mr_paired"])
        third=tensor(np.zeros((200,300)));third[160:180,250:280]=1
        self.assertEqual(len(list(adaptive_regions(lc,[left,right,third],settings,p,300,200))),3)
        with self.assertRaises(ValueError):
            policy({"region_grouping":"pair_selected"})

    def test_component_scaling_invariant_to_detection_packaging(self):
        lc=SimpleNamespace(_box=box,_regions=regions,_inpaint_region=redraw,SNAP=32,
            _touch=lambda a,b:a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3],
            torch=SimpleNamespace(maximum=np.maximum,zeros=lambda *s:tensor(np.zeros(s)),
                cat=lambda xs,axis:np.concatenate(xs,axis),stack=lambda xs,axis:np.stack(xs,axis)),
            comfy=SimpleNamespace(model_management=SimpleNamespace(throw_exception_if_processing_interrupted=lambda:None)))
        image=tensor(np.zeros((1,200,300,3)))
        left=tensor(np.zeros((200,300)));left[70:97,40:78]=1
        right=tensor(np.zeros((200,300)));right[73:97,170:202]=1
        overlap=tensor(np.zeros((200,300)));overlap[75:90,45:65]=1
        union=np.maximum(left,right)
        settings=dict(res=2048,grow=8,feather=4,padding=0,denoise=.25,blend=1)
        p=policy(dict(geometry_mode="adaptive",region_grouping="union_selected",
            reference_size=64,upscale_mode="adaptive",upscale_factor=5,
            max_upscale_factor=5,small_region_policy="diffusion",target_occupancy=.5))
        baseline=None
        for masks in ([union],[left,right],[left,right,overlap,left]):
            report={"frames":[]}
            _,protect,done=run_adaptive(lc,image,[masks],settings,p,report)
            self.assertEqual(done,1)
            np.testing.assert_array_equal(protect[0],union)
            self.assertEqual(protect[0,80,125],0)
            row=report["frames"][0]["regions"][0]
            self.assertEqual(row["grouping"],"union")
            self.assertEqual(row["scale_reference"],"largest_component")
            self.assertEqual(row["scale_reference_bbox"],[40,70,78,97])
            self.assertEqual(len(row["components"]),2)
            self.assertAlmostEqual(row["grow"],8*((38*27)**.5/64)**.5)
            result=[row[k] for k in ("crop_bbox","diffusion_size","grow","feather","components")]
            if baseline is None:
                baseline=result
            else:
                self.assertEqual(result,baseline)
        single=list(adaptive_regions(lc,[left],settings,p,300,200))[0][3]
        self.assertEqual(len(single["mr_components"]),1)
        self.assertEqual(single["mr_scale_bbox"],[40,70,78,97])
        self.assertEqual(list(adaptive_regions(lc,[],settings,p,300,200)),[])
        with self.assertRaises(ValueError):
            policy({"region_grouping":"union_selected"})
        with self.assertRaises(ValueError):
            policy({"scale_reference":"largest_component"})
        resolved,src=resolve_policy("eye_detailer","auto",
            {"geometry_mode":"adaptive"}, {},
            {"controls":{"eye_detailer":{"region_grouping":"union_selected","scale_reference":"largest_component"}}})
        self.assertEqual(resolved["scale_reference"],"largest_component")
        self.assertEqual(src["region_grouping"],"sidecar")

    def test_adaptive_run_and_skip(self):
        lc=SimpleNamespace(_box=box,_regions=regions,_inpaint_region=redraw,SNAP=16,
            _touch=lambda a,b:a[0]<b[2] and b[0]<a[2] and a[1]<b[3] and b[1]<a[3],
            torch=SimpleNamespace(maximum=np.maximum,zeros=lambda *s:tensor(np.zeros(s)),
                cat=lambda xs,axis:np.concatenate(xs,axis),stack=lambda xs,axis:np.stack(xs,axis)),
            comfy=SimpleNamespace(model_management=SimpleNamespace(throw_exception_if_processing_interrupted=lambda:None)))
        image=tensor(np.zeros((1,400,400,3)))
        mask=tensor(np.zeros((400,400)));mask[100:300,100:300]=1
        small=tensor(np.zeros((400,400)));small[0:10,0:10]=1
        p=policy({"geometry_mode":"adaptive","upscale_mode":"relative","min_resolution":256})
        report={"frames":[]}
        settings=dict(res=2048,grow=4,feather=8,padding=64,denoise=.35,blend=1)
        out,protect,done=run_adaptive(lc,image,[[mask,small]],settings,p,report)
        self.assertEqual(done,1)
        self.assertEqual(protect.sum(),40000)
        rows=report["frames"][0]["regions"]
        self.assertEqual([r["status"] for r in rows],["processed","skipped"])
        self.assertIsNone(rows[1]["diffusion_size"])
        self.assertLessEqual(rows[0]["scale_x"],p["max_upscale_factor"])

if __name__ == "__main__":
    unittest.main()
