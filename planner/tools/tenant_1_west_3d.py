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
     "new": mat("new", srgb("#f6e3df"), .8), "glass": mat("glass", srgb("#cfe2ea"), .05, alpha=.25, trans=.9),
     "wood": mat("wood", srgb("#c9a27a"), .55), "chair": mat("chair", srgb("#3d3f42"), .6), "white": mat("white", srgb("#fbfbfa"), .5),
     "grey": mat("grey", srgb("#9aa0a3"), .6), "steel": mat("steel", srgb("#7c8387"), .35), "text": mat("text", srgb("#222222"), .9)}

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
REGION = U.buffer(0.05).union(box(220.6, 15.3, 222.3, 17.95))     # with the server room (04), which sits in the core
prism(box(220.85, 15.49, 222.07, 17.82), -0.15, 0.0, M["floor"], "server_floor")
prism(U, -0.15, 0.0, M["floor"], "floor")
walls = unary_union([Polygon(w["outer"]).intersection(REGION) for w in W.FM["walls"] if Polygon(w["outer"]).intersects(REGION)])
cols = unary_union([Polygon(c["polygon"]["outer"]).intersection(REGION) for c in W.FM["columns"] if Polygon(c["polygon"]["outer"]).intersects(REGION)])
prism(walls, 0, H, M["wall"], "walls"); prism(walls, H, H + .01, M["cut"], "walls_cut")
prism(cols, 0, H, M["wall"], "columns"); prism(cols, H, H + .01, M["cut"], "cols_cut")
if THICK is not None:
    prism(THICK, 0, H, M["wall"], "thick"); prism(THICK, H, H + .01, M["cut"], "thick_cut")
band = U.difference(U.buffer(-0.36))
win = band.difference(walls.buffer(.01)).difference(cols.buffer(.01))
win = unary_union([g for g in getattr(win, "geoms", [win]) if g.area > .03])
prism(win, 0, SILL, M["wall"], "parapet"); prism(win, HEAD, H, M["wall"], "header"); prism(win, H, H + .01, M["cut"], "win_cut")
prism(win.buffer(-.12) if not win.buffer(-.12).is_empty else win, SILL, HEAD, M["glass"], "glass")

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
az, el = math.radians(-35), math.radians(42)                  # look from the courtyard side, down at the cut walls
d = 60
cam.location = (d * math.cos(el) * math.sin(az), -d * math.cos(el) * math.cos(az), d * math.sin(el))
cam.rotation_euler = (Vector((0, 0, 0)) - cam.location).to_track_quat("-Z", "Y").to_euler()
scene.render.engine = "CYCLES"; scene.cycles.samples = int(os.environ.get("SAMPLES", 96)); scene.cycles.use_denoising = True; scene.cycles.device = "CPU"
scene.view_settings.view_transform = "Standard"; scene.view_settings.look = "Medium Contrast"; scene.view_settings.exposure = -0.25
scene.render.resolution_x, scene.render.resolution_y = int(os.environ.get("RX", 2400)), int(os.environ.get("RY", 1700)); scene.render.film_transparent = True
scene.render.filepath = out
bpy.ops.render.render(write_still=True)
from PIL import Image                                       # transparent render on a white sheet
im = Image.open(out).convert("RGBA"); bg = Image.new("RGBA", im.size, (255, 255, 255, 255)); bg.alpha_composite(im)
bg.convert("RGB").save(out)
print("written", out)
