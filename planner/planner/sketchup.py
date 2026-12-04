"""Export a checked layout as a SketchUp build script (for the Trimble SketchUp connector).

The script is plain data plus a fixed builder: floor, walls, glazing,
partitions and furniture as boxes and extrusions, in millimetres from a local
origin. Walls exist twice, full height and cut at 1.2 m, on separate layers,
so one file holds a dollhouse view, a plan view and eye-level views.
"""
from __future__ import annotations

import json
import math

from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from .layout import Context

H_FULL, H_CUT = 2.70, 1.20
CAMERAS = {"default_eye_height_m": 1.6}


def _ccw(poly: Polygon):
    ring = list(poly.exterior.coords[:-1])
    if not poly.exterior.is_ccw:
        ring.reverse()
    return ring


def data(fm: dict, ctx: Context, views: list | None = None, below: dict | None = None) -> dict:
    units = [Polygon(u["polygon"]["outer"]) for u in fm["units"]]
    core = Polygon(fm["core"]["polygon"]) if fm.get("core") else None
    terraces = [Polygon(t["polygon"]) for t in fm["terraces"]]
    indoor = unary_union(units + ([core] if core is not None else []))
    everything = unary_union([indoor] + terraces)
    ox, oy = (round(v) for v in everything.bounds[:2])
    q = lambda x, y: [int(round((x - ox) * 1000)), int(round((y - oy) * 1000))]
    ring = lambda poly: [q(x, y) for x, y in _ccw(poly)]

    near = indoor.buffer(0.3)
    walls = [Polygon(w["outer"]).simplify(0.005) for w in fm["walls"]]
    walls = [w for w in walls if w.intersects(near) and w.area > 0.002]
    # Strips drawn just outside the outer face are door thresholds and sills, not walls.
    sills = [w for w in walls if w.intersection(indoor).area < 0.1 * w.area]
    walls = [w for w in walls if w.intersection(indoor).area >= 0.1 * w.area]
    walls += [Polygon(c["polygon"]["outer"]).simplify(0.005) for c in fm["columns"] if Polygon(c["polygon"]["outer"]).intersects(near)]

    # Glazing: stretches of the outer face of the units with no wall behind them.
    fp_edge = Polygon(fm["footprint"]["outer"]).exterior
    solid = unary_union(walls).buffer(0.02)
    glass = []
    for u in units:
        gaps = u.exterior.difference(solid)
        for seg in getattr(gaps, "geoms", [gaps]):
            if seg.geom_type != "LineString" or seg.length < 0.3 or fp_edge.distance(seg.centroid) > 0.35:
                continue
            (x0, y0), (x1, y1) = seg.coords[0], seg.coords[-1]
            if abs(x0 - x1) < 0.01 or abs(y0 - y1) < 0.01:
                glass.append(q(min(x0, x1), min(y0, y1)) + q(max(x0, x1), max(y0, y1)))

    pieces = []
    for p in ctx.pieces:
        if p.kind == "aisle":
            continue
        x0, y0, x1, y1 = p.poly.bounds
        f = [round(p.facing[0]), round(p.facing[1])] if p.facing else [0, 0]
        pieces.append([p.kind] + q(x0, y0) + q(x1, y1) + f)
    parts = [[w.wall] + q(min(w.a[0], w.b[0]), min(w.a[1], w.b[1])) + q(max(w.a[0], w.b[0]), max(w.a[1], w.b[1]))
             for w in ctx.partitions]
    # Solid partitions merged into outlines, so walls that meet share no coincident faces.
    solid_parts = unary_union([w.poly for w in ctx.partitions if w.wall != "GW"]) if any(w.wall != "GW" for w in ctx.partitions) else None
    part_rings = [ring(g.simplify(0.002)) for g in getattr(solid_parts, "geoms", [solid_parts])] if solid_parts is not None else []
    cx, cy = ctx.unit.centroid.x, ctx.unit.centroid.y
    # Railings: terrace edges that do not run along the building.
    rails = []
    for t in terraces:
        ring_pts = list(t.exterior.coords)
        for a, b in zip(ring_pts, ring_pts[1:]):
            mid = LineString([a, b]).centroid
            if indoor.distance(mid) > 0.25 and LineString([a, b]).length > 0.5:
                rails.append(q(*a) + q(*b))
    # Ceiling lights: a regular grid over the indoor floor, kept off the walls.
    lights = []
    for poly in units:
        inner = poly.buffer(-0.9)
        x0, y0, x1, y1 = poly.bounds
        nx, ny = max(1, round((x1 - x0) / 2.4)), max(1, round((y1 - y0) / 3.0))
        for i in range(nx):
            for j in range(ny):
                px, py = x0 + (x1 - x0) * (i + 0.5) / nx, y0 + (y1 - y0) * (j + 0.5) / ny
                if inner.contains(Point(px, py)):
                    lights.append(q(px, py))
    doors = []
    for d in ctx.doors:
        row = [d.kind] + q(*d.a) + q(*d.b)
        if d.swing is not None:                       # hinge and the leaf's open position, from the checked swing
            pts_ = list(d.swing.exterior.coords)
            row += q(*pts_[0]) + q(*pts_[-2])
        doors.append(row)
    # The roof of the floor below, seen from the terraces and windows.
    roof = [ring(Polygon(below["footprint"]["outer"]).simplify(0.02))] if below else []
    return {
        "origin": [ox, oy], "roof": roof, "part_rings": part_rings, "rails": rails, "lights": lights, "doors": doors,
        "unit": ring(ctx.unit), "entries": [q(e.x, e.y) for e in ctx.entries],
        "floors": [ring(u) for u in units] + ([ring(core)] if core is not None else []),
        "decks": [ring(t) for t in terraces],
        "walls": [ring(w) for w in walls], "sills": [ring(w) for w in sills],
        "glass": glass, "parts": parts, "pieces": pieces,
        "centre": q(cx, cy), "extent": q(*everything.bounds[2:]),
        "views": [[v["name"]] + q(v["at"][0], v["at"][1]) + [v["angle_deg"]] for v in (views or [])],
    }


