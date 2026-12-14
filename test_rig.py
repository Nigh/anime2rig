"""Procedural pixel assertions only. No production assets."""
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image, ImageDraw
import rig


def rect(x,y,w,h):
    return [[[x,y],[x+w-1,y],[x+w-1,y+h-1],[x,y+h-1]]]


class Pipeline(unittest.TestCase):
    def setUp(self):
        rig.ROOT.mkdir(exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=rig.ROOT)
        self.addCleanup(temp.cleanup)
        self.job = Path(temp.name)
        self.plan = dict(order=rig.BASE,parts={},states={})
        img = Image.new("RGB",(120,100),"white")
        for i,key in enumerate(rig.BASE):
            x,y = 5+i%5*20,5+i//5*20
            self.plan["parts"][key]=dict(mask=rect(x,y,12,12),anchor=[x,y])
            ImageDraw.Draw(img).rectangle((x,y,x+11,y+11),fill=(30+i,60,100))
        img.save(self.job/"source.png")
        for key in rig.STATES:
            self.plan["states"][key]=dict(mask=rect(30,30,20,20))
        self.plan["parts"]["torso"]["fill"]=rect(5,25,12,12)
        rig.write(self.job/"plan.json",self.plan)

    def test_resume(self):
        j=self.job
        s=rig.build(j)
        self.assertEqual(len(s["waiting"]),9)
        self.assertEqual(s["changed"],0)
        for i,t in enumerate(s["waiting"]):
            folder=j/"tasks"/t
            with Image.open(folder/"mask.png") as m:
                im=Image.new("RGBA",m.size,(160+i,5,30))
                im.putalpha(m)
                im.save(folder/"result.png")
        self.assertTrue(rig.build(j)["ready"])
        out=j/"out"
        layers=rig.read(out/"rig.json")["layers"]
        info=subprocess.check_output(["magick","identify","-format","%l:%[psd:layer.visible]\\n",str(out/"character.psd")+"[1-24]"],text=True)
        self.assertEqual(info.splitlines(),[f"{l['name']}:{int(l['visible'])}" for l in layers])
        with patch("rig.export",side_effect=AssertionError):
            self.assertTrue(rig.build(j)["ready"])
        self.assertEqual(rig.rgba(out/"face.png").getpixel((25,25)),(36,60,100,255))
        task=j/"tasks"/s["waiting"][-1]
        (task/"result.png").write_bytes(b"partial")
        self.assertIn(task.name,rig.build(j)["errors"])
        subprocess.run(["python3","rig.py","retry",j.name,task.name],check=True,capture_output=True)
        self.assertEqual(len(list(task.glob("rejected-*.png"))),1)
        self.assertIn(task.name,rig.read(j/"status.json")["waiting"])

    def test_registration(self):
        m=rig.mask(self.job,rect(20,20,10,10),(120,100))
        im=Image.new("RGBA",m.size)
        ImageDraw.Draw(im).rectangle((24,18,33,27),fill="blue")
        path=self.job/"a.png"
        im.save(path)
        art,offset=rig.align(path,m)
        self.assertEqual(offset,[-4,2])
        self.assertEqual(art.getbbox(),m.getbbox())

    def test_watch_and_replace(self):
        j=self.job
        def submit(_):
            for i,name in enumerate(rig.read(j/"status.json")["waiting"]):
                task=j/"tasks"/name
                with Image.open(task/"mask.png") as m:
                    im=Image.new("RGBA",m.size,(120,i,55))
                    im.putalpha(m)
                    im.save(task/"result.png")
        with patch("rig.time.sleep") as wait, patch("builtins.print"):
            wait.side_effect=lambda sec: submit(sec) if wait.call_count==1 else self.fail("未恢复")
            self.assertTrue(rig.run(j,watch=True)["ready"])
        if rig.shutil.which("node"):
            subprocess.run(["node","test_preview.cjs",str(j/"out/rig.js")],check=True)
        (j/"replace").mkdir()
        (j/"replace/U.png").write_bytes((j/"out/A.png").read_bytes())
        s=rig.build(j)
        self.assertIn("U",s["errors"])
        self.assertFalse(s["ready"])

    def test_api_file_contract(self):
        j=self.job
        t=j/"tasks"/rig.build(j)["waiting"][0]
        response=rig.io.BytesIO((t/"mask.png").read_bytes())
        with patch("rig.urllib.request.urlopen",return_value=response) as post:
            rig.api(t,"https://example.invalid")
        body=rig.json.loads(post.call_args.args[0].data)
        self.assertEqual(set(body),{"prompt","reference","guide","mask"})
        self.assertEqual((t/"result.png").read_bytes(),(t/"mask.png").read_bytes())

    def test_edge(self):
        im=Image.new("RGB",(10,10),"white")
        ImageDraw.Draw(im).rectangle((2,2,7,7),fill="black")
        im.putpixel((2,4),(127,127,127))
        cleaned=rig.background(im.convert("RGBA"),12)
        self.assertEqual(cleaned.getpixel((2,4)),(0,0,0,128))
