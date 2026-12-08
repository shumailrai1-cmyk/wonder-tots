"""Stage 4: build the 3D world + characters from the timeline and render frames with Blender.

Runs under the `bpy` Python module (pip install bpy==5.0.1, Python 3.11). Everything (animals,
accessories, props, sets) is built procedurally from primitives -> no external assets, nothing to
license. Animation is computed per frame from the timeline: lip-flap from the audio envelope,
blinking, eyebrows, idle bob, gestures, camera cuts.

Usage: python animate_blender.py -- timeline.json OUT_DIR [--width W --height H --samples S --step N]
                                     [--shard i/n] [--thumb FILE] [--limit N]
Shards are contiguous blocks of frames so each shard can be encoded to a video segment on its own.
"""
import argparse
import json
import math
import random
import sys
from pathlib import Path

import bpy
from mathutils import Vector

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
ap = argparse.ArgumentParser()
ap.add_argument("timeline")
ap.add_argument("out_dir")
ap.add_argument("--width", type=int, default=1280)
ap.add_argument("--height", type=int, default=720)
ap.add_argument("--samples", type=int, default=8)
ap.add_argument("--step", type=int, default=2)
ap.add_argument("--shard", default="0/1", help="i/n: render the i-th of n contiguous blocks of frames")
ap.add_argument("--thumb", default=None, help="render one hero still (always 1280x720) and exit")
ap.add_argument("--limit", type=int, default=0, help="render only the first N frames (testing)")
args = ap.parse_args(argv)

TL = json.loads(Path(args.timeline).read_text(encoding="utf-8"))
FPS = TL["fps"]
W, H = (1280, 720) if args.thumb else (args.width, args.height)
VERTICAL = H > W
SETTINGS = ["meadow", "forest", "village", "beach"]
SET_OFFSET = {s: i * 80.0 for i, s in enumerate(SETTINGS)}

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene


# ---------------------------------------------------------------- helpers
def lin(c):
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def hexcol(h, a=1.0):
    h = h.lstrip("#")
    return (lin(int(h[0:2], 16) / 255), lin(int(h[2:4], 16) / 255), lin(int(h[4:6], 16) / 255), a)


_mats = {}


def mat(hexc, rough=0.55):
    key = (hexc, rough)
    if key not in _mats:
        m = bpy.data.materials.new(f"m{len(_mats)}")
        m.use_nodes = True
        bsdf = next(n for n in m.node_tree.nodes if n.type == "BSDF_PRINCIPLED")
        bsdf.inputs["Base Color"].default_value = hexcol(hexc)
        bsdf.inputs["Roughness"].default_value = rough
        _mats[key] = m
    return _mats[key]


def _finish(o, m, parent, loc, scale, rot=(0, 0, 0)):
    o.scale = scale
    o.location = loc
    o.rotation_euler = rot
    if parent is not None:
        o.parent = parent
    o.data.materials.append(m)
    for p in o.data.polygons:
        p.use_smooth = True
    return o