def default_views(ctx: Context) -> list:
    """Three eye-level camera positions when the building config names none: from the
    entrance, from the point farthest from it, and from the point farthest from both.
    All stand on walkable floor and look at the centre of the unit."""
    solid = unary_union([p.poly for p in ctx.pieces if p.kind != "aisle"] + [w.poly for w in ctx.partitions])
    floor = ctx.free.difference(solid.buffer(0.6)).buffer(-0.5)
    x0, y0, x1, y1 = ctx.unit.bounds
    grid = [Point(x0 + 0.5 * i, y0 + 0.5 * j) for i in range(int((x1 - x0) / 0.5) + 1) for j in range(int((y1 - y0) / 0.5) + 1)]
    grid = [p for p in grid if floor.contains(p)]
    if not grid:
        return []
    c = ctx.unit.centroid
    start = ctx.entries[0] if ctx.entries else c
    chosen = [min(grid, key=lambda p: (round(p.distance(start), 3), p.x, p.y))]
    while len(chosen) < 3:
        chosen.append(max(grid, key=lambda p: (round(min(p.distance(q) for q in chosen), 3), -p.x, -p.y)))
    return [{"name": f"view_{'abc'[i]}", "at": [round(p.x, 3), round(p.y, 3)],
             "angle_deg": round(math.degrees(math.atan2(c.y - p.y, c.x - p.x)), 1)} for i, p in enumerate(chosen)]


