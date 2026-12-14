"""Single-writer file workflow. Run from the repository root."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
import urllib.request

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageOps

ROOT = Path("workspace").resolve()
BASE = "back_hair leg_L leg_R torso arm_L arm_R face brow_L brow_R eye_L eye_R neutral side_L side_R bangs accessory".split()
STATES = dict(A="张大嘴发啊", I="横向微张露齿发衣", U="小圆嘴发乌", O="惊讶圆口发哦",
              point="伸直手臂，食指水平指向画面右方，其余手指收起", think="屈肘托腮思考",
              surprise="惊讶地抬手张开手掌", warn="警告姿势，食指向上竖起")
NAMES = dict(back_hair="back hair", bangs="front hair", side_L="side hair_1", side_R="side hair_2",
             torso="topwear", accessory="headwear", neutral="mouth_close", A="mouth_open",
             brow_L="eyebrow_1", brow_R="eyebrow_2", eye_L="eyelash_1", eye_R="eyelash_2",
             arm_L="handwear_1", arm_R="handwear_2", leg_L="legwear_1", leg_R="legwear_2")
MAGICK = "magick"


def digest(*items):
    h = hashlib.sha256()
    for item in items:
        data = item.read_bytes() if isinstance(item, Path) else json.dumps(item, sort_keys=True).encode()
        h.update(len(data).to_bytes(8, "big"))
        h.update(data)
    return h.hexdigest()


def write(path, data):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False, indent=2))
    temp.replace(path)


def read(path):
    return json.loads(path.read_text()) if path.exists() else {}


def rgba(path):
    with Image.open(path) as im:
        return ImageOps.exif_transpose(im).convert("RGBA")


def mask(job, spec, size):
    if isinstance(spec, str):
        if not re.fullmatch(r'[\w-]+\.png', spec):
            raise ValueError(spec)
        with Image.open(job / spec) as im:
            if im.size != size:
                raise ValueError(f"{spec} 尺寸不符")
            return im.convert("L")
    m = Image.new("L", size)
    for polygon in spec:
        ImageDraw.Draw(m).polygon([tuple(p) for p in polygon], fill=255)
    if not m.getbbox():
        raise ValueError(f"空蒙版 {spec}")
    return m


def background(im, tolerance):
    if im.getchannel("A").getextrema()[0] < 255:
        return im
    rgb = np.asarray(im)[:, :, :3].astype(np.int16)
    near = np.max(abs(rgb - rgb[0, 0]), axis=2) <= tolerance
    flood = Image.fromarray(near.astype("uint8") * 255).copy()
    ImageDraw.floodfill(flood, (0, 0), 128)
    # Undo matte contamination in a one-pixel outer fringe using nearby opaque colors.
    fg = np.asarray(flood) != 128
    core = np.asarray(Image.fromarray(fg.astype("uint8")*255).filter(ImageFilter.MinFilter(3))) > 0
    edge = fg & ~core
    out = np.array(im)
    out[~fg] = 0
    bg = rgb[0,0].astype(float)
    for axis in (0,1):
        for step in (-1,1):
            candidate = np.roll(core,step,axis)
            if axis==0:
                candidate[0 if step==1 else -1,:] = False
            else:
                candidate[:,0 if step==1 else -1] = False
            use = edge & candidate
            if not use.any():
                continue
            color = np.roll(rgb,step,axis)[use]
            v = color-bg
            fraction = ((rgb[use]-bg)*v).sum(1)/np.maximum((v*v).sum(1),1)
            fit = np.max(abs(rgb[use]-bg-fraction[:,None]*v),axis=1)
            ok = (fraction>.05)&(fraction<.98)&(fit<6)
            y,x = np.where(use)
            idx = y[ok],x[ok]
            out[idx] = np.column_stack((color[ok],np.rint(fraction[ok]*255)))
            edge[idx] = False
    return Image.fromarray(out)


def packet(job, source, name, region, instruction, anchor):
    box = region.getbbox()
    if not box:
        raise ValueError(name + " 空目标")
    prompt = (f"以 reference.png 为唯一角色参考，guide.png 红区和 mask.png 白区为目标范围。"
              f"画布 {source.width}×{source.height}，目标外接框 {box}，锚点 {anchor}，左上原点。"
              f"单独绘制 {name}，{instruction}。保持原比例、线宽、色板、服装、光影和视角。"
              "目标紧贴框内四边，其他区域全透明。不要画标注、文字、相邻部件或棋盘格。"
              "输出同画布直通透明 PNG，文件名 result.png。")
    key = digest(job / "source.png", hashlib.sha256(source.tobytes()).hexdigest(), prompt, hashlib.sha256(region.tobytes()).hexdigest())[:16]
    task = job / "tasks" / f"{name}-{key}"
    task.mkdir(parents=True, exist_ok=True)
    if not (task / "prompt.txt").exists():
        source.save(task / "reference.png")
        region.save(task / "mask.png")
        guide = Image.composite(Image.new("RGBA", source.size, "red"), source, region.point(lambda x:x//3))
        draw = ImageDraw.Draw(guide)
        draw.rectangle(box, outline="red", width=2)
        if anchor:
            x, y = anchor
            draw.ellipse((x-4,y-4,x+4,y+4), fill="cyan")
        guide.save(task / "guide.png")
        (task / "acceptance.txt").write_text("result.png · 与原画同宽高比，透明背景，目标完整且不越界。检查关节接缝、指数、方向、线稿和风格。补片只能覆盖被遮挡部分。")
        (task / "prompt.txt").write_text(prompt)
    return task


def align(path, region):
    with Image.open(path,formats=["PNG"]) as result:
        im = background(result.convert("RGBA"), 8)
    if abs(im.width / im.height / (region.width / region.height) - 1) > .015:
        raise ValueError("画幅不符")
    im = im.resize(region.size, Image.Resampling.LANCZOS)
    alpha = im.getchannel("A")
    box = alpha.point(lambda a:255 if a>40 else 0).getbbox()
    if not box or alpha.getextrema()[0] > 0:
        raise ValueError("需要透明背景和非空主体")
    x,y,r,b = region.getbbox()
    w,h = r-x,b-y
    if not (.65*w <= box[2]-box[0] <= 1.4*w and .65*h <= box[3]-box[1] <= 1.4*h):
        raise ValueError("主体尺寸偏差过大")
    dx,dy = round((x+r-box[0]-box[2])/2),round((y+b-box[1]-box[3])/2)
    out = Image.new("RGBA", region.size)
    out.paste(im,(dx,dy))
    a = np.minimum(np.asarray(out.getchannel("A")),np.asarray(region))
    if a.sum() < .88*np.asarray(alpha).sum():
        raise ValueError("越界裁切超过 12%")
    out.putalpha(Image.fromarray(a))
    return out, [dx,dy]


def export(folder, layers, merged):
    merged.save(folder / "merged.png")
    cmd = [MAGICK, "merged.png"]
    for layer in layers:
        cmd += ["(",layer["file"],"-set","label",layer["name"],")"]
    target = folder / "build.psd"
    subprocess.run(cmd + ["-alpha","on","-type","TrueColorAlpha","-depth","8","-colorspace","sRGB",
                          "-compress","RLE",target.name], cwd=folder,check=True)
    # ImageMagick 7 ignores psd:layer.visible on write. Set PSD layer record flag bit 1.
    data = bytearray(target.read_bytes())
    pos = 0
    for layer in layers:
        pos = data.index(b"8BIMnorm",pos)+8
        name = layer["name"].encode()
        if data[pos+17:pos+17+len(name)] != name:
            raise ValueError("PSD 层记录格式不匹配")
        if not layer["visible"]:
            data[pos+2] |= 2
    target.write_bytes(data)
    with Image.open(target) as psd:
        if psd.size != merged.size or [l[0] for l in psd.layers] != [l["name"] for l in layers]:
            raise ValueError("PSD 回读失败")
    target.replace(folder / "character.psd")


def prepare_source(job, plan):
    source = rgba(job / "source.png")
    if plan.get("crop"):
        source = source.crop(plan["crop"])
    if "matte" not in plan:
        source = background(source,plan.get("tolerance",12))
    if plan.get("pad"):
        source = ImageOps.expand(source,tuple(plan["pad"]))
    size = source.size
    if "matte" in plan:
        source.putalpha(Image.fromarray(np.minimum(np.asarray(mask(job,plan["matte"],size)),
                                                   np.asarray(source.getchannel("A")))))
    return source


def build(job):
    plan = read(job / "plan.json")
    source = prepare_source(job,plan)
    size = source.size
    if plan.get("animation",{}).get("period",4)<=0:
        raise ValueError("period 必须为正")
    order = plan["order"]
    arm = plan.get("arm","arm_R")
    parts = plan["parts"]
    if "neutral" not in order or arm not in ("arm_L","arm_R") or len(set(order)) != len(order) or set(order) != set(parts) or arm not in order or "face" not in order:
        raise ValueError("核对 order、parts、face、arm")
    if any(name not in BASE for name in order):
        raise ValueError("未知图层")
    folder = job / "out"
    folder.mkdir(exist_ok=True)
    state = {"waiting":[],"errors":{},"offsets":{}}
    cache = read(job / "cache.json")
    previous = cache.get("layers",{})
    keys = {}
    layers = []
    merged = Image.new("RGBA",size)
    occupied = np.zeros(size[::-1],bool)
    raw = np.asarray(source)
    if not np.any(raw[:,:,3]):
        raise ValueError("未检测到前景")
    version = digest(Path(__file__),plan.get("crop"),plan.get("tolerance"))
    targets = {}
    variants = {}

    def get_art(name,region,desc,anchor):
        task = packet(job,source,name,region,desc,anchor)
        result = task / "result.png"
        if result.exists():
            try:
                art, state["offsets"][name] = align(result,region)
                return art,result
            except (OSError,ValueError) as e:
                state["errors"][task.name] = str(e)
        state["waiting"].append(task.name)
        return None,None

    def add(name,im,anchor,parent,group,value,key):
        path = folder / (name+".png")
        override = job / "replace" / path.name
        if override.exists():
            im = rgba(override)
            if im.size != size:
                raise ValueError(str(override))
            key = digest(key,override)
        box = im.getbbox()
        if not box:
            raise ValueError(name+" 无有效像素")
        if anchor is not None and (len(anchor)!=2 or not all(0<=v<limit for v,limit in zip(anchor,size))):
            raise ValueError(name+" 锚点越界")
        if group:
            fingerprint = (group,hashlib.sha256(im.crop(box).tobytes()).digest())
            if fingerprint in variants:
                state["errors"][name] = "与 "+variants[fingerprint]+" 重复"
            variants[fingerprint] = name
        if previous.get(name) != key or not path.exists() or digest(path)!=cache.get("hashes",{}).get(name):
            im.save(path)
        keys[name] = key
        x,y,r,b = box
        visible = value in ("neutral","rest",None)
        layers.append(dict(id=name,name=NAMES.get(name,name),file=path.name,box=box,z=len(layers),
                           anchor=anchor or [(x+r)//2,y],parent=parent,group=group,state=value,visible=visible))
        if visible:
            merged.alpha_composite(im)

    for name in reversed(order):
        part = parts[name]
        region = mask(job,part["mask"],size)
        selected = (np.asarray(region)>=128) & ~occupied & (raw[:,:,3]>0)
        occupied |= selected
        pixels = np.zeros_like(raw)
        pixels[selected] = raw[selected]
        im = Image.fromarray(pixels)
        anchor = part.get("anchor")
        result = None
        if name in (arm,"neutral") and (not anchor or len(anchor)!=2):
            raise ValueError(name+" 需要 anchor")
        if "fill" in part:
            hidden = mask(job,part["fill"],size)
            hidden = Image.fromarray(np.where(occupied & ~selected, np.asarray(hidden), 0).astype("uint8"))
            art,result = get_art(name+"_fill",hidden,part.get("prompt","补齐被前景遮住的连续纹理和轮廓，不画遮挡物"),anchor)
            if art:
                art.alpha_composite(im)
                im = art
        targets[name] = (im,anchor,digest(version,hashlib.sha256(pixels.tobytes()).hexdigest(),result))

    missing = (raw[:,:,3]>0) & ~occupied
    state["unassigned"] = int(missing.sum())
    Image.fromarray(missing.astype("uint8")*255).save(job/"unassigned.png")
    for name in order:
        im,anchor,key = targets[name]
        parent = "torso" if name in ("face","arm_L","arm_R","leg_L","leg_R","back_hair") else "face"
        if name=="torso" or parent not in order:
            parent=None
        group,value = ("mouth","neutral") if name=="neutral" else ("action","rest") if name==arm else (None,None)
        add(name,im,anchor,parts[name].get("parent",parent),group,value,key)
    for name,desc in STATES.items():
        spec = plan["states"][name]
        mouth = name in "AIUO"
        base = "neutral" if mouth else arm
        anchor = parts[base]["anchor"]
        region = mask(job,spec["mask"],size)
        art,result = get_art(name,region,desc+"。"+spec.get("prompt",""),anchor)
        if art:
            add(name,art,anchor,"face" if mouth else "torso" if "torso" in order else None,
                "mouth" if mouth else "action",name,digest(version,result,spec,hashlib.sha256(region.tobytes()).hexdigest()))
    for layer in layers:
        seen = set()
        node = layer["id"]
        while node:
            if node in seen:
                raise ValueError("父级循环")
            seen.add(node)
            if node not in keys:
                raise ValueError("父级不存在 "+node)
            node = next(l["parent"] for l in layers if l["id"]==node)
    layers.sort(key=lambda l: order.index("neutral") if l["group"]=="mouth" else l["z"])
    for z,l in enumerate(layers):
        l["z"]=z
    diff = abs(np.asarray(merged).astype(int)-raw)
    state["changed"] = int(((diff.max(axis=2)>2)&(raw[:,:,3]>0)).sum())
    state["ready"] = not (state["waiting"] or state["errors"] or state["unassigned"] or state["changed"])
    rig = dict(size=size,layers=layers,animation={"breath":4,"hair":3,"period":4,**plan.get("animation",{})},qa=state)
    stamp = digest(keys,rig)
    psd = folder/"character.psd"
    if stamp!=cache.get("stamp") or not psd.exists() or digest(psd)!=cache.get("psd"):
        export(folder,layers,merged)
        write(job/"cache.json",dict(stamp=stamp,layers=keys,psd=digest(psd),
                                    hashes={k:digest(folder/(k+".png")) for k in keys}))
    for stale in (set(previous)-set(keys)) & (set(BASE)|set(STATES)):
        (folder/(stale+".png")).unlink(missing_ok=True)
    shutil.copyfile("preview.html",folder/"index.html")
    write(folder/"rig.json",rig)
    (folder/"rig.js").write_text("window.rig="+json.dumps(rig))
    write(job/"status.json",state)
    return state


def api(task,url):
    body = {"prompt":(task/"prompt.txt").read_text()}
    for key in ("reference","guide","mask"):
        body[key] = base64.b64encode((task/(key+".png")).read_bytes()).decode()
    req = urllib.request.Request(url,json.dumps(body).encode(),{"Content-Type":"application/json"})
    if os.getenv("RIG_TOKEN"):
        req.add_header("Authorization","Bearer "+os.environ["RIG_TOKEN"])
    with urllib.request.urlopen(req,timeout=300) as response:
        data = response.read()
    with Image.open(io.BytesIO(data),formats=["PNG"]) as im:
        im.load()
    with (task/"result.png").open("xb") as f:
        f.write(data)


def changes(job):
    files = [*job.glob("*.png"),job/"plan.json",*job.glob("replace/*.png"),*job.glob("tasks/*/result.png")]
    return sorted((p,p.stat().st_mtime_ns,p.stat().st_size) for p in files if p.exists())


def run(job,watch=False,url=None):
    last = None
    while True:
        current = changes(job)
        if current!=last:
            try:
                state = build(job)
                print(json.dumps(state,ensure_ascii=False),flush=True)
            except (OSError,ValueError,KeyError,TypeError,subprocess.CalledProcessError) as exc:
                write(job/"status.json",{"error":str(exc)})
                if not watch:
                    raise
                print(exc,flush=True)
            else:
                if url:
                    for name in state["waiting"]:
                        if name not in state["errors"]:
                            api(job/"tasks"/name,url)
                    return run(job)
                if not watch or not state["waiting"]:
                    return state
            last=current
        time.sleep(1)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd",choices="init build watch retry api see import runtime".split())
    parser.add_argument("job")
    parser.add_argument("arg",nargs="?")
    args=parser.parse_args()
    if not re.fullmatch(r'[\w-]+',args.job):
        parser.error("无效项目名")
    job=ROOT/args.job
    if args.cmd in ("init","import") and not args.arg:
        parser.error("缺少文件路径")
    if args.cmd!="init" and not (job/"plan.json").is_file():
        parser.error("先初始化项目")
    if args.cmd=="init":
        im=rgba(args.arg)
        job.mkdir(parents=True)
        (job/"replace").mkdir()
        im.save(job/"source.png")
        write(job/"plan.json",dict(order=BASE,parts={k:{"mask":[]} for k in BASE},
                                  states={k:{"mask":[]} for k in STATES}))
        print(job,im.size)
    elif args.cmd=="retry":
        if not re.fullmatch(r'[\w]+-[0-9a-f]{16}',args.arg or ""):
            parser.error("指定任务目录名")
        task=job/"tasks"/args.arg
        (task/"result.png").rename(task/f"rejected-{time.time_ns()}.png")
        run(job)
    elif args.cmd=="see":
        repo=ROOT/"upstream"/"see-through"
        env=dict(os.environ,HF_HOME=str(ROOT/"hf"),TORCH_HOME=str(ROOT/"torch"),XDG_CACHE_HOME=str(ROOT/"cache"))
        prepare_source(job,read(job/"plan.json")).save(job/"see.png")
        subprocess.run([os.getenv("SEE_PYTHON","python3"),"inference/scripts/inference_psd.py",
                        "--srcp",str(job/"see.png"),"--save_to_psd"],cwd=repo,env=env,check=True)
    elif args.cmd=="import":
        psd=Path(args.arg).resolve()
        if ROOT not in psd.parents:
            parser.error("PSD 必须在 workspace 内")
        width,height=prepare_source(job,read(job/"plan.json")).size
        rows=subprocess.check_output([MAGICK,"identify","-format","%s %l\\n",str(psd)],text=True)
        for row in rows.splitlines()[1:]:
            index=int(row.split()[0])
            print(row)
            subprocess.run([MAGICK,f"{psd}[{index}]","-background","none","-flatten","-alpha","extract",
                            "-resize",f"{width}x{height}!",str(job/f"see-{index}.png")],check=True)
    elif args.cmd=="runtime":
        import http.server
        repo=ROOT/"upstream"/"Anime2.5DRig"
        if not (repo/"obs_server.py").exists():
            parser.error("请安装 Anime2.5DRig")
        class Runtime(http.server.SimpleHTTPRequestHandler):
            def translate_path(self,path):
                if path.split("?")[0]=="/character.psd":
                    return str(job/"out"/"character.psd")
                return super().translate_path(path)
        os.chdir(repo)
        print("http://127.0.0.1:8001/?obs=1&model=character.psd",flush=True)
        http.server.ThreadingHTTPServer(("127.0.0.1",8001),Runtime).serve_forever()
    else:
        run(job,args.cmd=="watch",os.environ["RIG_API"] if args.cmd=="api" else None)


if __name__=="__main__":
    main()
