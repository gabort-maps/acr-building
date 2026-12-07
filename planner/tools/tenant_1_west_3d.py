"""3D cut-away view of a west wing tenant layout (Blender bpy, Cycles). Usage: python3 tenant_1_west_3d.py <version> <out.png>"""
import sys, math, os
sys.path.insert(0, os.path.dirname(__file__))
import tenant_1_west_sheets as W
from shapely.geometry import Polygon, LineString, box
from shapely.ops import unary_union
import bpy, bmesh
from mathutils import Vector

v, out = sys.argv[1], sys.argv[2]
P, D, DEMO, PIECES, LABELS, THICK = W.build(v)
U = W.UNIT
X0, Y0 = U.centroid.x, U.centroid.y          # work near the origin
H = 2.7                                       # cut height of every wall
SILL, HEAD = 0.85, 2.5

bpy.ops.wm.read_factory_settings(use_empty=True)
scene = bpy.context.scene

def mat(name, rgb, rough=0.6, alpha=1.0, trans=0.0):
    m = bpy.data.materials.new(name); m.use_nodes = True
    b = m.node_tree.nodes["Principled BSDF"]
    b.inputs["Base Color"].default_value = (*rgb, 1); b.inputs["Roughness"].default_value = rough
    if trans:
        b.inputs["Transmission Weight"].default_value = trans; b.inputs["IOR"].default_value = 1.05
    if alpha < 1:
        b.inputs["Alpha"].default_value = alpha
    return m
srgb = lambda h: tuple(((int(h[i:i+2], 16) / 255) ** 2.2) for i in (1, 3, 5))
M = {"floor": mat("floor", srgb("#9e978e"), .9), "wall": mat("wall", srgb("#f4f3f0"), .8), "cut": mat("cut", srgb("#2b2b2b"), .9),
     "new": mat("new", srgb("#f6e3df"), .8), "glass": mat("glass", srgb("#9fb9c6"), .05, alpha=.55, trans=.5),
     "wood": mat("wood", srgb("#c9a27a"), .55), "chair": mat("chair", srgb("#3d3f42"), .6), "white": mat("white", srgb("#fbfbfa"), .5),
     "grey": mat("grey", srgb("#9aa0a3"), .6), "frame": mat("frame", srgb("#4a4f53"), .4), "screen": mat("screen", srgb("#1d1f21"), .3), "steel": mat("steel", srgb("#7c8387"), .35), "text": mat("text", srgb("#222222"), .9)}

def prism(poly, z0, z1, m, name="p"):
    """Extrude a shapely polygon (holes allowed) between z0 and z1."""
    polys = getattr(poly, "geoms", [poly])
    for pg in polys:
        if pg.is_empty or pg.area < 1e-4: continue
        bm = bmesh.new()
        tri = __import__("shapely").ops.triangulate(pg)
        for t in tri:
            if not pg.buffer(1e-6).contains(t.representative_point()): continue
            c = list(t.exterior.coords)[:3]
            bm.faces.new([bm.verts.new((x - X0, y - Y0, z1)) for x, y in c])
            bm.faces.new([bm.verts.new((x - X0, y - Y0, z0)) for x, y in c[::-1]])
        for ring in [pg.exterior, *pg.interiors]:
            cs = list(ring.coords)
            for (ax, ay), (bx, by) in zip(cs, cs[1:]):
                bm.faces.new([bm.verts.new(p) for p in ((ax-X0, ay-Y0, z0), (bx-X0, by-Y0, z0), (bx-X0, by-Y0, z1), (ax-X0, ay-Y0, z1))])
        bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=1e-5)
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
        me = bpy.data.meshes.new(name); bm.to_mesh(me); bm.free()
        ob = bpy.data.objects.new(name, me); ob.data.materials.append(m); scene.collection.objects.link(ob)

def cyl(x, y, r, z0, z1, m):
    bpy.ops.mesh.primitive_cylinder_add(radius=r, depth=z1 - z0, location=(x - X0, y - Y0, (z0 + z1) / 2), vertices=24)
    bpy.context.object.data.materials.append(m)

# ---------------------------------------------------------------- shell
# everything the A3 sheet labels is modelled: the wing, plus the server room (04), which sits in the core
SERVER = box(220.85, 15.49, 222.07, 17.82)
REGION = U.buffer(0.05).union(SERVER.buffer(0.12, join_style=2))
prism(U, -0.15, 0.0, M["floor"], "floor"); prism(SERVER, -0.15, 0.0, M["floor"], "server_floor")
from shapely.geometry import Point as _Pt
missing = [n for x, y, n, a in LABELS if not REGION.contains(_Pt(x, y))]
assert not missing, f"rooms on the sheet missing from the 3D model: {missing}"
# facades: side, band (outer face to inner face), axis along the facade, sill and head of its windows (site photos)
FAC = {"A": (box(202.22, 20.75, 220.78, 21.1), 0, 0.8, 2.5),      # back, wide double windows over fan coils
       "B": (box(202.22, 0.35, 218.77, 0.75), 0, 0.8, 2.5),       # courtyard, ribbon windows
       "C": (box(202.22, 0.35, 202.6, 21.1), 1, 0.8, 2.5),        # end, ribbon windows
       "D": (box(218.41, 0.35, 218.77, 7.88), 1, 0.0, H)}          # atrium glazing, floor to ceiling