BUILDER = r'''
set_display_units("mm")
H_FULL, H_CUT = 2700, 1200
MAT = {}
for name, rgba in [("Wall", (236, 235, 230, 255)), ("Carpet", (72, 77, 84, 255)), ("Deck", (150, 126, 100, 255)),
                   ("Oak", (196, 164, 122, 255)), ("Fabric", (92, 98, 108, 255)), ("Dark", (48, 50, 54, 255)),
                   ("White", (240, 240, 238, 255)), ("Counter", (205, 203, 198, 255)), ("Walnut", (110, 74, 48, 255)),
                   ("Glass", (190, 220, 232, 70))]:
    MAT[name] = get_or_create_material(name, rgba[0], rgba[1], rgba[2], rgba[3])
LAYERS = {}
for name in ["Walls_full", "Walls_cut", "Ceiling"]:
    layer = Layer()
    layer.set_name(name)
    LAYERS[name] = layer
model.add_layers(list(LAYERS.values()))
ROOT = model.get_entities()


def group(name, mat=None, layer=None, parent=None):
    g = Group()
    (parent or ROOT).add_group(g)
    g.set_name(name)
    if mat is not None:
        g.set_material(mat)
    if layer is not None:
        g.set_layer(LAYERS[layer])
    return g


def extrude_into(g, pts, height):
    geom = make_extruded_polygon([(mm(x), mm(y)) for x, y in pts], mm(height))
    g.get_entities().fill(geom, weld_vertices=True)


def slab(name, rings, z0, thick, mat, layer=None):
    g = group(name, MAT[mat], layer)
    for pts in rings:
        extrude_into(g, pts, thick)
    g.set_transform(translation(0, 0, mm(z0)))
    return g


def box(parent, name, x0, y0, x1, y1, z0, z1, mat):
    return place_box(name, mm(x0), mm(y0), mm(z0), mm(x1 - x0), mm(y1 - y0), mm(z1 - z0), MAT[mat], parent.get_entities())


def back_strip(x0, y0, x1, y1, fx, fy, t):
    if fx > 0:
        return (x0, y0, x0 + t, y1)
    if fx < 0:
        return (x1 - t, y0, x1, y1)
    if fy > 0:
        return (x0, y0, x1, y0 + t)
    return (x0, y1 - t, x1, y1)


slab("Floor", D["floors"], -200, 200, "Carpet")
if D["decks"]:
    slab("Terrace_Deck", D["decks"], -260, 200, "Deck")
slab("Ceiling", D["floors"], H_FULL, 100, "White", "Ceiling")
for layer, height in (("Walls_full", H_FULL), ("Walls_cut", H_CUT)):
    slab("Walls " + layer, D["walls"], 0, height, "Wall", layer)
    gl = group("Glazing " + layer, MAT["Glass"], layer)
    for x0, y0, x1, y1 in D["glass"]:
        if x1 - x0 < 5:
            box(gl, "Pane", x0, y0, x0 + 30, y1, 0, height, "Glass")
        else:
            box(gl, "Pane", x0, y0, x1, y0 + 30, 0, height, "Glass")
    pt = group("Partitions " + layer, None, layer)
    for kind, x0, y0, x1, y1 in D["parts"]:
        t = 15 if kind == "GW" else 50
        mat = "Glass" if kind == "GW" else "White"
        if x1 - x0 < 5:
            box(pt, "Partition " + kind, x0 - t, y0, x0 + t, y1, 0, height, mat)
        else:
            box(pt, "Partition " + kind, x0, y0 - t, x1, y0 + t, 0, height, mat)

count = {}
for kind, x0, y0, x1, y1, fx, fy in D["pieces"]:
    count[kind] = count.get(kind, 0) + 1
    g = group(kind.capitalize() + " " + str(count[kind]))
    if kind == "desk":
        box(g, "Top", x0, y0, x1, y1, 710, 740, "Oak")
        if x1 - x0 >= y1 - y0:
            box(g, "End", x0 + 40, y0 + 60, x0 + 70, y1 - 60, 0, 710, "Dark")
            box(g, "End", x1 - 70, y0 + 60, x1 - 40, y1 - 60, 0, 710, "Dark")
        else:
            box(g, "End", x0 + 60, y0 + 40, x1 - 60, y0 + 70, 0, 710, "Dark")
            box(g, "End", x0 + 60, y1 - 70, x1 - 60, y1 - 40, 0, 710, "Dark")
    elif kind == "table":
        box(g, "Top", x0, y0, x1, y1, 715, 745, "Walnut")
        for lx, ly in ((x0 + 80, y0 + 80), (x1 - 130, y0 + 80), (x0 + 80, y1 - 130), (x1 - 130, y1 - 130)):
            box(g, "Leg", lx, ly, lx + 50, ly + 50, 0, 715, "Dark")
    elif kind == "chair":
        box(g, "Seat", x0 + 30, y0 + 30, x1 - 30, y1 - 30, 400, 460, "Fabric")
        cx, cy = (x0 + x1) // 2, (y0 + y1) // 2
        box(g, "Post", cx - 30, cy - 30, cx + 30, cy + 30, 0, 400, "Dark")
        b = back_strip(x0 + 30, y0 + 30, x1 - 30, y1 - 30, fx, fy, 50)
        box(g, "Back", b[0], b[1], b[2], b[3], 460, 880, "Fabric")
    elif kind == "armchair":
        box(g, "Seat", x0, y0, x1, y1, 150, 420, "Fabric")
        b = back_strip(x0, y0, x1, y1, fx, fy, 140)
        box(g, "Back", b[0], b[1], b[2], b[3], 420, 780, "Fabric")
    elif kind == "round_table":
        cx, cy, r = (x0 + x1) / 2, (y0 + y1) / 2, (x1 - x0) / 2
        top = group("Top", MAT["Walnut"], None, g.get_entities())
        extrude_into(top, [(cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a))) for a in range(0, 360, 30)], 30)
        top.set_transform(translation(0, 0, mm(420)))
        box(g, "Post", cx - 30, cy - 30, cx + 30, cy + 30, 0, 420, "Dark")
    elif kind == "counter":
        box(g, "Base", x0, y0, x1, y1, 0, 870, "Dark")
        box(g, "Top", x0 - 15, y0 - 15, x1 + 15, y1 + 15, 870, 900, "Counter")
    else:
        heights = {"tall": 2200, "shelf": 2000, "booth": 2200, "pedestal": 600}
        box(g, "Body", x0, y0, x1, y1, 0, heights.get(kind, 900), "Dark" if kind == "tall" else "White")

# Scenes: each lists the layers it hides.
def camera(eye, target, up, fov):
    cam = Camera()
    cam.set_orientation(SUPoint3D(mm(eye[0]), mm(eye[1]), mm(eye[2])), SUPoint3D(mm(target[0]), mm(target[1]), mm(target[2])),
                        SUVector3D(up[0], up[1], up[2]))
    cam.enable_perspective()
    cam.set_perspective_frustum_fov(fov)
    return cam


cx, cy = D["centre"]
ex, ey = D["extent"]
doll = ((cx - 9500, cy - 15000, 17000), (cx, cy, 0), (0, 0, 1), 35.0)
defs = [("Dollhouse", doll, ["Walls_full", "Ceiling"]),
        ("Plan", ((ex / 2, ey / 2, 52000), (ex / 2, ey / 2, 0), (0, 1, 0), 30.0), ["Walls_full", "Ceiling"])]
for name, x, y, angle in D["views"]:
    a = math.radians(angle)
    defs.append((name, ((x, y, 1600), (x + 5000 * math.cos(a), y + 5000 * math.sin(a), 1450), (0, 0, 1), 60.0), ["Walls_cut"]))
scenes = []
for name, _, _ in defs:
    s = Scene()
    s.set_name(name)
    scenes.append(s)
model.add_scenes(scenes)
for s, (name, cam, hidden) in zip(scenes, defs):
    s.set_use_camera(True)
    s.set_camera(camera(cam[0], cam[1], cam[2], cam[3]))
    s.set_use_hidden_layers(True)
    for layer in hidden:
        s.add_layer(LAYERS[layer])
model.set_active_scene(scenes[0])
LAYERS["Walls_full"].set_visibility(False)      # the file opens as the dollhouse
LAYERS["Ceiling"].set_visibility(False)
model.set_camera(camera(doll[0], doll[1], doll[2], doll[3]))
apply_preset(model, style_preset("INTERIOR_ROOM"))
check = []
for s in model.get_scenes():
    c = s.get_camera()
    check.append({"scene": s.get_name(), "perspective": c.is_perspective(), "hidden_layers": s.get_num_layers()})
result = {"scenes": check, "pieces": count, "walls": len(D["walls"]), "glass": len(D["glass"]), "partitions": len(D["parts"])}
'''


def script(fm: dict, ctx: Context, views: list | None = None) -> str:
    return "D = " + json.dumps(data(fm, ctx, views), separators=(",", ":")) + "\n" + BUILDER
