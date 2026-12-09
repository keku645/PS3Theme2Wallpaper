"""Converts a PS3 dynamic theme (.p3t) into a web wallpaper for Wallpaper Engine.

Usage: python build.py <theme.p3t> <output_folder> [--title "Name"] [--firmware <dev_flash>]
The output folder holds index.html + raf.js (WebGL engine with a VM for the theme's script),
scene.json, meshes.bin, PNG textures, preview.jpg and project.json.
"""
import argparse
import base64
import json
import os
import shutil
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ps3theme.cxml import Container, raf_from_anim_blob
from ps3theme.images import gtf_levels, gim_to_image, jpeg_levels, JpegError, RejectedTexture, TEXTURE_POOL
from ps3theme.edge import read_edge
from ps3theme.anim import Animation, Skeleton, read_invbind
from ps3theme.vsmx import read_vsmx, disassemble
from ps3theme.rsxfp import translate as translate_fp
from ps3theme.i18n import tr
from ps3theme.install import find_firmware
from PIL import Image
import zlib


class ConvertError(Exception):
    """Conversion error whose message is meant for the user."""


def firmware_shaders(dev_flash):
    """The firmware RAF engine's fragment programs (vsh/resource/qgl/raf.qrc) translated to GLSL."""
    path = os.path.join(dev_flash, "vsh", "resource", "qgl", "raf.qrc")
    if not os.path.isfile(path):
        raise ConvertError(tr("err_no_fw", path=path))
    data = open(path, "rb").read()
    if data[:4] == b"QRCC":
        data = zlib.decompress(data[8:])
    qrc = Container(data)
    shaders = {}
    for f in qrc.root.find_all("file"):
        name = f.get("id") or ""
        if name.startswith("lib/raf/_gen_ubber1_") and name.endswith(".fpo"):
            key = name[len("lib/raf/_gen_ubber1_"):-4]
        elif name == "lib/raf/sce01.fpo":
            key = "sce01"     # program of effects named "sce01"
        else:
            continue
        attr = [a for a in f.attrs.values() if a.type == 6][0]
        raw = qrc.file_bytes(attr)
        if raw[:2] == b"\x78\xda":
            raw = zlib.decompress(raw)
        shaders[key] = translate_fp(raw)
    if len(shaders) != 17:
        raise ConvertError(tr("err_variants", n=len(shaders)))
    return shaders