bands = unary_union([f[0] for f in FAC.values()])
walls = unary_union([Polygon(w["outer"]).intersection(REGION) for w in W.FM["walls"] if Polygon(w["outer"]).intersects(REGION)]).difference(bands.buffer(.12))   # drafting lines just inside the facade would hide the windows
cols = unary_union([Polygon(c["polygon"]["outer"]).intersection(REGION) for c in W.FM["columns"] if Polygon(c["polygon"]["outer"]).intersects(REGION)])
prism(walls, 0, H, M["wall"], "walls"); prism(walls, H, H + .01, M["cut"], "walls_cut")
prism(cols, 0, H, M["wall"], "columns"); prism(cols, H, H + .01, M["cut"], "cols_cut")
if THICK is not None:
    prism(THICK, 0, H, M["wall"], "thick"); prism(THICK, H, H + .01, M["cut"], "thick_cut")

def merge(iv, tol):
    out = []
    for a, b in sorted(iv):
        if out and a < out[-1][1] + tol - 1e-6: out[-1][1] = max(out[-1][1], b)
        else: out.append([a, b])
    return out

for side, (band, ax, sill, head) in FAC.items():
    lines = [LineString(w) for w in W.FM["windows"] if band.buffer(.08).contains(LineString(w))]
    iv = [(min(c[ax] for c in l.coords), max(c[ax] for c in l.coords)) for l in lines
          if abs(l.coords[0][1 - ax] - l.coords[-1][1 - ax]) < .01 and l.length >= .3]
    wins = merge([i for i in iv if i[1] - i[0] > .95], 0.0)       # bays of glass; the 0.9 m pieces between them are pier panels
    b0, b1 = (band.bounds[1], band.bounds[3]) if ax == 0 else (band.bounds[0], band.bounds[2])
    mid = (b0 + b1) / 2
    rect = lambda u0, u1, v0, v1: box(u0, v0, u1, v1) if ax == 0 else box(v0, u0, v1, u1)
    opening = unary_union([rect(w0, w1, b0 - .01, b1 + .01) for w0, w1 in wins]) if wins else Polygon()
    solid = band.difference(opening)
    prism(solid, 0, H, M["wall"], "facade"); prism(solid, H, H + .01, M["cut"], "facade_cut")
    for w0, w1 in wins:
        o = rect(w0, w1, b0, b1)
        if sill > 0: prism(o, 0, sill, M["wall"], "parapet")
        if head < H: prism(o, head, H, M["wall"], "lintel"); prism(o, H, H + .01, M["cut"], "lintel_cut")
        pane = rect(w0, w1, mid - .015, mid + .015)
        prism(pane, sill, head, M["glass"], "glass")
        fr = rect(w0, w1, mid - .05, mid + .05)                   # frame round the opening
        prism(fr.difference(rect(w0 + .06, w1 - .06, mid - .06, mid + .06)), sill, head, M["frame"], "frame")
        prism(fr, sill, sill + .06, M["frame"], "frame_b"); prism(fr, head - .06, head, M["frame"], "frame_t")
        panes = merge([i for i in iv if w0 - .01 <= i[0] and i[1] <= w1 + .01 and i[1] - i[0] < (w1 - w0) - .1], 0.0)
        for (p0, p1), (q0, q1) in zip(panes, panes[1:]):            # mullions between panes
            if q0 - p1 < .3: prism(rect(p1 - .01, q0 + .01, mid - .05, mid + .05), sill, head, M["frame"], "mullion")
        if sill >= .5:                                             # inside window board
            inner = b0 if (band.bounds[1] if ax == 0 else band.bounds[0]) > 10 else b1
            prism(rect(w0, w1, min(inner, mid), max(inner, mid)).buffer(0), sill - .03, sill, M["white"], "sill")

# ---------------------------------------------------------------- partitions and doors
for p in P:
    g = LineString([p.a, p.b]).buffer(0.05, cap_style=2)
    prism(g, 0, H, M["wall"] if p.existing else M["new"], "partition"); prism(g, H, H + .01, M["cut"], "part_cut")
for d in D:
    g = LineString([d.a, d.b]).buffer(0.05, cap_style=2)
    prism(g, 2.1, H, M["wall"], "door_head")
    h, f = d.a, d.b; sw = list(d.swing.exterior.coords)       # leaf stands open at 90 degrees
    tip = max(sw[1:-1], key=lambda q: math.dist(q, f))
    prism(LineString([h, tip]).buffer(0.02, cap_style=2), 0, 2.08, M["wood"], "leaf")