def sphere(name, loc, scale, m, parent=None, seg=20, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=seg, ring_count=seg // 2, radius=1)
    o = bpy.context.active_object
    o.name = name
    return _finish(o, m, parent, loc, scale, rot)


def cone(name, loc, r, depth, m, parent=None, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cone_add(vertices=24, radius1=r, radius2=0, depth=depth)
    o = bpy.context.active_object
    o.name = name
    return _finish(o, m, parent, loc, (1, 1, 1), rot)


def cyl(name, loc, r, depth, m, parent=None, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=r, depth=depth)
    o = bpy.context.active_object
    o.name = name
    return _finish(o, m, parent, loc, (1, 1, 1), rot)


def box(name, loc, size, m, parent=None, rot=(0, 0, 0)):
    bpy.ops.mesh.primitive_cube_add(size=1)
    o = bpy.context.active_object
    o.name = name
    return _finish(o, m, parent, loc, size, rot)


def torus(name, loc, major, minor, m, parent=None, rot=(0, 0, 0), scale=(1, 1, 1)):
    bpy.ops.mesh.primitive_torus_add(major_radius=major, minor_radius=minor, major_segments=32, minor_segments=12)
    o = bpy.context.active_object
    o.name = name
    return _finish(o, m, parent, loc, scale, rot)


def plane(name, loc, size, m):
    bpy.ops.mesh.primitive_plane_add(size=1)
    o = bpy.context.active_object
    o.name = name
    return _finish(o, m, None, loc, (size[0], size[1], 1))


def empty(name, loc, parent=None):
    e = bpy.data.objects.new(name, None)
    scene.collection.objects.link(e)
    e.location = loc
    if parent is not None:
        e.parent = parent
    return e


# ---------------------------------------------------------------- characters (fixed designs from characters.yaml)
def add_accessory(spec, head, root, m_body):
    kind, col = spec.get("accessory"), spec.get("accessory_color", "#FF6FA5")
    ma = mat(col, 0.45)
    if kind == "scarf":
        torus("scarf", (0, -0.03, 1.93), 0.78, 0.23, ma, root, scale=(1.0, 0.92, 0.75))
        sphere("scarf_tail", (-0.45, -0.72, 1.62), (0.2, 0.12, 0.42), ma, root, rot=(0, 0.35, 0))
    elif kind == "bow":
        cone("bow_l", (0.3, -0.5, 1.02), 0.3, 0.55, ma, head, rot=(0, -math.pi / 2, 0))
        cone("bow_r", (-0.3, -0.5, 1.02), 0.3, 0.55, ma, head, rot=(0, math.pi / 2, 0))
        sphere("bow_knot", (0, -0.5, 1.02), (0.14, 0.14, 0.14), ma, head, seg=12)
    elif kind == "glasses":
        for sx in (-1, 1):
            torus("lens", (sx * 0.4, -1.05, 0.22), 0.3, 0.05, ma, head, rot=(math.pi / 2, 0, 0))
        cyl("bridge", (0, -1.05, 0.26), 0.035, 0.22, ma, head, rot=(0, math.pi / 2, 0))
    elif kind == "flower":
        base = (0.5, -0.35, 1.0)
        for i in range(5):
            a = i * 2 * math.pi / 5
            sphere("petal", (base[0] + math.sin(a) * 0.2, base[1] - 0.02, base[2] + math.cos(a) * 0.2),
                   (0.13, 0.06, 0.13), ma, head, seg=10)
        sphere("flower_c", (base[0], base[1] - 0.05, base[2]), (0.1, 0.06, 0.1), mat("#FF8C42", 0.4), head, seg=10)


def make_character(spec):
    col, belly = spec["color"], spec.get("belly", "#F6E7C9")
    m_body, m_belly = mat(col), mat(belly)
    m_pink, m_dark, m_white = mat("#F4A6B5"), mat("#2A1B16", 0.3), mat("#FFFFFF", 0.3)
    sp = spec["species"]
    root = empty(f"{spec['id']}_root", (0, 0, 0))
    s = spec.get("scale", 1.0)
    root.scale = (s, s, s)
    sphere("body", (0, 0, 1.0), (0.85, 0.75, 0.95), m_body, root)
    sphere("belly", (0, -0.55, 0.95), (0.55, 0.3, 0.6), m_belly, root)
    legs = []
    for sx in (-1, 1):
        legs.append(sphere("leg", (sx * 0.42, -0.1, 0.28), (0.3, 0.38, 0.3), m_body, root))
    tail_scale = (0.3, 0.3, 0.75) if sp == "fox" else (0.3, 0.3, 0.3)
    sphere("tail", (0, 0.8, 0.65), tail_scale, m_belly if sp == "bunny" else m_body, root)
    if sp == "fox":
        sphere("tailtip", (0, 0.85, 1.25), (0.28, 0.28, 0.25), m_white, root)
    larm = empty("larm", (-0.95, 0, 1.6), root)
    rarm = empty("rarm", (0.95, 0, 1.6), root)
    sphere("larm_m", (0, 0, -0.45), (0.22, 0.22, 0.5), m_body, larm)
    sphere("rarm_m", (0, 0, -0.45), (0.22, 0.22, 0.5), m_body, rarm)
    head = empty("head", (0, 0, 2.4), root)
    sphere("skull", (0, 0, 0), (1.05, 0.95, 0.95), m_body, head, seg=28)
    sphere("snout", (0, -0.88, -0.22), (0.45, 0.34, 0.3), m_belly, head)
    sphere("nose", (0, -1.17, -0.08), (0.12, 0.08, 0.09), m_dark, head, seg=12)
    mouth = sphere("mouth", (0, -1.14, -0.3), (0.2, 0.06, 0.05), mat("#7A1F2B", 0.4), head, seg=12)
    eyes, brows = [], []
    for sx in (-1, 1):
        eyes.append(sphere("eye", (sx * 0.4, -0.82, 0.22), (0.25, 0.14, 0.3), m_white, head, seg=16))
        sphere("pupil", (sx * 0.4, -0.93, 0.22), (0.13, 0.08, 0.17), m_dark, head, seg=12)
        brows.append(sphere("brow", (sx * 0.4, -0.88, 0.62), (0.2, 0.06, 0.05), m_dark, head, seg=10))
        sphere("cheek", (sx * 0.68, -0.68, -0.18), (0.16, 0.06, 0.1), m_pink, head, seg=12)
        if sp == "bear":
            sphere("ear", (sx * 0.78, 0, 0.82), (0.3, 0.2, 0.3), m_body, head)
            sphere("ear_in", (sx * 0.78, -0.12, 0.82), (0.17, 0.1, 0.17), m_pink, head)
        elif sp == "bunny":
            sphere("ear", (sx * 0.42, 0, 1.5), (0.2, 0.13, 0.75), m_body, head)
            sphere("ear_in", (sx * 0.42, -0.1, 1.5), (0.11, 0.07, 0.6), m_pink, head)
        else:
            cone("ear", (sx * 0.62, 0, 1.0), 0.34, 0.75, m_body, head, rot=(0, sx * 0.25, 0))
            cone("ear_in", (sx * 0.62, -0.1, 0.96), 0.2, 0.55, m_pink, head, rot=(0, sx * 0.25, 0))
    add_accessory(spec, head, root, m_body)
    return {"spec": spec, "root": root, "head": head, "mouth": mouth, "eyes": eyes, "brows": brows, "legs": legs,
            "rarm": rarm, "larm": larm, "phase": random.Random(spec["id"]).random() * 6.28}


# ---------------------------------------------------------------- props (numbers / colours / ABC lessons)
PROP_COLORS = {"apple": "#E63946", "star": "#FFD23F", "ball": "#3A86FF", "balloon": "#FF5E7E",
               "cupcake": "#F4A6B5", "block": "#FF9F1C"}


def make_prop(kind, color, parent, loc):
    c = color or PROP_COLORS[kind]
    root = empty(f"prop_{kind}", loc, parent)
    m = mat(c, 0.35)
    if kind == "apple":
        sphere("apple", (0, 0, 0.42), (0.4, 0.38, 0.38), m, root)
        cyl("stem", (0, 0, 0.84), 0.03, 0.18, mat("#7B5233"), root)
        sphere("leaf", (0.12, 0, 0.88), (0.12, 0.05, 0.06), mat("#4FAE4F"), root, seg=10)
    elif kind == "star":
        sphere("star_c", (0, 0, 0.7), (0.3, 0.12, 0.3), m, root)
        for i in range(5):
            a = i * 2 * math.pi / 5
            cone("star_pt", (math.sin(a) * 0.3, 0, 0.7 + math.cos(a) * 0.3), 0.16, 0.42, m, root, rot=(0, a, 0))
    elif kind == "ball":
        sphere("ball", (0, 0, 0.45), (0.45, 0.45, 0.45), m, root)
        torus("ball_band", (0, 0, 0.45), 0.45, 0.04, mat("#FFFFFF", 0.3), root)
    elif kind == "balloon":
        sphere("balloon", (0, 0, 1.45), (0.42, 0.42, 0.52), m, root)
        cone("knot", (0, 0, 0.9), 0.07, 0.12, m, root, rot=(math.pi, 0, 0))
        cyl("string", (0, 0, 0.45), 0.012, 0.9, mat("#DDDDDD"), root)
    elif kind == "cupcake":
        cyl("cup", (0, 0, 0.2), 0.3, 0.4, mat("#C98B4B"), root)
        sphere("frost", (0, 0, 0.5), (0.34, 0.34, 0.26), m, root)
        sphere("cherry", (0, 0, 0.78), (0.09, 0.09, 0.09), mat("#D62828"), root, seg=10)
    else:  # block
        box("block", (0, 0, 0.32), (0.64, 0.64, 0.64), m, root, rot=(0, 0, 0.3))
    return root


def build_scene_props():
    """One prop group per scene; moved into view only while that scene is playing."""
    groups = []
    per_row = 5 if VERTICAL else 6
    for si, sc in enumerate(TL["scenes"]):
        grp = empty(f"props_{si}", (0, 0, -500))
        items = []
        for p in sc.get("props", []):
            items += [(p["type"], p.get("color"))] * p["count"]
        rows = [items[i:i + per_row] for i in range(0, len(items), per_row)]
        for r, row in enumerate(rows):
            x0 = -(len(row) - 1) * 0.75
            for i, (kind, color) in enumerate(row):
                make_prop(kind, color, grp, (x0 + i * 1.5, -3.3 - r * 1.5, 0))
        groups.append(grp)
    return groups


# ---------------------------------------------------------------- set dressing
def tree(x, y, o, scale, green):
    cyl("trunk", (o + x, y, 1.2 * scale), 0.35 * scale, 2.4 * scale, mat("#7B5233"))
    sphere("crown", (o + x, y, 3.4 * scale), (1.7 * scale,) * 3, mat(green))
    sphere("crown2", (o + x + 0.4 * scale, y, 4.4 * scale), (1.2 * scale,) * 3, mat(green))


def build_sets():
    rnd = random.Random(7)
    used = {s["setting"] for s in TL["scenes"]}
    for name, o in SET_OFFSET.items():
        if name not in used:
            continue
        ground = {"meadow": "#86CF62", "forest": "#5CA553", "village": "#8AD069", "beach": "#F4E0A8"}[name]
        plane(f"{name}_ground", (o, 8, 0), (70, 60), mat(ground, 0.9))
        hill = {"meadow": "#6DB84F", "forest": "#3E8E45", "village": "#74BF58", "beach": "#4FB3D9"}[name]
        for i, hx in enumerate((-22, 0, 24)):
            sphere("hill", (o + hx, 34, -3), (20 + i * 3, 10, 9 + (i % 2) * 3), mat(hill, 0.8), seg=24)
        for i in range(5):
            sphere("cloud", (o + rnd.uniform(-25, 25), 38, rnd.uniform(14, 22)),
                   (rnd.uniform(3, 6), 1.5, rnd.uniform(1.2, 2)), mat("#FFFFFF", 1.0))
        if name in ("meadow", "forest"):
            n = 9 if name == "forest" else 4
            g = "#2F7F3A" if name == "forest" else "#59B04A"
            for i in range(n):
                tree(rnd.choice([-1, 1]) * rnd.uniform(7, 24), rnd.uniform(4, 16), o, rnd.uniform(0.8, 1.3), g)
            for i in range(26):
                c = rnd.choice(["#FF5E7E", "#FFD23F", "#FFFFFF", "#B57BFF"])
                sphere("flower", (o + rnd.uniform(-14, 14), rnd.uniform(2, 10), 0.18), (0.16, 0.16, 0.16), mat(c))
            if name == "forest":
                for i in range(6):
                    mx, my = o + rnd.uniform(-10, 10), rnd.uniform(3, 9)
                    cyl("stem", (mx, my, 0.25), 0.12, 0.5, mat("#F3EBDD"))
                    sphere("cap", (mx, my, 0.55), (0.35, 0.35, 0.22), mat("#E5452F"))
        if name == "village":
            for i, hx in enumerate((-13, 2, 14)):
                hc = ["#F2B5A0", "#F7E08A", "#A9D3F5"][i]
                box("house", (o + hx, 12, 2.2), (5.5, 4.5, 4.4), mat(hc))
                cone("roof", (o + hx, 12, 5.6), 4.4, 2.4, mat("#C4553B"), rot=(0, 0, math.pi / 4))
                box("door", (o + hx, 9.7, 1.1), (1.1, 0.12, 2.2), mat("#7B5233"))
            plane("path", (o, 4, 0.02), (6, 40), mat("#E9D9B4", 0.9))
            for x in (-20, 20):
                tree(x, 8, o, 1.0, "#4FAE4F")
        if name == "beach":
            plane("sea", (o, 26, 0.05), (70, 30), mat("#3FB1DE", 0.15))
            plane("wet", (o, 12.5, 0.03), (70, 3), mat("#DCC48A", 0.7))
            cyl("pole", (o + 9, 7, 2.0), 0.08, 4.0, mat("#8A6A4A"))
            cone("umbrella", (o + 9, 7, 4.1), 2.4, 1.0, mat("#FF6B6B"))
            sphere("ball", (o - 8, 4, 0.7), (0.7, 0.7, 0.7), mat("#FFD23F"))
            for i in range(6):
                sphere("shell", (o + rnd.uniform(-12, 12), rnd.uniform(2, 9), 0.08), (0.2, 0.15, 0.08), mat("#F7C6D0"))


# ---------------------------------------------------------------- render setup
def setup():
    scene.render.engine = "CYCLES"
    cy = scene.cycles
    cy.device = "CPU"
    cy.samples = args.samples
    cy.use_denoising = True
    cy.denoiser = "OPENIMAGEDENOISE"
    cy.max_bounces = 3
    cy.caustics_reflective = cy.caustics_refractive = False
    cy.use_adaptive_sampling = True
    scene.render.use_persistent_data = True
    scene.render.resolution_x, scene.render.resolution_y = W, H
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGB"
    scene.view_settings.view_transform = "Standard"
    w = bpy.data.worlds.new("World")
    scene.world = w
    w.use_nodes = True
    bg = next(n for n in w.node_tree.nodes if n.type == "BACKGROUND")
    bg.inputs["Color"].default_value = hexcol("#9ED8FF")
    bg.inputs["Strength"].default_value = 1.1
    sun = bpy.data.lights.new("Sun", "SUN")
    sun.energy = 3.5
    sun.angle = math.radians(12)
    so = bpy.data.objects.new("Sun", sun)
    scene.collection.objects.link(so)
    so.rotation_euler = (math.radians(48), math.radians(8), math.radians(-28))
    cam = bpy.data.cameras.new("Cam")
    cam.sensor_fit = "HORIZONTAL"
    cam.lens = 36 if VERTICAL else 32
    co = bpy.data.objects.new("Cam", cam)
    scene.collection.objects.link(co)
    scene.camera = co
    return co


# ---------------------------------------------------------------- per-frame pose
def scene_index(f):
    idx = 0
    for i, s in enumerate(TL["scenes"]):
        if s["start_frame"] <= f:
            idx = i
    return idx


def slots(n):
    base = {1: [0.0], 2: [-2.3, 2.3], 3: [-4.6, 0.0, 4.6]}
    return base[min(n, 3)]


def look_at(cam, loc, target):
    cam.location = loc
    cam.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()


BROW_BASE_Z = 0.62


def apply(f, chars, cam, prop_groups, hero=False):
    si = scene_index(f)
    sc = TL["scenes"][si]
    ox = SET_OFFSET[sc["setting"]]
    present = sc["present"]
    pos = dict(zip(present, slots(len(present))))
    for i, g in enumerate(prop_groups):
        g.location = (ox, 0, 0) if i == si else (0, 0, -500)
    outro = f >= TL["outro_start_frame"]
    lines = [l for l in TL["lines"] if l["scene"] == si]
    cur = None
    for l in lines:
        if l["start_frame"] <= f:
            cur = l
    speaking = cur is not None and cur["start_frame"] <= f < cur["end_frame"]
    spk = cur["speaker"] if cur else "narrator"

    for cid, ch in chars.items():
        r = ch["root"]
        if cid not in pos:
            r.location = (0, 0, -300)
            continue
        bx, ph = pos[cid], ch["phase"]
        x, z, rot_head, eye_s, mouth_w, mouth_h = bx, 0.0, 0.0, 1.0, 1.0, 0.04
        arm_r, arm_l, leg_a = 0.0, 0.0, 0.0
        brow_dz, brow_rot = 0.0, 0.0
        z += math.sin(f * 0.2 + ph) * 0.04                              # idle bob
        if (f + int(ph * 10)) % 110 < 4:                                # blink
            eye_s = 0.12
        if spk in pos and spk != cid and not outro:
            rot_head = 0.28 * (1 if pos[spk] > bx else -1)              # look at the speaker
        if hero:
            mouth_h, mouth_w, brow_dz, brow_rot = 0.26, 1.3, 0.03, -0.15 * 1
            arm_r = -2.3 + math.sin(f * 0.4) * 0.3 if cid == present[0] else 0.0
            z += 0.05
        elif outro:
            t = (f - TL["outro_start_frame"]) / FPS
            arm_r = -2.3 + math.sin(t * 11 + ph) * 0.35
            mouth_w, mouth_h, brow_dz = 1.3, 0.14, 0.03
            z += abs(math.sin(t * 5 + ph)) * 0.08
        elif cur is not None and spk == cid:
            t = (f - cur["start_frame"]) / FPS
            idx = f - cur["start_frame"]
            env = cur["env"][idx] if speaking and 0 <= idx < len(cur["env"]) else 0.0
            mouth_h = 0.05 + 0.30 * env
            z += env * 0.07
            act, emo = cur["action"], cur["emotion"]
            arm_r = math.sin(t * 6) * 0.18 * env                        # little talking gestures
            arm_l = -math.sin(t * 6 + 1) * 0.18 * env
            if act == "jump" and t < 1.4:
                z += max(0.0, math.sin(t * math.pi * 2.2)) * 0.9
            elif act == "wave" and t < 1.8:
                arm_r = -2.3 + math.sin(t * 11) * 0.35
            elif act == "walk":
                x += math.sin(t * 2.0) * 0.45
                z += abs(math.sin(t * 8)) * 0.1
                leg_a = math.sin(t * 8) * 0.18
            if emo == "sad":
                rot_head, mouth_w, mouth_h, brow_dz, brow_rot = 0.0, 0.7, mouth_h * 0.6, -0.02, 0.45
            elif emo == "surprised":
                eye_s = 1.0 if eye_s < 0.5 else 1.3
                mouth_h += 0.08
                brow_dz = 0.14
            elif emo == "happy":
                mouth_w, brow_dz, brow_rot = 1.25, 0.03, -0.15
                z += abs(math.sin(t * 5)) * 0.05
        r.location = (ox + x, 0, z)
        ch["head"].rotation_euler = (math.sin(f * 0.13 + ph) * 0.02, 0, rot_head)
        ch["mouth"].scale = (0.2 * mouth_w, 0.06, mouth_h)
        for e in ch["eyes"]:
            e.scale = (0.25 * (1 + max(0.0, eye_s - 1) * 0.5), 0.14, 0.3 * eye_s)
        for b, sx in zip(ch["brows"], (-1, 1)):
            b.location.z = BROW_BASE_Z + brow_dz + (0.0 if eye_s > 0.5 else -0.1)
            b.rotation_euler = (0, sx * brow_rot, 0)
        ch["rarm"].rotation_euler = (0, arm_r, 0)
        ch["larm"].rotation_euler = (0, arm_l, 0)
        ch["legs"][0].location.z = 0.28 + max(0.0, leg_a)
        ch["legs"][1].location.z = 0.28 + max(0.0, -leg_a)

    # camera: wide shot for the opening, props, hero and outro; otherwise a medium shot on the speaker
    k = 0.74 if VERTICAL else 1.0
    if hero:
        look_at(cam, (ox, -8.3, 3.2), (ox, 0, 2.15))
        return
    wide = outro or f < int(TL["lead_in"] * FPS) or bool(sc.get("props"))
    cur_i = max(0, f - sc["start_frame"])
    if wide or not (spk in pos and cur):
        d = (14.0 - 1.0 * min(1.0, cur_i / max(1, sc["end_frame"] - sc["start_frame"]))) * k
        look_at(cam, (ox, -d, 4.3 * (0.85 if VERTICAL else 1)), (ox, 0, 1.7))
        return
    nxt = [l for l in lines if l["start_frame"] > cur["start_frame"]]
    end = nxt[0]["start_frame"] if nxt else sc["end_frame"]
    shot_t = (f - cur["start_frame"]) / max(1, end - cur["start_frame"])
    sx = ox + pos[spk]
    d = (8.2 - 0.9 * shot_t) * k
    look_at(cam, (sx * 0.85 + ox * 0.15, -d, 2.6), (sx, 0, 1.9))


def main():
    cam = setup()
    build_sets()
    chars = {c["id"]: make_character(c) for c in TL["characters"]}
    prop_groups = build_scene_props()
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)

    if args.thumb:
        scene.cycles.samples = max(args.samples, 48)
        # hero frame: the first scene that has a real character speaking, a moment after the line starts
        l = next((l for l in TL["lines"] if l["speaker"] != "narrator"), TL["lines"][0])
        f = l["start_frame"] + 4
        apply(f, chars, cam, prop_groups, hero=True)
        scene.render.filepath = str(Path(args.thumb).with_suffix(""))
        bpy.ops.render.render(write_still=True)
        print("THUMB_DONE")
        return

    frames = list(range(0, TL["total_frames"], args.step))
    si_, sn_ = (int(v) for v in args.shard.split("/"))
    frames = frames[si_ * len(frames) // sn_:(si_ + 1) * len(frames) // sn_]
    if args.limit:
        frames = frames[: args.limit]
    for n, f in enumerate(frames):
        fp = out / f"frame_{f:05d}.png"
        if fp.exists():          # resumable after a timeout / re-run
            continue
        apply(f, chars, cam, prop_groups)
        scene.render.filepath = str(fp.with_suffix(""))
        bpy.ops.render.render(write_still=True)
        if n % 20 == 0:
            print(f"RENDER {n + 1}/{len(frames)}", flush=True)
    print("RENDER_DONE")


main()