def default_textures(out_dir):
    """Textures the firmware creates in memory when a material has none of its own (measured in an RSX capture):
    a 64x16 grey DiffuseWarp ramp = floor(x*255/63) and a 32x32 white specular map."""
    ramp = Image.new("RGBA", (64, 16))
    ramp.putdata([(x * 255 // 63,) * 3 + (255,) for _ in range(16) for x in range(64)])
    ramp.save(os.path.join(out_dir, "textures", "_raf_default_warp.png"))
    Image.new("RGBA", (32, 32), (255, 255, 255, 255)).save(os.path.join(out_dir, "textures", "_raf_default_spec.png"))
    return {
        "__default_warp": {"file": "textures/_raf_default_warp.png", "width": 64, "height": 16, "type": -1,
                           "wrap_s": 0, "wrap_t": 0},
        "__default_spec": {"file": "textures/_raf_default_spec.png", "width": 32, "height": 32, "type": -1},
    }

ACTOR_DEFAULTS = {
    "position": [0, 0, 0], "rotation": [0, 0, 0], "scale": [1, 1, 1], "color": [1, 1, 1, 1],
    "uv_scale": [1, -1], "uv_offset": [0, 0], "anim_weight": [1, 0, 0, 0, 0, 0, 0, 0],
    "anim_speed": [1] * 8, "anim_time": [0] * 8,
}


class Blob:
    def __init__(self):
        self.parts = []
        self.size = 0

    def add(self, fmt, values):
        raw = struct.pack("<%d%s" % (len(values), fmt), *values)
        off = self.size
        self.parts.append(raw)
        self.size += len(raw)
        return off

    def bytes(self):
        return b"".join(self.parts)


def node_attrs(n):
    return {k: a.value for k, a in n.attrs.items() if a.value is not None}


def pick_background(p3t):
    imgs = p3t.root.find_all("bgimage")
    anim = [b for b in imgs if b.attr("anim") is not None]
    if not anim:
        raise ConvertError(tr("err_static"))
    hd = [b for b in anim if (b.get("id") or "").lower() in ("hd", "bg_hd")]
    return (hd or anim)[0]


def build(p3t_path, out_dir, title=None, dev_flash=None, log=print):
    dev_flash = dev_flash or find_firmware()
    try:
        p3t = Container(open(p3t_path, "rb").read())
    except ValueError as e:
        raise ConvertError(tr("err_bad_p3t", err=e))
    log(tr("log_reading", file=os.path.basename(p3t_path)))
    info = p3t.root.find("info")
    name = title or (info.get("name") if info is not None else os.path.basename(p3t_path))
    bg = pick_background(p3t)
    raf = Container(raf_from_anim_blob(p3t.file_bytes(bg.attr("anim"))))
    os.makedirs(os.path.join(out_dir, "textures"), exist_ok=True)
    log(tr("log_scene"))

    files = {f.get("id"): raf.file_bytes(f.attr("src")) for f in raf.root.find_all("file")}
    scene = raf.root.find("scene")
    out = {"title": name, "camera": None, "lights": [], "actors": [], "models": {}, "materials": {},
           "textures": {}, "script": None}

    cam = scene.find("camera")
    out["camera"] = node_attrs(cam)
    for l in scene.find_all("light"):
        out["lights"].append(node_attrs(l))
    for a in scene.find_all("actor"):
        d = dict(ACTOR_DEFAULTS)
        d.update(node_attrs(a))
        out["actors"].append(d)

    log(tr("log_textures"))
    tex_bytes = 0
    for t in raf.root.find_all("texture"):
        tid = t.get("id")
        data = files[t.get("fileref")]
        # ext 1 = GTF (RSX texture with its own mip levels); ext 0 = JPEG the firmware decodes on load
        try:
            if t.get("ext", 1) == 1:
                levels = gtf_levels(data)
                tex_bytes += struct.unpack(">I", data[20:24])[0]
            else:
                levels, size = jpeg_levels(data)
                tex_bytes += size
        except RejectedTexture as e:
            raise ConvertError(tr("err_tex_format", tex=tid, fmt=e))
        except JpegError:
            raise ConvertError(tr("err_tex_jpeg", tex=tid))
        stem = "textures/%s" % os.path.splitext(t.get("fileref"))[0]
        names = []
        for lv, img in enumerate(levels):
            fn = stem + (".png" if lv == 0 else "_mip%d.png" % lv)
            img.save(os.path.join(out_dir, fn))
            names.append(fn)
        a = node_attrs(t)
        a["file"] = names[0]
        a["mips"] = names
        a["width"], a["height"] = levels[0].size
        out["textures"][tid] = a

    # the firmware gives a theme's textures a 15 MiB pool; a theme needing more fails to load on the console
    if tex_bytes > TEXTURE_POOL:
        raise ConvertError(tr("err_tex_memory", mb="%.1f" % (tex_bytes / 1048576.0)))
    out["textures"].update(default_textures(out_dir))
    log(tr("log_shaders"))
    out["shaders"] = firmware_shaders(dev_flash)
    log(tr("log_geometry"))

    for m in raf.root.find_all("material"):
        out["materials"][m.get("id")] = {
            "effect": m.get("effect"),
            "textures": [c.get("texref") for c in m.children if c.tag == "_texture"],
        }

    blob = Blob()
    for m in raf.root.find_all("model"):
        mid = m.get("id")
        md = {"parts": [], "joints": 0, "anims": []}
        geo = m.find("geometry")
        segs = read_edge(files[geo.get("fileref")])
        skel_node, inv_node = m.find("skeleton"), m.find("inv-bind")
        skel = Skeleton(files[skel_node.get("fileref")]) if skel_node is not None else None
        nj = skel.num_joints if skel else 0
        md["joints"] = nj
        for g in segs:
            V = g.vertex_count
            # attributes are taken by the RSX input they are fed to, which is what the firmware's vertex program reads:
            # POS 0, NORMAL 2, COLOR0 3, TEX0 8 (the UV), TEX6 14 (the tangent); missing components read as (0,0,0,1)
            sl = g.slots

            def comps(vals, n):
                return [c for v in vals for c in (tuple(v[:n]) + (0.0, 0.0, 0.0, 1.0)[len(v[:n]):n])]
            part = {"vertices": V, "indices": len(g.indices), "pos": blob.add("f", comps(sl[0], 3))}
            if 2 in sl:
                part["nrm"] = blob.add("f", comps(sl[2], 3))
            if 3 in sl:
                part["color"] = blob.add("f", comps(sl[3], 4))
            if 14 in sl:
                part["tangent"] = blob.add("f", comps(sl[14], 3))
            part["uv"] = [blob.add("f", comps(sl[8], 2))] if 8 in sl else []   # only TEX0 is read
            part["idx"] = blob.add("I", g.indices)
            if g.joints is not None and nj:
                part["joints"] = blob.add("f", [float(c) for v in g.joints for c in v])
                part["weights"] = blob.add("f", [c for v in g.weights for c in v])
            md["parts"].append(part)
        if skel and nj:
            md["parents"] = skel.parents
            md["base"] = [list(q) + list(t) + list(s) for q, t, s in skel.base]
            if inv_node is not None:
                ib = read_invbind(files[inv_node.get("fileref")], nj)
                md["invbind"] = [c for mtx in ib for row in mtx for c in row]
            for an in m.find_all("animation"):
                anim = Animation(files[an.get("fileref")])
                frames = []
                for f in range(anim.num_frames):
                    for j in range(nj):
                        q, t, s = skel.base[j]
                        rq = anim.sample("R", j, f) or q
                        rt = anim.sample("T", j, f) or t
                        rs = anim.sample("S", j, f) or s
                        frames.extend(list(rq) + list(rt[:3]) + list(rs[:3]))
                md["anims"].append({"id": an.get("id"), "start": an.get("start", 0.0), "end": an.get("end"),
                                    "fps": anim.fps, "frames": anim.num_frames, "data": blob.add("f", frames)})
        out["models"][mid] = md

    sc = scene.find("script")
    if sc is not None:
        v = read_vsmx(files[sc.get("fileref")])
        out["script"] = {"code": v["code"], "text": v["text"], "prop": v["prop"], "names": v["names"]}
        with open(os.path.join(out_dir, "script_disasm.txt"), "w", encoding="utf-8") as fh:
            fh.write(disassemble(v))

    raw_bin = blob.bytes()
    with open(os.path.join(out_dir, "meshes.bin"), "wb") as fh:
        fh.write(raw_bin)
    with open(os.path.join(out_dir, "scene.json"), "w", encoding="utf-8") as fh:
        json.dump(out, fh, separators=(",", ":"))
    # embedded copy for browsers that do not allow fetch from file:// (Wallpaper Engine)
    with open(os.path.join(out_dir, "scene_data.js"), "w", encoding="utf-8") as fh:
        fh.write("window.RAF_DATA={scene:")
        json.dump(out, fh, separators=(",", ":"))
        fh.write(',bin:"%s"};\n' % base64.b64encode(raw_bin).decode("ascii"))

    # preview: the theme's own
    if info is not None and info.attr("preview") is not None:
        try:
            gim_to_image(p3t.file_bytes(info.attr("preview"))).convert("RGB").save(os.path.join(out_dir, "preview.jpg"), quality=90)
        except Exception as e:
            log(tr("warn_preview_conv", err=e))

    rt = os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtime")
    for f in os.listdir(rt):
        shutil.copy2(os.path.join(rt, f), os.path.join(out_dir, f))
    project = {"file": "index.html", "type": "web", "title": name, "preview": "preview.jpg",
               "description": tr("project_desc"), "general": {"properties": {}}}
    with open(os.path.join(out_dir, "project.json"), "w", encoding="utf-8") as fh:
        json.dump(project, fh, ensure_ascii=False, indent=1)
    summary = dict(out_dir=out_dir, title=name, actors=len(out["actors"]), models=len(out["models"]),
                   textures=len(out["textures"]), kb=blob.size // 1024)
    log(tr("log_done", actors=summary["actors"], models=summary["models"], textures=summary["textures"]))
    return summary


def theme_info(p3t_path):
    """What to show before converting: name, author, whether it is dynamic, and its preview image."""
    p3t = Container(open(p3t_path, "rb").read())
    info = p3t.root.find("info")
    res = {"name": os.path.splitext(os.path.basename(p3t_path))[0], "author": "", "dynamic": False, "preview": None}
    if info is not None:
        res["name"] = info.get("name") or res["name"]
        res["author"] = info.get("author") or ""
        if info.attr("preview") is not None:
            try:
                res["preview"] = gim_to_image(p3t.file_bytes(info.attr("preview")))
            except Exception:
                pass
    res["dynamic"] = any(b.attr("anim") is not None for b in p3t.root.find_all("bgimage"))
    return res


if __name__ == "__main__":
    # the Windows console may not support every character in the messages (e.g. Japanese)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass
    ap = argparse.ArgumentParser()
    ap.add_argument("p3t")
    ap.add_argument("out")
    ap.add_argument("--title")
    ap.add_argument("--firmware",
                    help="dev_flash folder of a PS3 firmware (the RAF engine shaders come from it); found automatically if omitted")
    a = ap.parse_args()
    try:
        build(a.p3t, a.out, a.title, a.firmware)
    except ConvertError as e:
        sys.exit("Error: %s" % e)