# ---------------------------------------------------------------- furniture
HGT = {"desk": .74, "table": .74, "counter": .9, "tall": 2.1, "cabinet": .75, "shelf": 2.0, "rack": 2.0}
for q in PIECES:
    g = q.poly; k = q.kind
    if not REGION.contains(g): continue
    if k == "chair":
        x0, y0, x1, y1 = g.bounds; s = (x1 - x0)
        seat = g.buffer(-s * .1)
        prism(seat, .42, .5, M["chair"], "seat")
        c = g.centroid; cyl(c.x, c.y, .03, 0, .42, M["steel"])
        if q.facing:
            fx, fy = q.facing; bx, by = c.x - fx * s * .42, c.y - fy * s * .42
            back = LineString([(bx - fy * s * .38, by + fx * s * .38), (bx + fy * s * .38, by - fx * s * .38)]).buffer(.03, cap_style=2)
            prism(back, .5, .9, M["chair"], "back")
    elif k == "stool":
        c = g.centroid; cyl(c.x, c.y, .18, .72, .78, M["chair"]); cyl(c.x, c.y, .025, 0, .72, M["steel"])
    elif k == "table" and g.bounds[2] - g.bounds[0] < .5 or k == "table" and g.bounds[3] - g.bounds[1] < .5:
        prism(g, 1.02, 1.06, M["wood"], "bar")                 # thin bar for high stools
        for c in (g.buffer(-.08).exterior.coords[0], g.buffer(-.08).exterior.coords[2]):
            cyl(c[0], c[1], .03, 0, 1.02, M["steel"])
    elif k in ("desk", "table"):
        z = HGT[k]; prism(g, z - .03, z, M["wood"], k)
        if k == "desk":                                         # one screen at the back edge, facing the sitter
            x0, y0, x1, y1 = g.bounds; c = g.centroid
            sitter = min((p for p in PIECES if p.kind == "chair" and p.facing), key=lambda p: p.poly.distance(g))
            fx, fy = sitter.facing
            if abs(fx) > abs(fy): sx = x1 - .12 if fx > 0 else x0 + .12; scr = box(sx - .015, c.y - .3, sx + .015, c.y + .3)
            else: sy = y1 - .12 if fy > 0 else y0 + .12; scr = box(c.x - .3, sy - .015, c.x + .3, sy + .015)
            prism(scr, z + .1, z + .45, M["screen"], "screen")
        for c in list(g.buffer(-.06, join_style=2).exterior.coords)[:-1]:
            cyl(c[0], c[1], .025, 0, z - .03, M["steel"])
    else:
        prism(g, 0, HGT.get(k, .75), M["white"] if k in ("counter", "tall", "cabinet") else M["grey"], k)
        if k == "counter": prism(g, .9, .93, M["grey"], "worktop")

# ---------------------------------------------------------------- light, camera, render
w = bpy.data.worlds.new("w"); scene.world = w; w.use_nodes = True
w.node_tree.nodes["Background"].inputs["Color"].default_value = (1, 1, 1, 1); w.node_tree.nodes["Background"].inputs["Strength"].default_value = .55
sun = bpy.data.objects.new("sun", bpy.data.lights.new("sun", "SUN")); scene.collection.objects.link(sun)
sun.data.energy = 2.6; sun.data.angle = math.radians(8); sun.rotation_euler = (math.radians(40), math.radians(10), math.radians(-30))
cam = bpy.data.objects.new("cam", bpy.data.cameras.new("cam")); scene.collection.objects.link(cam); scene.camera = cam
cam.data.type = "ORTHO"; cam.data.ortho_scale = 31
az, el = math.radians(float(os.environ.get("AZ", -35))), math.radians(float(os.environ.get("EL", 42)))
d = 60
cam.location = (d * math.cos(el) * math.sin(az), -d * math.cos(el) * math.cos(az), d * math.sin(el))
cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.render.engine = "CYCLES"; scene.cycles.samples = int(os.environ.get("SAMPLES", 128)); scene.cycles.use_denoising = True; scene.cycles.device = "CPU"
scene.view_settings.view_transform = "Standard"; scene.view_settings.look = "Medium Contrast"; scene.view_settings.exposure = -0.25
scene.render.resolution_x, scene.render.resolution_y = int(os.environ.get("RX", 2400)), int(os.environ.get("RY", 1700)); scene.render.film_transparent = True
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
from PIL import Image                                       # transparent render on a white sheet
im = Image.open(out).convert("RGBA"); bg = Image.new("RGBA", im.size, (255, 255, 255, 255)); bg.alpha_composite(im)
bg.convert("RGB").save(out)
print("written", out)
