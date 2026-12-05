"""Layout engine: a brief (planner.brief/1) plus a floor model -> a checked layout.

Placement is by calculation from wall faces, door swings and stated
clearances. The engine tries candidate positions in a fixed order and keeps
the first that satisfies every rule, so the same brief always gives the same
layout. If something cannot be placed it says what and why; it never returns
a layout that breaks a rule.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field

from shapely.geometry import LineString, Point, Polygon, box
from dataclasses import replace
from shapely.affinity import translate
from shapely.ops import unary_union
from shapely.prepared import prep

from . import model

ROOT = model.ROOT
RULES = json.loads((ROOT / "rules" / "furniture.json").read_text())
CL = RULES["clearance"]
SCHEMA = "planner.layout/1"
STEP = 0.05
FACADE_DEPTH_M = 0.35   # furniture stays this far inside the outer face where the facade is glass


class CannotPlace(Exception):
    pass


# ---------------------------------------------------------------- geometry

@dataclass
class Frame:
    """Local (u, v) axes placed in the drawing frame."""
    o: tuple
    ux: tuple
    uy: tuple

    def pt(self, u, v):
        return (self.o[0] + u * self.ux[0] + v * self.uy[0], self.o[1] + u * self.ux[1] + v * self.uy[1])

    def vec(self, u, v):
        return (u * self.ux[0] + v * self.uy[0], u * self.ux[1] + v * self.uy[1])

    def rect(self, u0, v0, u1, v1):
        return Polygon([self.pt(u0, v0), self.pt(u1, v0), self.pt(u1, v1), self.pt(u0, v1)])


@dataclass
class Piece:
    kind: str
    poly: Polygon
    zone: str
    solid: bool = True
    facing: tuple | None = None    # unit vector the sitter looks along
    target: Polygon | None = None  # the desk or table the sitter should face
    seat: bool = False
    clear: Polygon | None = None   # floor that must stay free of other solids
    workstation: bool = False


@dataclass
class Partition:
    a: tuple
    b: tuple
    wall: str
    zone: str
    existing: bool = False

    @property
    def poly(self):
        return LineString([self.a, self.b]).buffer(CL["partition"] / 2, cap_style=2)


@dataclass
class Door:
    a: tuple
    b: tuple
    kind: str
    zone: str
    swing: Polygon | None = None


@dataclass
class Room:
    zone: str
    code: str
    rect: Polygon
    label: str = ""
    min_m2: float | None = None
    existing: str = ""             # id of a room that already stands
    shell: Polygon | None = None   # an existing room out to its wall centre lines
    area_m2: float | None = None   # area as on the owner's plans, for an existing room

    @property
    def area(self):
        return self.area_m2 if self.area_m2 is not None else self.rect.area


@dataclass
class Context:
    unit: Polygon
    free: Polygon                 # floor not occupied by structure
    band: Polygon                 # strip along the unit perimeter (facade, core walls)
    swings: list
    entries: list
    core: Polygon | None = None
    shell: Polygon | None = None        # floor inside the walls, ignoring columns
    mullions: object = None             # window posts a new wall may land on
    landing: object = None              # walls and pillars thick enough to take a partition end
    pieces: list = field(default_factory=list)
    approaches: list = field(default_factory=list)   # floor in front of new doors
    annex: list = field(default_factory=list)        # floor in front of a door that opens into another room
    aisles: list = field(default_factory=list)       # floor kept clear at the ends of desk blocks
    partitions: list = field(default_factory=list)
    doors: list = field(default_factory=list)
    rooms: list = field(default_factory=list)
    notes: list = field(default_factory=list)
    edge_cache: dict = field(default_factory=dict)
    reserved: Polygon | None = None      # floor kept in one piece for the open office
    released: bool = False
    floor_cache: dict = field(default_factory=dict)

    def open_floor(self):
        key = (len(self.rooms), self.reserved is not None and not self.released)
        if self.floor_cache.get("rooms") != key:
            self.floor_cache["rooms"] = key
            self._build_open()
        return self.floor_cache["open"]

    def _build_open(self):
        if True:
            taken = [(r.shell.buffer(CL["partition"] / 2, join_style=2) if r.shell is not None
                      else r.rect.buffer(CL["partition"], join_style=2)) for r in self.rooms]
            if self.reserved is not None and not self.released:
                taken.append(self.reserved)
            self.floor_cache["open"] = self.free.difference(unary_union(taken)) if taken else self.free


def sector(cx, cy, r, a0, a1):
    if a1 < a0:
        a1 += 360
    n = max(4, int((a1 - a0) / 6))
    arc = [(cx + r * math.cos(math.radians(a0 + (a1 - a0) * i / n)),
            cy + r * math.sin(math.radians(a0 + (a1 - a0) * i / n))) for i in range(n + 1)]
    return Polygon([(cx, cy)] + arc)


def chair(frame, u, v, look, size, zone, target=None, clear=None, workstation=False):
    """A chair centred at local (u, v); look is the local direction the sitter faces."""
    h = size / 2
    return Piece("chair", frame.rect(u - h, v - h, u + h, v + h), zone, solid=False, seat=True,
                 facing=frame.vec(*look), target=target, clear=clear, workstation=workstation)


def context(floor_model: dict, unit_id: str) -> Context:
    u = next(x for x in floor_model["units"] if x["id"] == unit_id)
    unit = Polygon(u["polygon"]["outer"])
    structure = unary_union([Polygon(w["outer"], w["holes"]) for w in floor_model["walls"]]
                            + [Polygon(c["polygon"]["outer"]) for c in floor_model["columns"]])
    fp = Polygon(floor_model["footprint"]["outer"])
    # Glazing has no wall hatch, so keep furniture off the facade by its depth.
    facade = fp.exterior.buffer(FACADE_DEPTH_M, cap_style=2, join_style=2)
    free = unit.difference(structure.buffer(0.001)).difference(facade).simplify(0.01)
    free = max(getattr(free, "geoms", [free]), key=lambda g: g.area)
    walls_only = unary_union([Polygon(w["outer"], w["holes"]) for w in floor_model["walls"]])
    shell = unit.difference(walls_only.buffer(0.001)).difference(facade).simplify(0.01)   # columns may stand inside a room
    shell = max(getattr(shell, "geoms", [shell]), key=lambda g: g.area)
    edge = fp.exterior
    mullions = [LineString([a, b]) for a, b in floor_model["windows"]
                if 0.03 < math.dist(a, b) < 0.5 and edge.distance(Point(a)) < 0.6]
    core = Polygon(floor_model["core"]["polygon"]) if floor_model.get("core") else None
    swings, entries = [], []
    for cx, cy, r, a0, a1 in floor_model["door_swings"]:
        if not 0.5 <= r <= 1.3 or unit.exterior.distance(Point(cx, cy)) > 0.6:
            continue
        whole = sector(cx, cy, r, a0, a1)
        s = whole.intersection(unit)
        if s.area >= 0.05:
            swings.append(s)
        # An entrance is a door between the unit and the shared core. Without a
        # core outline, fall back to "a door that is not in the facade".
        shared = core.distance(Point(cx, cy)) < 0.3 if core is not None else fp.exterior.distance(Point(cx, cy)) > 1.0
        if shared:
            entries.append(s.centroid if s.area >= 0.05 else Point(cx, cy))
    entries += [Point(e["at"]) for e in u.get("entrances", [])]      # named in the building config
    return Context(unit=unit, free=free, band=unit.difference(unit.buffer(-0.5, join_style=2)),
                   swings=swings, entries=entries, core=core, shell=shell,
                   mullions=unary_union(mullions) if mullions else None,
                   landing=unary_union([g for g in (Polygon(w["outer"], w["holes"]) for w in floor_model["walls"])
                                        if not g.buffer(-0.025).is_empty]               # a sill line drawn as hatch is not a wall
                                       + [Polygon(c["polygon"]["outer"]) for c in floor_model["columns"]]))


def edge_kinds(ctx: Context, a, b, outward):
    """Classify what lies just outside a room edge, sampled every 5 cm."""
    n = max(2, int(math.dist(a, b) / STEP))
    out = []
    for i in range(n):
        t = (i + 0.5) / n
        x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
        near = Point(x + outward[0] * 0.15, y + outward[1] * 0.15)
        far = Point(x + outward[0] * 0.45, y + outward[1] * 0.45)   # past a wall's thickness
        if not ctx.free.contains(near):
            out.append("solid")
        elif not ctx.unit.contains(far):
            out.append("facade")
        elif not ctx.free.contains(LineString([(near.x, near.y), (far.x, far.y)])) or \
                any(r.shell is not None and r.shell.contains(far) for r in ctx.rooms):
            out.append("solid")          # an existing wall (or its doorway) stands within 45 cm: no second wall in front of it
        else:
            out.append("open")
    return out


def largest_rect(region) -> tuple | None:
    """Largest axis-aligned rectangle inside a region (exhaustive over its own coordinates)."""
    polys = [g for g in getattr(region, "geoms", [region]) if g.geom_type == "Polygon" and g.area > 1]
    best = None
    for poly in polys:
        poly = poly.simplify(0.02)
        rings = [poly.exterior] + list(poly.interiors)
        xs = sorted({round(x, 3) for r in rings for x, _ in r.coords})
        ys = sorted({round(y, 3) for r in rings for _, y in r.coords})
        inner = prep(poly.buffer(0.005))
        cands = sorted((((x1 - x0) * (y1 - y0), x0, y0, x1, y1)
                        for i, x0 in enumerate(xs) for x1 in xs[i + 1:]
                        for j, y0 in enumerate(ys) for y1 in ys[j + 1:]), reverse=True)
        for area, x0, y0, x1, y1 in cands:
            if best and area <= best[0]:
                break
            if inner.covers(box(x0, y0, x1, y1)):
                best = (area, x0, y0, x1, y1)
                break
    return best[1:] if best else None


# ------------------------------------------------------------------ fitting

def conflicts(ctx: Context, new: list, floor) -> str | None:
    """Why these pieces cannot go here, or None if they can."""
    def hit(a, b):
        ax0, ay0, ax1, ay1 = a.bounds
        bx0, by0, bx1, by1 = b.bounds
        return ax0 < bx1 and bx0 < ax1 and ay0 < by1 and by0 < ay1 and a.intersection(b).area > 1e-4

    key = id(floor)
    if ctx.floor_cache.get("key") != key:
        ctx.floor_cache.update(key=key, prep=prep(floor.buffer(0.01)), keep=floor)
    inside = ctx.floor_cache["prep"]
    old_bodies = [p.poly for p in ctx.pieces]
    old_solids = [p.poly for p in ctx.pieces if p.solid]
    old_clear = [p.clear for p in ctx.pieces if p.clear is not None]
    for p in new:
        if not inside.covers(p.poly):
            return "outside the free floor"
        if any(hit(p.poly, s) for s in ctx.swings + [d.swing for d in ctx.doors if d.swing]):
            return "inside a door swing"
        if any(hit(p.poly, s) for s in ctx.approaches + ctx.annex):
            return "in front of a door"
        if p.solid and any(hit(p.poly, s) for s in ctx.aisles):
            return "in an aisle"
        if any(hit(p.poly, o) for o in old_bodies):
            return "overlaps another piece"
        if p.solid and any(hit(p.poly, c) for c in old_clear):
            return "takes another piece's clearance"
        if p.clear is not None:
            if not inside.covers(p.clear):
                return "clearance reaches outside the free floor"
            if any(hit(p.clear, o) for o in old_solids):
                return "clearance is blocked"
    return None


# ------------------------------------------------------------------- rooms

def room_frames(x0, y0, x1, y1):
    """The eight ways to lay local axes over a rectangle; W is along u, D along v."""
    w, d = x1 - x0, y1 - y0
    return [
        (Frame((x0, y0), (1, 0), (0, 1)), w, d), (Frame((x1, y0), (-1, 0), (0, 1)), w, d),
        (Frame((x0, y1), (1, 0), (0, -1)), w, d), (Frame((x1, y1), (-1, 0), (0, -1)), w, d),
        (Frame((x0, y0), (0, 1), (1, 0)), d, w), (Frame((x0, y1), (0, -1), (1, 0)), d, w),
        (Frame((x1, y0), (0, 1), (-1, 0)), d, w), (Frame((x1, y1), (0, -1), (-1, 0)), d, w),
    ]


def room_edges(ctx, f: Frame, W, D):
    """Edge name -> (a, b, share solid, share open) in the frame's own terms."""
    spec = {"u0": ((0, 0), (0, D), (-1, 0)), "u1": ((W, 0), (W, D), (1, 0)),
            "v0": ((0, 0), (W, 0), (0, -1)), "v1": ((0, D), (W, D), (0, 1))}
    out = {}
    for name, (a, b, n) in spec.items():
        A, B = f.pt(*a), f.pt(*b)
        ck = (round(A[0], 3), round(A[1], 3), round(B[0], 3), round(B[1], 3))
        if ck not in ctx.edge_cache:
            ctx.edge_cache[ck] = edge_kinds(ctx, A, B, f.vec(*n))
        kinds = ctx.edge_cache[ck]
        out[name] = (A, B, kinds, kinds.count("solid") / len(kinds), kinds.count("open") / len(kinds))
    return out


def build_partitions(edges, wall_for, zone, door_edge=None, door_span=None, door_kind=None, frame=None, inward=None):
    parts, doors = [], []
    t = CL["partition"] / 2
    for name, (A, B, kinds, _, _) in edges.items():
        length = math.dist(A, B)
        ux, uy = (B[0] - A[0]) / length, (B[1] - A[1]) / length
        n = len(kinds)
        runs, start = [], None
        for i, k in enumerate(kinds + ["end"]):
            if k == "open" and start is None:
                start = i
            elif k != "open" and start is not None:
                runs.append((start * length / n, i * length / n))
                start = None
        if name == door_edge:
            d0, d1 = door_span
            cut = []
            for r0, r1 in runs:
                if d0 > r0 + 0.05:
                    cut.append((r0, min(r1, d0)))
                if d1 < r1 - 0.05:
                    cut.append((max(r0, d1), r1))
            runs = [r for r in cut if r[1] - r[0] > 0.05]
        # Partitions sit just outside the room edge and overlap at corners.
        ox, oy = wall_for["normals"][name]
        door = door_span if name == door_edge else (-1, -1)
        for r0, r1 in runs:
            e0 = 0 if abs(r0 - door[1]) < 0.06 else 2 * t     # run on into the wall or corner it meets
            e1 = 0 if abs(r1 - door[0]) < 0.06 else 2 * t
            a = (A[0] + ux * (r0 - e0) + ox * t, A[1] + uy * (r0 - e0) + oy * t)
            b = (A[0] + ux * (r1 + e1) + ox * t, A[1] + uy * (r1 + e1) + oy * t)
            parts.append(Partition(a, b, wall_for.get(name, "PW"), zone))
        if name == door_edge:
            d0, d1 = door_span
            a = (A[0] + ux * d0 + ox * t, A[1] + uy * d0 + oy * t)
            b = (A[0] + ux * d1 + ox * t, A[1] + uy * d1 + oy * t)
            swing = None
            if door_kind != "SD":
                w = d1 - d0
                hinge, tip = (A[0] + ux * d1, A[1] + uy * d1), (A[0] + ux * d0, A[1] + uy * d0)
                arc = [hinge] + [(hinge[0] + (tip[0] - hinge[0]) * math.cos(th) + inward[0] * w * math.sin(th),
                                  hinge[1] + (tip[1] - hinge[1]) * math.cos(th) + inward[1] * w * math.sin(th))
                                 for th in [math.pi / 2 * i / 10 for i in range(11)]]
                swing = Polygon(arc)
            doors.append(Door(a, b, door_kind, zone, swing))
    return parts, doors


def normals(f: Frame):
    return {"u0": f.vec(-1, 0), "u1": f.vec(1, 0), "v0": f.vec(0, -1), "v1": f.vec(0, 1)}


def side_chairs(f, zone, u0, u1, v_table0, v_table1, per_side, heads, target):
    s, out = RULES["side_chair"], []
    for i in range(per_side):
        u = u0 + (u1 - u0) * (i + 0.5) / per_side
        out.append(chair(f, u, v_table0 - 0.33, (0, 1), s, zone, target))
        out.append(chair(f, u, v_table1 + 0.33, (0, -1), s, zone, target))
    vm = (v_table0 + v_table1) / 2
    if heads >= 1:
        out.append(chair(f, u1 + 0.33, vm, (-1, 0), s, zone, target))
    if heads >= 2:
        out.append(chair(f, u0 - 0.33, vm, (1, 0), s, zone, target))
    return out


def mod_of2(f, W, D, zone, e, enc):
    """Manager office: desk with its back to the u=W wall, meeting table along the v=D wall, door in the u=0 wall."""
    dv0, dv1 = D - 4.6, D - 2.8                      # 0.6 chairs, 0.7 table, 0.6 chairs, 0.9 passage, 1.8 desk
    desk = f.rect(W - 1.8, dv0, W - 1.0, dv1)
    dc = desk
    pieces = [Piece("desk", desk, zone),
              chair(f, W - 0.5, (dv0 + dv1) / 2, (-1, 0), RULES["task_chair"], zone, dc,
                    clear=f.rect(W - 1.0, dv0, W, dv1)),
              chair(f, W - 2.25, dv0 + 0.45, (1, 0), RULES["side_chair"], zone, dc),
              chair(f, W - 2.25, dv1 - 0.45, (1, 0), RULES["side_chair"], zone, dc)]
    t0, t1 = W - 2.8, W - 0.6
    table = f.rect(t0, D - 1.3, t1, D - 0.6)
    pieces.append(Piece("table", table, zone))
    pieces += side_chairs(f, zone, t0, t1, D - 1.3, D - 0.6, 3, 1, table)
    if dv0 >= 0.66:
        pieces.append(Piece("pedestal", f.rect(W - 0.58, 0.02, W - 0.02, 0.62), zone))
    width = RULES["door"][enc["door"]]
    d0 = max(0.1, D - 2.8 - width - 0.2)             # in front of the desk, clear of the meeting chairs
    if _door(e, enc, "u0", d0, d0 + width) is None:
        return None
    score = 2 * e["u1"][3] + e["v1"][4] + e["v1"][3] + 2 * max(_facade(e).values())
    return pieces, ("u0", (d0, d0 + width)), {"u0": enc["wall"], "u1": enc["wall"], "v0": enc["wall"], "v1": enc["wall"]}, score


def mod_of1(f, W, D, zone, e, enc):
    if e["u0"][4] < 0.5:
        return None
    dc = f.rect(W - 1.8, D / 2 - 0.8, W - 1.0, D / 2 + 0.8)
    pieces = [Piece("desk", dc, zone),
              chair(f, W - 0.5, D / 2, (-1, 0), RULES["task_chair"], zone, dc,
                    clear=f.rect(W - 1.0, D / 2 - 0.8, W, D / 2 + 0.8)),
              chair(f, W - 2.25, D / 2 - 0.4, (1, 0), RULES["side_chair"], zone, dc),
              chair(f, W - 2.25, D / 2 + 0.4, (1, 0), RULES["side_chair"], zone, dc)]
    width = RULES["door"][enc["door"]]
    return pieces, ("u0", (0.15, 0.15 + width)), {k: enc["wall"] for k in ("u0", "u1", "v0", "v1")}, 2 * e["u1"][3]


def mod_meeting(code):
    spec = RULES["rooms"][code]

    def build(f, W, D, zone, e, enc):
        if e["u0"][4] < 0.5:
            return None
        tl, td = spec["table"]
        t0, v0 = (W - td) / 2, (D - tl) / 2          # table runs along v
        g = Frame(f.pt(0, 0), f.uy, f.ux)             # swap axes so side_chairs can be reused
        table = g.rect(v0, t0, v0 + tl, t0 + td)
        pieces = [Piece("table", table, zone)]
        pieces += side_chairs(g, zone, v0, v0 + tl, t0, t0 + td, spec["side"], spec["heads"], table)
        width = RULES["door"][enc["door"]]
        return pieces, ("u0", (0.15, 0.15 + width)), {k: enc["wall"] for k in ("u0", "u1", "v0", "v1")}, e["u1"][3] + e["v0"][3] + e["v1"][3]
    return build


def mod_kitchen(seats):
    k = RULES["rooms"]["K"]
    per_side = max(1, math.ceil((seats - 2) / 2)) if seats > 2 else 1
    heads = min(2, max(0, seats - 2 * per_side))
    length = per_side * k["seat_pitch"] + 0.05

    def build(f, W, D, zone, e, enc, var=0):
        """Glass front at v=0 with a sliding door, counter run along the u=W wall, tall units at the back."""
        if e["v0"][4] < 0.5 or e["u1"][3] < 0.6:
            return None
        shift = (0.1, 0.0, -0.1, 0.2, -0.2)[var]     # the table may move this far to clear a door swing
        c = k["counter"]
        pieces = [Piece("counter", f.rect(W - c, 0.05, W, D - k["tall_run"]), zone),
                  Piece("tall", f.rect(W - c, D - k["tall_run"], W, D), zone)]
        t1 = W - c - 1.0 - (0.6 if heads >= 1 else 0)       # 1.0 m between the head chair and the counter
        t0 = t1 - length
        if t0 < (0.7 if heads >= 2 else 0.2):
            return None
        vm = D / 2 + shift
        table = f.rect(t0, vm - k["table_depth"] / 2, t1, vm + k["table_depth"] / 2)
        pieces.append(Piece("table", table, zone))
        pieces += side_chairs(f, zone, t0, t1, vm - k["table_depth"] / 2, vm + k["table_depth"] / 2, per_side, heads, table)
        width = RULES["door"][enc["door"]]
        mid = (W - c) / 2
        walls = {"v0": enc["wall"], "u0": "PW", "u1": "PW", "v1": "PW"}   # only the front follows the brief
        return pieces, ("v0", (mid - width / 2, mid + width / 2)), walls, 2 * e["u1"][3] + 2 * e["v1"][3] + e["u0"][3] - 0.01 * var

    build.variants = 5
    width_pref = k["counter"] + 1.0 + (0.6 if heads >= 1 else 0) + length + (0.6 if heads >= 2 else 0) + 0.7
    return build, (width_pref, k["depth_pref"]), (width_pref - 0.4, k["depth_min"])


def mod_store(f, W, D, zone, e, enc):
    if e["u0"][4] < 0.5:
        return None
    width = RULES["door"]["HD"]
    return [Piece("shelf", f.rect(W - 0.4, 0.05, W, D - 0.05), zone)], ("u0", (0.15, 0.15 + width)), \
        {k: "PW" for k in ("u0", "u1", "v0", "v1")}, e["u1"][3] + e["v0"][3] + e["v1"][3]


SIDES = {"W": ((0, 0), (0, 1), (-1, 0)), "E": ((1, 0), (1, 1), (1, 0)), "S": ((0, 0), (1, 0), (0, -1)), "N": ((0, 1), (1, 1), (0, 1))}


def add_existing_rooms(ctx: Context, unit_model: dict):
    """Register the rooms that already stand. Their walls are kept: the engine never removes one."""
    extra = [LineString(w).buffer(0.15, cap_style=2) for w in (unit_model.get("existing_walls") or {}).get("walls", [])]
    for w in (unit_model.get("existing_walls") or {}).get("walls", []):
        ctx.partitions.append(Partition(tuple(w[0]), tuple(w[1]), "AW", "EX-wall", existing=True))
    if extra:
        ctx.free = max(getattr(ctx.free.difference(unary_union(extra)), "geoms", [ctx.free.difference(unary_union(extra))]), key=lambda g: g.area)
        ctx.shell = max(getattr(ctx.shell.difference(unary_union(extra)), "geoms", [ctx.shell.difference(unary_union(extra))]), key=lambda g: g.area)
    cfg = unit_model.get("existing_rooms")
    if not cfg:
        return
    made = []
    for r in cfg["rooms"]:
        x0, y0, x1, y1 = r["rect"]
        shell = box(x0, y0, x1, y1)
        door = r.get("door")
        for side, (pa, pb, n) in SIDES.items():
            a = (x0 + (x1 - x0) * pa[0], y0 + (y1 - y0) * pa[1])
            b = (x0 + (x1 - x0) * pb[0], y0 + (y1 - y0) * pb[1])
            line = LineString([a, b])
            keep = line.intersection(ctx.free)                       # the building's own walls and columns are not partitions
            if door and door["side"] == side:
                along = 1 if side in ("W", "E") else 0
                da = (a[0], door["from"]) if along else (door["from"], a[1])
                db = (a[0], door["to"]) if along else (door["to"], a[1])
                keep = keep.difference(LineString([da, db]).buffer(0.01))
                w = door["to"] - door["from"]
                inward = (-n[0], -n[1])
                ux, uy = (db[0] - da[0]) / w, (db[1] - da[1]) / w
                arc = [db] + [(db[0] - ux * w * math.cos(t) + inward[0] * w * math.sin(t), db[1] - uy * w * math.cos(t) + inward[1] * w * math.sin(t))
                              for t in [math.pi / 2 * i / 10 for i in range(11)]]
                ctx.doors.append(Door(da, db, "HD", f"EX-{r['id']}", Polygon(arc)))
                ctx.approaches.append(Polygon([da, db, (db[0] + n[0], db[1] + n[1]), (da[0] + n[0], da[1] + n[1])]))
            for seg in getattr(keep, "geoms", [keep]):
                if seg.geom_type == "LineString" and seg.length > 0.15:
                    part = Partition(seg.coords[0], seg.coords[-1], "PW", f"EX-{r['id']}", existing=True)
                    ctx.partitions.append(part)
                    made.append(part.poly)
    if made:
        ctx.free = ctx.free.difference(unary_union(made))
        ctx.free = max(getattr(ctx.free, "geoms", [ctx.free]), key=lambda g: g.area)
        ctx.shell = ctx.shell.difference(unary_union(made))
        ctx.shell = max(getattr(ctx.shell, "geoms", [ctx.shell]), key=lambda g: g.area)
    for r in cfg["rooms"]:
        x0, y0, x1, y1 = r["rect"]
        shell = box(x0, y0, x1, y1)
        clear = largest_rect(ctx.free.intersection(box(x0 + 0.05, y0 + 0.05, x1 - 0.05, y1 - 0.05)))
        if clear is None:
            raise CannotPlace(f"existing room {r['id']} has no clear floor in the model")
        ctx.rooms.append(Room(f"EX-{r['id']}", "EXIST", box(*clear), "Existing room", None, r["id"], shell, round(shell.intersection(ctx.unit).area, 2)))


def furnish_existing(ctx: Context, room: Room, zone: dict, builder, enc) -> bool:
    """Fit a requested room into one that already stands, using its own door. No new walls."""
    X0, Y0, X1, Y1 = room.rect.bounds
    own = [d.swing for d in ctx.doors if d.zone == room.zone and d.swing is not None]
    best = None
    for f, W, D in room_frames(X0, Y0, X1, Y1):
        edges = {n: (None, None, ["open"], 0.5, 1.0) for n in ("u0", "u1", "v0", "v1")}
        for var in range(getattr(builder, "variants", 1)):
            built = builder(f, W, D, zone["key"], edges, enc, var) if var else builder(f, W, D, zone["key"], edges, enc)
            if not built:
                continue
            pieces, _, _, score = built
            trial = Context(ctx.unit, room.rect, ctx.band, own, [], None, None, None, None, [])
            if conflicts(trial, pieces, room.rect):
                continue
            if best is None or score > best[0]:
                best = (score, pieces)
    if best is None:
        return False
    ctx.pieces += best[1]
    room.zone, room.label, room.min_m2 = zone["key"], zone.get("label", ""), zone.get("min_m2")
    for d in ctx.doors:                                              # the door now belongs to the furnished room
        if d.zone == f"EX-{room.existing}":
            d.zone = zone["key"]
    return True


def reserve_open_office(ctx: Context, zone: dict):
    """Keep one compact piece of floor of the asked area for the open office, with daylight, before rooms go in."""
    # Columns may stand inside an open office, so they do not break up the floor here.
    region = unary_union([Polygon(g.exterior, [h for h in g.interiors if Polygon(h).area > 2.0])
                          for g in getattr(ctx.open_floor(), "geoms", [ctx.open_floor()]) if g.geom_type == "Polygon"])
    if zone.get("rect") or zone.get("polygon"):            # sketched: take the clear floor inside the sketch
        got = region.intersection(Polygon(zone["polygon"]) if zone.get("polygon") else box(*zone["rect"]))
        got = max((g for g in getattr(got, "geoms", [got]) if g.geom_type == "Polygon"), key=lambda g: g.area, default=None)
        if got is None or got.area < zone["min_m2"] - 1e-6:
            raise CannotPlace(f"{zone['label']}: the sketched area gives {0.0 if got is None else got.area:.1f} m2 of clear floor, "
                              f"{zone['min_m2']:g} m2 asked for")
        ctx.reserved = got
        return
    rects, _ = candidate_rects(region, False, area_sizes(zone["min_m2"], 5.5))
    best = None
    for X0, Y0, X1, Y1 in rects:
        f = Frame((X0, Y0), (1, 0), (0, 1))
        e = room_edges(ctx, f, X1 - X0, Y1 - Y0)
        fac = sum(_facade(e).values())
        key = (round(fac, 2), -round(X0, 2), -round(Y0, 2))
        if best is None or key > best[0]:
            rect = box(X0, Y0, X1, Y1)
            if doors_connected(ctx, None, rect):
                best = (key, rect)
    if best is None:
        raise CannotPlace(f"{zone['label']}: no single piece of open floor of {zone['min_m2']:g} m2 is left")
    ctx.reserved = best[1]


def doors_connected(ctx: Context, extra_shell=None, extra_approach=None) -> bool:
    """Every room door, old and new, must open onto floor that a 0.9 m walkway connects to the entrance."""
    if not ctx.entries:
        return True
    shells = [(r.shell.buffer(CL["partition"] / 2, join_style=2) if r.shell is not None else r.rect.buffer(CL["partition"], join_style=2))
              for r in ctx.rooms] + ([extra_shell.buffer(CL["partition"], join_style=2)] if extra_shell is not None else [])
    walk = ctx.free.difference(unary_union(shells)).buffer(-(CL["walkway"] / 2 - 0.03))
    parts = [g for g in getattr(walk, "geoms", [walk]) if g.geom_type == "Polygon" and not g.is_empty
             and min(g.distance(e) for e in ctx.entries) < 0.8]
    if not parts:
        return False
    reach = unary_union(parts).buffer(CL["walkway"] / 2)
    return all(ap.intersects(reach) for ap in ctx.approaches + ([extra_approach] if extra_approach is not None else []))


def on_glazing(ctx: Context, end) -> bool:
    """True if a wall ending here would meet glass: not a wall, not a pillar, not a window post."""
    p = Point(end)
    if not ctx.band.contains(p):
        return False
    if ctx.landing is not None:
        if ctx.landing.distance(p) <= 0.08:
            return False
    elif not ctx.free.contains(p.buffer(0.12)):
        return False
    if ctx.mullions is None:
        return True
    for post in getattr(ctx.mullions, "geoms", [ctx.mullions]):        # in line with a window post, within reach of it
        (ax, ay), (bx, by) = post.coords[0], post.coords[-1]
        length = math.hypot(bx - ax, by - ay)
        lateral = abs((bx - ax) * (p.y - ay) - (by - ay) * (p.x - ax)) / length
        if post.distance(p) <= 0.3 and lateral <= 0.05:
            return False
    return True


def area_sizes(min_m2: float, min_side: float = 2.4):
    """Room sizes that give at least min_m2, at a few proportions, both ways round."""
    out = []
    for aspect in (1.0, 1.3, 1.6, 2.0, 2.3):
        w = max(min_side, math.ceil(math.sqrt(min_m2 / aspect) * 10) / 10)
        d = math.ceil(min_m2 / w * 10 - 1e-9) / 10
        for size in ((w, d), (d, w)):
            if size not in out:
                out.append(size)
    return out


def _facade(e):
    return {n: e[n][2].count("facade") / len(e[n][2]) for n in e}


def _door(e, enc, edge, lo, hi, at_end=False):
    """A door of the brief's type on an edge, at the start or the end of [lo, hi], where that stretch faces open floor."""
    width = RULES["door"][enc["door"]]
    if hi - lo < width:
        return None
    A, B, kinds = e[edge][0], e[edge][1], e[edge][2]
    for k in range(13):                      # slide up to 1.2 m along the wall to the first clear stretch
        d = 0.1 * k
        span = (hi - width - d, hi - d) if at_end else (lo + d, lo + d + width)
        if span[0] < lo - 1e-9 or span[1] > hi + 1e-9:
            return None
        if A is None:
            return edge, span
        n, length = len(kinds), math.dist(A, B)
        i0, i1 = max(0, int(span[0] / length * n)), min(n, int(math.ceil(span[1] / length * n)))
        part = kinds[i0:i1]
        if part and part.count("open") == len(part):
            return edge, span
    return None


def _door_variants(e, enc, var, D, W, u_lo=0.15, v_lo=0.15, v_hi=None):
    """Four places for a door: on the u0 wall or the v0 wall, at either end."""
    v_hi = W - 0.15 if v_hi is None else v_hi
    return (_door(e, enc, "u0", u_lo, D - 0.15), _door(e, enc, "v0", v_lo, v_hi),
            _door(e, enc, "u0", u_lo, D - 0.15, True), _door(e, enc, "v0", v_lo, v_hi, True))[var]


def mod_room(people=1, executive=False):
    """An office sized by area: each desk with its user's back to a wall; a single-person room gets two visitor chairs."""
    n = max(1, people)
    L, dd = RULES["desk"]["WS3" if executive else "WS2"]
    cz = CL["chair_zone"]

    def build(f, W, D, zone, e, enc, var=0):
        rows = 1 if n * L <= D - 0.2 + 1e-6 else 2
        per = math.ceil(n / rows)
        if per * L > D - 0.2 + 1e-6 or W < (2 * (cz + dd) + 0.9 if rows == 2 else cz + dd + 0.9) - 1e-6:
            return None
        v0 = (D - per * L) / 2
        if v0 < CL["walkway"]:                            # push the desks to the far end to leave a way round
            v0 = D - per * L - 0.1
            if v0 < CL["walkway"]:
                return None
        pieces = []
        for i in range(n):
            row, k = divmod(i, per)
            a, b = v0 + k * L, v0 + (k + 1) * L
            if row == 0:
                desk = f.rect(W - cz - dd, a, W - cz, b)
                seat = chair(f, W - 0.5, (a + b) / 2, (-1, 0), RULES["task_chair"], zone, desk, clear=f.rect(W - cz, a, W, b))
            else:
                desk = f.rect(cz, a, cz + dd, b)
                seat = chair(f, 0.5, (a + b) / 2, (1, 0), RULES["task_chair"], zone, desk, clear=f.rect(0, a, cz, b))
            pieces += [Piece("desk", desk, zone), seat]
        if n == 1 and W >= cz + dd + 0.45 + 0.3 + 0.9:          # visitors face the desk
            mid = v0 + L / 2                              # in line with the desk, wherever it stands
            for dv in (-0.4, 0.4):
                pieces.append(chair(f, W - cz - dd - 0.45, mid + dv, (1, 0), RULES["side_chair"], zone, pieces[0].poly))
        aisle = (cz + dd + 0.05, W - cz - dd - 0.05) if rows == 2 else (0.1, W - cz - dd - (0.75 if n == 1 else 0.05))
        if rows == 2 and var in (0, 2):
            return None
        door = _door_variants(e, enc, var, D, W, v_lo=aisle[0], v_hi=aisle[1])
        if door is None:
            return None
        fac = _facade(e)
        score = 2 * max(fac.values()) + e["u1"][3] - 0.01 * var        # a window, and a wall behind the desks
        return pieces, door, {k: enc["wall"] for k in ("u0", "u1", "v0", "v1")}, score
    build.variants = 4
    return build


def mod_meet(min_m2):
    """A meeting room sized by area: one table along the room, seats at 0.65 m."""
    def build(f, W, D, zone, e, enc, var=0):
        if W < 4.2 - 1e-6:
            return None
        per_side = min(max(2, int(min_m2 / 2.5 - 2) // 2), int((D - 3.0) / 0.65))
        if per_side < 2:
            return None
        tl, td = per_side * 0.65 + 0.1, 1.2
        t0, v0 = (W - td) / 2, (D - tl) / 2
        g = Frame(f.pt(0, 0), f.uy, f.ux)
        table = g.rect(v0, t0, v0 + tl, t0 + td)
        pieces = [Piece("table", table, zone)] + side_chairs(g, zone, v0, v0 + tl, t0, t0 + td, per_side, 2, table)
        door = _door_variants(e, enc, var, D, W)
        if door is None:
            return None
        fac = _facade(e)
        return pieces, door, {k: enc["wall"] for k in ("u0", "u1", "v0", "v1")}, 2 * max(fac.values()) - 0.01 * var
    build.variants = 4
    return build


def mod_kroom(f, W, D, zone, e, enc, var=0):
    """A small kitchen: counter and tall units along the u=W wall, a table for four, door in the v0 wall."""
    if e["u1"][3] < 0.6 or W < 0.6 + 0.9 + 2.0 - 1e-6 or D < 3.0:
        return None
    pieces = [Piece("counter", f.rect(W - 0.6, 0.05, W, D - 1.25), zone), Piece("tall", f.rect(W - 0.6, D - 1.25, W, D - 0.05), zone)]
    td, tl = 0.8, 1.6
    t0 = (W - 0.6 - 1.0 - td) / 2 + 0.05
    v0 = D - tl - 0.9
    g = Frame(f.pt(0, 0), f.uy, f.ux)
    table = g.rect(v0, t0, v0 + tl, t0 + td)
    pieces += [Piece("table", table, zone)] + side_chairs(g, zone, v0, v0 + tl, t0, t0 + td, 2, 0, table)
    door = _door(e, enc, "v0", 0.15, W - 0.75, at_end=(var == 1))
    if door is None:
        return None
    return pieces, door, {k: enc["wall"] for k in ("u0", "u1", "v0", "v1")}, 2 * e["u1"][3] - 0.01 * var


mod_kroom.variants = 2


def mod_storage(ctx):
    """Storage: shelving on two walls. Kept off the windows and close to the core."""
    def build(f, W, D, zone, e, enc, var=0):
        door = _door(e, {"door": "HD"}, "u0", 0.15, D - 0.15) if var == 0 else _door(e, {"door": "HD"}, "v0", 0.15, W - 0.6)
        if door is None:
            return None
        pieces = [Piece("shelf", f.rect(W - 0.45, 0.05, W, D - 0.05), zone)]
        if W > 2.4:
            pieces.append(Piece("shelf", f.rect(1.3, D - 0.45, W - 0.5, D), zone))
        fac = _facade(e)
        near = 1.0 if ctx.core is not None and f.rect(0, 0, W, D).distance(ctx.core) < 0.6 else 0.0
        return pieces, door, {k: "PW" for k in ("u0", "u1", "v0", "v1")}, -3 * sum(fac.values()) + near - 0.01 * var
    build.variants = 2
    return build


WC_SIZE = (3.3, 2.5)   # lobby 1.15 m with two basins; three compartments 1.1 x 1.35 m


def mod_wc(ctx):
    """Two WC cubicles and a shower behind a lobby with two basins. Indicative: drainage is not checked."""
    def build(f, W, D, zone, e, enc, var=0):
        if abs(W - WC_SIZE[0]) > 0.01 or abs(D - WC_SIZE[1]) > 0.01:
            return None
        door = _door(e, {"door": "HD"}, "u0", 0.10, 1.10)
        if door is None:
            return None
        t, lobby = 0.06, 1.15
        third = W / 3
        pieces = []
        for i in (1, 2):                                                    # walls between the compartments
            pieces.append(Piece("divider", f.rect(i * third - t / 2, lobby, i * third + t / 2, D), zone))
        for i in range(3):                                                  # compartment fronts, 0.7 m doorways
            a, b = i * third + (t / 2 if i else 0), (i + 1) * third - (t / 2 if i < 2 else 0)
            pieces.append(Piece("divider", f.rect(a + 0.78, lobby, b, lobby + t), zone))
        for i in (0, 1):
            cx = i * third + third / 2
            pieces.append(Piece("wc", f.rect(cx - 0.19, D - 0.62, cx + 0.19, D - 0.04), zone))
        pieces.append(Piece("shower", f.rect(2 * third + 0.08, lobby + 0.45, W - 0.04, D - 0.04), zone))
        for u in (W - 1.25, W - 0.60):
            pieces.append(Piece("basin", f.rect(u, 0.04, u + 0.5, 0.44), zone))
        fac = _facade(e)
        near = 2.0 if ctx.core is not None and f.rect(0, 0, W, D).distance(ctx.core) < 0.6 else 0.0
        return pieces, door, {k: "PW" for k in ("u0", "u1", "v0", "v1")}, -3 * sum(fac.values()) + near
    return build


def candidate_rects(region, sketched: bool, sizes, shrink=True):
    """Rectangles a room could occupy: tucked into each corner of the available floor."""
    polys = [g for g in getattr(region, "geoms", [region]) if g.geom_type == "Polygon" and g.area > 1]
    inside = prep(region.buffer(0.005))
    seen, out = set(), []

    def add(x0, y0, w, d):
        key = (round(x0, 2), round(y0, 2), round(w, 2), round(d, 2))
        if key not in seen and inside.covers(box(x0, y0, x0 + w, y0 + d)):
            seen.add(key)
            out.append((x0, y0, x0 + w, y0 + d))

    lir = largest_rect(region) if sketched else None
    for w0, d0 in sizes:
        if lir:
            X0, Y0, X1, Y1 = lir
            w, d = (min(w0, X1 - X0), min(d0, Y1 - Y0)) if shrink else (w0, d0)
            for cx, cy in ((X0, Y0), (X1 - w, Y0), (X0, Y1 - d), (X1 - w, Y1 - d)):
                add(cx, cy, w, d)
        for poly in polys:                                 # corners of the floor, and of rooms standing free in it
            simple = poly.simplify(0.03)
            for ring_ in [simple.exterior] + [h for h in simple.interiors if Polygon(h).area > 2.0]:
                for x, y in ring_.coords[:-1]:
                    for cx, cy in ((x, y), (x - w0, y), (x, y - d0), (x - w0, y - d0)):
                        add(cx, cy, w0, d0)
    return out, lir


def place_room(ctx: Context, zone: dict, code: str, builder, pref, minimum, enc, rank=0, sizes=None):
    region = ctx.open_floor()
    sketched = bool(zone.get("rect"))
    if sketched:
        x0, y0, x1, y1 = zone["rect"]
        region = region.intersection(box(x0 - 0.05, y0 - 0.05, x1 + 0.05, y1 + 0.05))
    if region.area < 1:
        raise CannotPlace(f"{zone['label']}: no clear floor in the sketched area")
    if sketched and sizes is not None and zone.get("min_m2"):
        # A sketched room may take the width its sketch offers and the length that gives the asked area.
        fit = largest_rect(region)
        if fit:
            w, h = math.floor((fit[2] - fit[0] - 0.03) * 10) / 10, math.floor((fit[3] - fit[1] - 0.03) * 10) / 10   # 3 cm slack
            extra = [(w, math.ceil(zone["min_m2"] / w * 10 - 1e-9) / 10), (math.ceil(zone["min_m2"] / h * 10 - 1e-9) / 10, h)]
            sizes = list(sizes) + [sz for sz in extra if sz[0] <= w + 1e-6 and sz[1] <= h + 1e-6 and sz not in sizes]
    if zone.get("exact"):                                  # the sketch is the room: walls land where it says
        x0, y0, x1, y1 = zone["rect"]
        want_rect = box(x0, y0, x1, y1)
        taken = unary_union([(r.shell if r.shell is not None else r.rect).buffer(0.04) for r in ctx.rooms]) if ctx.rooms else None
        if not ctx.shell.buffer(0.02).covers(want_rect) or (taken is not None and want_rect.intersection(taken).area > 1e-3):
            raise CannotPlace(f"{zone['label']}: the sketched room runs into a wall or another room")
        rects, lir = [(x0, y0, x1, y1)], None
    else:
        rects, lir = candidate_rects(region, sketched, sizes or (tuple(pref), tuple(pref[::-1])), shrink=sizes is None)
    found = {}                                        # one best arrangement per room position
    why = {}
    def no(reason):
        why[reason] = why.get(reason, 0) + 1
    for X0, Y0, X1, Y1 in rects:
        for f, W, D in room_frames(X0, Y0, X1, Y1):
            if W < minimum[0] - 1e-6 or D < minimum[1] - 1e-6:
                continue
            edges = room_edges(ctx, f, W, D)
            for var in range(getattr(builder, "variants", 1)):
                built = builder(f, W, D, zone["key"], edges, enc, var) if var else builder(f, W, D, zone["key"], edges, enc)
                if not built:
                    no("room too small for its furniture, or no side open for a door")
                    continue
                pieces, (door_edge, door_span), walls, score = built
                walls["normals"] = normals(f)
                out = walls["normals"][door_edge]
                want = {"N": (0, 1), "S": (0, -1), "E": (1, 0), "W": (-1, 0)}.get(zone.get("door_side"))
                if want and (round(out[0]), round(out[1])) != want:
                    no("door not on the side asked for")
                    continue
                if zone.get("door_at"):
                    A_, B_ = edges[door_edge][0], edges[door_edge][1]
                    L_ = math.dist(A_, B_)
                    mid_t = (door_span[0] + door_span[1]) / 2 / L_
                    mid = (A_[0] + (B_[0] - A_[0]) * mid_t, A_[1] + (B_[1] - A_[1]) * mid_t)
                    if math.dist(mid, zone["door_at"]) > 0.9:
                        no("door not where asked")
                        continue
                parts, doors = build_partitions(edges, walls, zone["key"], door_edge, door_span, enc["door"], f, (-out[0], -out[1]))
                rect = box(X0, Y0, X1, Y1)
                floor_in = rect.intersection(ctx.free) if zone.get("exact") else rect
                da, db = doors[0].a, doors[0].b
                approach = Polygon([da, db, (db[0] + out[0], db[1] + out[1]), (da[0] + out[0], da[1] + out[1])])
                trial = Context(ctx.unit, rect, ctx.band, ctx.swings + [x.swing for x in doors if x.swing], [], None, None, None, None, list(ctx.pieces))
                trial.annex = ctx.annex
                clash = conflicts(trial, pieces, floor_in)
                if clash and zone.get("exact"):            # a pillar stands in the room: nudge the furniture clear of it
                    for sx, sy in [(k * dx, k * dy) for k in (0.2, 0.3, 0.4) for dx, dy in ((1, 0), (-1, 0), (0, 1), (0, -1))]:
                        moved = [replace(q, poly=translate(q.poly, sx, sy),
                                         clear=translate(q.clear, sx, sy) if q.clear is not None else None,
                                         target=translate(q.target, sx, sy) if q.target is not None else None) for q in pieces]
                        if not conflicts(trial, moved, floor_in):
                            pieces, clash = moved, None
                            break
                if clash:
                    no("furniture " + clash)
                    continue
                if not ctx.free.buffer(0.01).covers(approach) or any(approach.intersection(q.poly).area > 1e-4 for q in ctx.pieces):
                    no("door does not open onto clear floor")
                    continue                                  # the door must open onto clear floor
                grown = rect.buffer(CL["partition"], join_style=2)
                if any(grown.intersection(q.poly).area > 1e-4 or (q.clear is not None and grown.intersection(q.clear).area > 1e-4)
                       for q in ctx.pieces):
                    no("overlaps furniture already placed")
                    continue                                  # a room may not swallow furniture already placed
                if any(grown.intersection(ap).area > 1e-4 for ap in ctx.approaches) or \
                        any(approach.intersection(r.rect.buffer(CL["partition"], join_style=2)).area > 1e-4 for r in ctx.rooms):
                    no("would block another room's door")
                    continue                                  # nor may rooms block each other's doors
                if any(on_glazing(ctx, e) for w in parts for e in (w.a, w.b)):
                    no("a new wall would end on glazing")
                    continue                                  # a new wall may not end on glazing
                # Closed sides score higher: a room in a corner needs fewer new walls.
                closed = sum(1 - edges[n][4] for n in edges)
                key = (round(score + closed, 3), round((X1 - X0) * (Y1 - Y0), 2))
                spot = (round(X0, 2), round(Y0, 2), round(X1, 2), round(Y1, 2))
                if spot not in found or key > found[spot][0]:
                    found[spot] = (key, pieces, parts, doors, rect, approach)
    ranked = sorted(found.items(), key=lambda kv: (-kv[1][0][0], -kv[1][0][1], kv[0]))
    if not ranked:
        offer = f"; the sketched area offers {lir[2] - lir[0]:.1f} x {lir[3] - lir[1]:.1f} m" if lir else ""
        tried = "; ".join(f"{k} ({v})" for k, v in sorted(why.items(), key=lambda kv: -kv[1])) or "no position of the asked size fits"
        raise CannotPlace(f"{zone['label']}: cannot be placed{offer}. Rejected: {tried}")
    skip, chosen = rank, None
    for _, cand in ranked:                                 # best first; skip positions that would cut a door off
        if not doors_connected(ctx, cand[4], cand[5]):
            continue
        if skip == 0:
            chosen = cand
            break
        skip -= 1
    if chosen is None:
        raise CannotPlace(f"{zone['label']}: no further position to try" if rank else
                          f"{zone['label']}: every position would leave a door without a 0.9 m route to the entrance")
    _, pieces, parts, doors, rect, approach = chosen
    ctx.approaches.append(approach)
    ctx.pieces += pieces
    ctx.partitions += parts
    ctx.doors += doors
    ctx.rooms.append(Room(zone["key"], code, rect, zone.get("label", ""), zone.get("min_m2")))
    if zone.get("bump"):
        add_bump(ctx, zone, ctx.rooms[-1], doors, approach)


def add_bump(ctx: Context, zone: dict, room: Room, old_doors: list, old_approach):
    """Grow a room by a rectangle on its south side (an L-shaped room); the door moves to the bump's south wall."""
    bx0, by0, bx1, by1 = zone["bump"]
    X0, Y0, X1, Y1 = room.rect.bounds
    if abs(by1 - Y0) > 0.02 or bx0 < X0 - 1e-6 or bx1 > X1 + 1e-6:
        raise CannotPlace(f"{zone['label']}: the extension must sit on the room's south side")
    bump = box(bx0, by0, bx1, by1)
    if not ctx.shell.buffer(0.02).covers(bump) or any(bump.intersects(r.shell if r.shell is not None else r.rect)
                                                      for r in ctx.rooms if r is not room):
        raise CannotPlace(f"{zone['label']}: the extension runs into a wall or another room")
    t = CL["partition"] / 2
    edge_y = Y0 - t
    wall = "PW"
    keep = []
    for w in ctx.partitions:                       # the room's south wall: drop the part the bump replaces
        on_edge = w.zone == zone["key"] and abs(w.a[1] - edge_y) < 0.02 and abs(w.b[1] - edge_y) < 0.02
        if not on_edge:
            keep.append(w)
            continue
        wall = w.wall
        lo, hi = sorted((w.a[0], w.b[0]))
        if lo < bx0 - 0.05:
            keep.append(Partition((lo, edge_y), (min(hi, bx0), edge_y), w.wall, w.zone))
        if hi > bx1 + 2 * t + 0.05:
            keep.append(Partition((max(lo, bx1 + 2 * t), edge_y), (hi, edge_y), w.wall, w.zone))
    ctx.partitions = keep
    for d in old_doors:
        ctx.doors.remove(d)
    ctx.approaches.remove(old_approach)
    kind = zone.get("door_kind") or ("GD" if wall == "GW" else "HD")
    width = RULES["door"][kind]
    d1 = bx1 - 0.15
    d0 = d1 - width
    sy = by0 - t
    ctx.partitions += [Partition((bx0 - t, by0 - 2 * t), (bx0 - t, Y0), wall, zone["key"]),
                       Partition((bx1 + t, by0 - 2 * t), (bx1 + t, Y0), wall, zone["key"]),
                       Partition((bx0 - 2 * t, sy), (d0, sy), wall, zone["key"]),
                       Partition((d1, sy), (bx1 + 2 * t, sy), wall, zone["key"])]
    hinge, tip = (d1, by0), (d0, by0)
    swing = Polygon([hinge] + [(hinge[0] + (tip[0] - hinge[0]) * math.cos(th), hinge[1] + width * math.sin(th))
                               for th in [math.pi / 2 * i / 10 for i in range(11)]])
    ctx.doors.append(Door((d0, sy), (d1, sy), kind, zone["key"], swing))
    ctx.approaches.append(box(d0, by0 - 1.0, d1, by0))
    room.shell = room.rect.union(bump)
    room.area_m2 = round(room.shell.area, 2)
    ctx.floor_cache.clear()


# ------------------------------------------------------- open-plan modules

def wall_faces(ctx: Context, floor, rect=None):
    """Wall lines bounding the floor: (start, direction, inward normal, length, length of real wall), most wall first."""
    faces = []
    polys = [g for g in getattr(floor, "geoms", [floor]) if g.geom_type == "Polygon"]
    for poly in polys:
        ring = list(poly.exterior.coords)
        if not poly.exterior.is_ccw:
            ring.reverse()
        for a, b in zip(ring, ring[1:]):
            length = math.dist(a, b)
            if length < 1.0 or (abs(a[0] - b[0]) > 0.01 and abs(a[1] - b[1]) > 0.01):
                continue
            mid = Point((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            if ctx.unit.exterior.distance(mid) < 0.05:
                continue                                  # a door or window opening, not a wall
            if rect is not None and not box(*rect).buffer(0.3).intersects(LineString([a, b])):
                continue
            if abs(a[0] - b[0]) > 0.01:
                a, b = (a[0], round(a[1], 3)), (b[0], round(a[1], 3))
            else:
                a, b = (round(a[0], 3), a[1]), (round(a[0], 3), b[1])
            d = (round((b[0] - a[0]) / length), round((b[1] - a[1]) / length))
            faces.append((a, b, d))
    # Join faces on the same line across door and window openings: furniture may
    # stand in front of an opening as long as it is clear of the swing.
    lines = {}
    for a, b, d in faces:
        along = 0 if d[0] else 1
        key = (d, round(a[1 - along] * 20))
        lines.setdefault(key, []).append((a, b))
    out = []
    for (d, _), segs in lines.items():
        along = 0 if d[0] else 1
        sign = d[along]
        pts = sorted((p for seg in segs for p in seg), key=lambda p: sign * p[along])
        start, end = pts[0], pts[-1]
        solid = sum(math.dist(a, b) for a, b in segs)
        out.append((start, d, (-d[1], d[0]), abs(end[along] - start[along]), solid))
    return sorted(out, key=lambda f: (-round(f[4], 2), -round(f[3], 2), f[0]))


def desk_module(kind, codes, zone):
    """Local pieces for a workstation group standing against a wall (v = 0). Returns (length, builder)."""
    cz, tc = CL["chair_zone"], RULES["task_chair"]
    dims = [RULES["desk"][c] for c in codes]

    def ws(f, rect, seat_uv, look, clear):
        desk = f.rect(*rect)
        return [Piece("desk", desk, zone, workstation=True),
                chair(f, seat_uv[0], seat_uv[1], look, tc, zone, desk, clear=f.rect(*clear), workstation=True)]

    if kind == "T":          # head desk with its user's back to the wall, two desks face to face as the stem
        (hl, hd), (sl, sd), (sl2, _) = dims
        L = max(hl, 2 * sd + 2 * cz)
        m = L / 2

        def build(f, var=0):
            off = (0.0, 0.3, -0.3)[var]              # the head user may sit off-centre to clear a door swing
            out = ws(f, (m - hl / 2, cz, m + hl / 2, cz + hd), (m + off, cz - 0.45), (0, 1), (m - hl / 2, 0, m + hl / 2, cz))
            out += ws(f, (m - sd, cz + hd, m, cz + hd + sl), (m - sd - 0.45, cz + hd + sl / 2), (1, 0), (m - sd - cz, cz + hd, m - sd, cz + hd + sl))
            out += ws(f, (m, cz + hd, m + sd, cz + hd + sl2), (m + sd + 0.45, cz + hd + sl2 / 2), (-1, 0), (m + sd, cz + hd, m + sd + cz, cz + hd + sl2))
            return out
        build.variants = 3
        return L, build, codes
    if kind == "pair":       # two desks face to face, end on to the wall
        (l1, d1), (l2, d2) = dims
        L = d1 + d2 + 2 * cz

        def build(f):
            out = ws(f, (cz, 0.05, cz + d1, 0.05 + l1), (cz - 0.45, 0.05 + l1 / 2), (1, 0), (0, 0.05, cz, 0.05 + l1))
            out += ws(f, (cz + d1, 0.05, cz + d1 + d2, 0.05 + l2), (cz + d1 + d2 + 0.45, 0.05 + l2 / 2), (-1, 0), (cz + d1 + d2, 0.05, L, 0.05 + l2))
            return out
        return L, build, codes
    (l1, d1), = dims           # single desk, user's back to the wall

    def build(f):
        return ws(f, (0.1, cz, 0.1 + l1, cz + d1), (0.1 + l1 / 2, cz - 0.45), (0, 1), (0.1, 0, 0.1 + l1, cz))
    return l1 + 0.2, build, codes


def lounge_module(zone):
    aw, ad = RULES["armchair"]

    def build(f):
        tc = f.pt(1.7, 0.42)
        mk = lambda u: Piece("armchair", f.rect(u - aw / 2, 0.06, u + aw / 2, 0.06 + ad), zone, solid=False, seat=True,
                             facing=f.vec(0, 1), target=None)
        table = Point(tc).buffer(0.3, 16)
        return [mk(0.85), mk(2.55), Piece("round_table", table, zone)]
    return 3.4, build


def box_module(kind, length, depth, zone, seat=None, front=0.0):
    def build(f):
        out = [Piece(kind, f.rect(0.05, 0.02, length - 0.05, depth), zone,
                     clear=f.rect(0.05, depth, length - 0.05, depth + front) if front else None)]
        if seat:
            out += seat(f)
        return out
    return length, build


def place_on_wall(ctx: Context, modules: list, rect, label: str, building_walls_first=False, allow_rest=False, backing=0.9, at_end=False):
    """Place modules along the wall faces of the open floor, spread evenly on the longest face that takes them."""
    floor = ctx.open_floor()
    faces = wall_faces(ctx, floor, rect)
    if building_walls_first:
        def on_partition(face):
            start, d, _, length, _ = face
            mid = Point(start[0] + d[0] * length / 2, start[1] + d[1] * length / 2)
            return any(r.rect.exterior.distance(mid) < 0.2 for r in ctx.rooms)
        faces = sorted(faces, key=on_partition)            # stable: keeps the most-wall-first order within each group
    remaining = list(modules)
    for start, d, n, length, _ in faces:
        if not remaining:
            break
        fit = [m for m in remaining]
        k = len(fit)
        placed_here = []
        for i, mod in enumerate(fit):
            L, build = mod[0], mod[1]
            if L > length + 1e-6:
                continue
            target = 0.0 if at_end else min(max(length * (i + 0.5) / k - L / 2, 0), length - L)
            steps = int((length - L) / STEP) + 1
            order = sorted(range(steps), key=lambda s: (abs(s * STEP - target), s))
            for s in order:
                t = s * STEP
                f = Frame((start[0] + d[0] * t, start[1] + d[1] * t), d, n)
                if backing:                                   # not in front of a doorway or an opening
                    k = max(2, int(L / 0.1))
                    behind = sum(1 for j in range(k) if not floor.contains(Point(f.pt(L * (j + 0.5) / k, -0.12))))
                    if behind / k < backing:
                        continue
                done = False
                for var in range(getattr(build, "variants", 1)):
                    pieces = build(f, var) if var else build(f)
                    if rect is not None and not all(box(*rect).buffer(0.3).contains(p.poly.centroid) for p in pieces):
                        continue
                    if conflicts(ctx, pieces, floor) is None:
                        ctx.pieces += pieces
                        placed_here.append(id(mod))
                        done = True
                        break
                if done:
                    break
        remaining = [m for m in remaining if id(m) not in placed_here]
    if remaining and not allow_rest:
        where = "the sketched area" if rect is not None else "the unit"
        raise CannotPlace(f"{label}: {len(remaining)} of {len(modules)} do not fit along the walls of {where} "
                          f"with the required clearances")
    return remaining


def place_islands(ctx: Context, codes: list, rect, label: str, total: int):
    """Free-standing bench blocks: desks face to face, up to four pairs long, 1.2 m aisle between blocks."""
    cz, tc = CL["chair_zone"], RULES["task_chair"]
    floor = ctx.open_floor()
    if rect is not None:
        floor = floor.intersection(box(*rect))
    x0, y0, x1, y1 = floor.bounds
    rows_along_y = (x1 - x0) >= (y1 - y0)            # rows run across the shorter dimension
    codes = list(codes)
    while codes:
        placed = False
        taken = [q.poly for q in ctx.pieces] + [q.clear for q in ctx.pieces if q.clear is not None] \
            + ctx.swings + ctx.approaches + ctx.aisles + [d.swing for d in ctx.doors if d.swing]
        avail = prep(floor.difference(unary_union(taken)).buffer(0.01) if taken else floor.buffer(0.01))
        for pairs in range(min(4, len(codes) // 2), 0, -1) if len(codes) > 1 else [0]:
            chunk = codes[:2 * pairs] if pairs else codes[:1]
            lens = [RULES["desk"][c][0] for c in chunk]
            depth = RULES["desk"][chunk[0]][1]
            run = sum(lens[0::2])
            across = 2 * cz + (2 * depth if pairs else depth)
            for along_y in (rows_along_y, not rows_along_y):
                w, h = (across, run) if along_y else (run, across)
                xs = [x0 + 0.2 * i for i in range(int((x1 - x0 - w) / 0.2) + 1)]
                ys = [y1 - h - 0.2 * j for j in range(int((y1 - y0 - h) / 0.2) + 1)]
                for x in xs:
                    for y in ys:
                        if not avail.covers(box(x, y, x + w, y + h)):
                            continue                          # quick reject before building the pieces
                        f = Frame((x, y), (1, 0), (0, 1)) if along_y else Frame((x, y + h), (0, -1), (1, 0))
                        pieces, t = [], 0.0
                        for i in range(0, len(chunk), 2):
                            L = RULES["desk"][chunk[i]][0]
                            da = f.rect(cz, t, cz + depth, t + L)
                            pieces += [Piece("desk", da, "WS", workstation=True),
                                       chair(f, cz - 0.45, t + L / 2, (1, 0), tc, "WS", da, clear=f.rect(0, t, cz, t + L), workstation=True)]
                            if i + 1 < len(chunk):
                                db = f.rect(cz + depth, t, cz + 2 * depth, t + L)
                                pieces += [Piece("desk", db, "WS", workstation=True),
                                           chair(f, cz + 2 * depth + 0.45, t + L / 2, (-1, 0), tc, "WS", db,
                                                 clear=f.rect(cz + 2 * depth, t, 2 * cz + 2 * depth, t + L), workstation=True)]
                            t += L
                        aisle = Piece("aisle", f.rect(cz, -0.6, across - cz, run + 0.6), "WS", solid=False)
                        if conflicts(ctx, pieces, floor) is None and not any(
                                aisle.poly.intersection(q.poly).area > 1e-4 for q in ctx.pieces if q.solid):
                            ctx.pieces += pieces
                            ctx.aisles.append(aisle.poly)
                            codes = codes[len(chunk):]
                            placed = True
                            break
                    if placed:
                        break
                if placed:
                    break
            if placed:
                break
        if not placed:
            done = total - len(codes)
            raise CannotPlace(f"{label}: {done} of {total} fit with the required clearances; "
                              f"{len(codes)} more do not. Reduce the number, free up floor, or use a larger unit")


def _desk_codes(brief):
    return [c for c in ("WS3", "WS2", "WS1") for _ in range(brief["workstations"].get(c, 0))]


def workstation_modules(brief: dict, zone_key: str):
    """Groups that stand against a wall. Standard fit-out uses free-standing benches instead."""
    if brief["fit_out_level"] not in ("L2", "L3"):
        return []
    codes = _desk_codes(brief)
    return [desk_module("T", codes[i:i + 3], zone_key) for i in range(0, len(codes) - len(codes) % 3, 3)]


def loose_desks(brief: dict):
    codes = _desk_codes(brief)
    if brief["fit_out_level"] not in ("L2", "L3"):
        return codes
    return codes[len(codes) - len(codes) % 3:]


# -------------------------------------------------------------------- main

def run(brief: dict, floor_model: dict, ranks: dict | None = None) -> Context:
    """One deterministic attempt. ranks picks the n-th best position for a room (0 = best)."""
    holder = {}
    try:
        return _run(brief, floor_model, ranks, holder)
    except CannotPlace as e:
        e.ctx = holder.get("ctx")                  # what had been placed, for a debug drawing
        raise


def _run(brief: dict, floor_model: dict, ranks, holder) -> Context:
    if brief.get("schema") != "planner.brief/1":
        raise CannotPlace("not a planner.brief/1 brief")
    if brief["floor_drawing_sha256"] != floor_model["source"]["sha256"]:
        raise CannotPlace("the brief was written for a different version of the floor drawing; refill the form")
    ctx = context(floor_model, brief["unit"])
    holder["ctx"] = ctx
    ranks = ranks or {}
    zones = {z["key"]: z for z in brief["zones"]}
    enc = brief.get("enclosures", {})
    default = {"wall": "PW", "door": "HD"}
    unit_model = next(u for u in floor_model["units"] if u["id"] == brief["unit"])
    add_existing_rooms(ctx, unit_model)
    for z in zones.values():                       # wet rooms and the kitchenette go by the shared WC block
        if z["rect"] is None and unit_model.get("wet_zone") and (z.get("type") == "WC" or z["key"] == "K"):
            z["rect"] = unit_model["wet_wall"]["rect"] if z["key"] == "K" else unit_model["wet_zone"]
    sketched_first = sorted(zones.values(), key=lambda z: (z["rect"] is None, -(z.get("min_m2") or 0), z["key"]))
    reused = set()
    spare = [r for r in ctx.rooms if r.existing]
    for z in zones.values():                       # an existing room entered through a new one: its door stays, no corridor needed
        for rid in z.get("annex", []):
            room = next(r for r in ctx.rooms if r.existing == rid)
            door = next(d for d in ctx.doors if d.zone == f"EX-{rid}")
            mid = LineString([door.a, door.b]).centroid
            ap = min(ctx.approaches, key=lambda a: a.distance(mid))
            ctx.approaches.remove(ap)
            ctx.annex.append(ap)
            room.label = f"{z['label']} (annex)"
            spare.remove(room)
    for z in zones.values():                       # rooms the brief assigns to a room that already stands
        if not z.get("existing"):
            continue
        room = next(r for r in ctx.rooms if r.existing == z["existing"])
        spare.remove(room)
        reused.add(z["key"])
        if z.get("type") == "LABEL":
            room.label = z["label"]
            continue
        builder = mod_storage(ctx) if z.get("type") == "STORE" else mod_room(z.get("people", 1), z.get("executive", False))
        if not furnish_existing(ctx, room, z, builder, enc.get("office", default)):
            raise CannotPlace(f"{z['label']}: does not fit in existing room {z['existing']}")
    for z in sorted(zones.values(), key=lambda z: (-(z.get("min_m2") or 0), z["key"])):   # 0. reuse rooms that already stand
        if brief.get("reuse") == "explicit" or z["key"] in reused:
            continue
        kind, code = z.get("type"), z["key"].split("-")[0]
        if kind == "ROOM":
            builder = mod_of2 if z.get("module") == "manager" else mod_room(z.get("people", 1), z.get("executive", False))
        elif kind == "STORE":
            builder = mod_storage(ctx)
        elif code == "SR":
            builder = mod_store
        else:
            continue
        need = z.get("min_m2") or 4.0
        for room in sorted((r for r in spare if r.area >= need), key=lambda r: (r.area, r.existing)):
            if furnish_existing(ctx, room, z, builder, enc.get("office", default)):
                spare.remove(room)
                reused.add(z["key"])
                break

    early = set()
    for z in zones.values():                       # a kitchenette tied to one wall takes its place before any room
        if z["key"] == "K" and brief["kitchen"]["type"] == "K1" and unit_model.get("wet_wall"):
            place_on_wall(ctx, [box_module("counter", 2.4, 0.6, "K", front=1.0)], z["rect"], z["label"], at_end=True)
            early.add("K")
    for z in zones.values():                       # the open office keeps one compact piece of floor
        if z["key"] == "WS" and z.get("min_m2"):
            reserve_open_office(ctx, z)
            z["rect"] = list(ctx.reserved.bounds)
            z["reserved_m2"] = round(ctx.reserved.area, 1)
    for z in sketched_first:                       # 1. rooms: sketched ones first, then the largest
        if z["key"] in reused:
            continue
        code = z["key"].split("-")[0]
        kind, rank = z.get("type"), ranks.get(z["key"], 0)
        if kind == "ROOM" and z.get("module") == "manager":       # executive desk with a meeting table
            sizes = [sz for sz in area_sizes(z["min_m2"], 3.9) if min(sz) >= 3.9 and max(sz) >= 4.6]
            place_room(ctx, z, kind, mod_of2, None, RULES["rooms"]["OF2"]["min"], enc.get("office", default), rank, sizes)
        elif kind == "ROOM":
            place_room(ctx, z, kind, mod_room(z.get("people", 1), z.get("executive", False)), None, (2.7, 2.4),
                       enc.get("office", default), rank, area_sizes(z["min_m2"], 2.8))
        elif kind == "MEET":
            place_room(ctx, z, kind, mod_meet(z["min_m2"]), None, (4.2, 4.2), enc.get("meeting", default), rank, area_sizes(z["min_m2"], 4.2))
        elif kind == "STORE":
            place_room(ctx, z, kind, mod_storage(ctx), None, (2.4, 2.4), default, rank, area_sizes(z["min_m2"], 2.4))
        elif kind == "KROOM":
            place_room(ctx, z, kind, mod_kroom, (3.6, 4.5), (3.4, 3.0), enc.get("kitchen", default), rank)
        elif kind == "WC":
            place_room(ctx, z, kind, mod_wc(ctx), None, (2.5, 2.5), default, rank, (WC_SIZE, WC_SIZE[::-1]))
        elif code == "OF2":
            place_room(ctx, z, code, mod_of2, RULES["rooms"]["OF2"]["pref"], RULES["rooms"]["OF2"]["min"], enc.get("office", default), rank=ranks.get(z["key"], 0))
        elif code == "OF1":
            place_room(ctx, z, code, mod_of1, RULES["rooms"]["OF1"]["pref"], RULES["rooms"]["OF1"]["min"], enc.get("office", default), rank=ranks.get(z["key"], 0))
        elif code in ("M4", "M6", "M10"):
            place_room(ctx, z, code, mod_meeting(code), RULES["rooms"][code]["pref"], RULES["rooms"][code]["min"], enc.get("meeting", default), rank=ranks.get(z["key"], 0))
        elif code == "K" and brief["kitchen"]["type"] == "K2":
            builder, pref, minimum = mod_kitchen(brief["kitchen"]["seats"])
            place_room(ctx, z, code, builder, pref, minimum, enc.get("kitchen", {"wall": "GW", "door": "SD"}), rank=ranks.get(z["key"], 0))
        elif code in ("ST", "SR"):
            place_room(ctx, z, code, mod_store, RULES["rooms"][code]["pref"], RULES["rooms"][code]["min"], default, rank=ranks.get(z["key"], 0))

    ctx.released = True                            # the reserved floor is now free for its desks
    for z in sketched_first:                       # 2. everything that stands against a wall
        code = z["key"].split("-")[0]
        if code == "WS":
            total = sum(brief["workstations"].values())
            mods = workstation_modules(brief, "WS")
            rest = place_on_wall(ctx, mods, z["rect"], z["label"], building_walls_first=True, allow_rest=True, backing=0.0) if mods else []
            codes = [c for m in rest for c in m[2]] + loose_desks(brief)
            if codes:
                place_islands(ctx, codes, z.get("desk_rect") or z["rect"], z["label"], total)
        elif code == "PB":
            place_on_wall(ctx, [box_module("booth", 1.1, 1.1, "PB") for _ in range(brief["rooms"]["PB"])], z["rect"], z["label"])
        elif code == "K" and brief["kitchen"]["type"] == "K1" and "K" not in early:
            place_on_wall(ctx, [box_module("counter", 2.4, 0.6, "K")], z["rect"], z["label"])
        elif code == "RC":
            seat = lambda f: [chair(f, 0.9, 1.25, (0, -1), RULES["task_chair"], "RC", f.rect(0.05, 0.02, 1.75, 0.8))]
            place_on_wall(ctx, [box_module("desk", 1.8, 0.8, "RC", seat)], z["rect"], z["label"])
        elif code == "LS":
            place_on_wall(ctx, [lounge_module("LS")], z["rect"], z["label"], backing=0.3)   # armchairs may flank a window or door
    if brief.get("terrace"):
        ctx.notes.append("Terrace furniture is not placed: the terrace outline is not in the floor model yet.")
    return ctx


ROOM_CODES = ("OF1", "OF2", "M4", "M6", "M10", "K", "ST", "SR")
ROOM_TYPES = ("ROOM", "MEET", "STORE", "WC", "KROOM")
MAX_ATTEMPTS = 16


def solve(brief: dict, floor_model: dict):
    """Find a layout that passes every check.

    The first attempt uses the best position for every room. If a check fails,
    or something cannot be placed, the rooms are moved one at a time to their
    next-best position, rooms named in the failure first. The order is fixed,
    so the same brief always ends at the same layout. Returns
    (context, report, attempts); context is None if nothing could be placed.
    """
    from . import checks                       # checks imports this module
    rooms = [z["key"] for z in brief["zones"] if z.get("type") in ROOM_TYPES or (z["key"].split("-")[0] in ROOM_CODES
             and not (z["key"] == "K" and brief["kitchen"]["type"] != "K2"))]
    first, tried, queue = None, set(), [{}]
    attempts = 0
    while queue and attempts < MAX_ATTEMPTS:
        ranks = queue.pop(0)
        sig = tuple(sorted(ranks.items()))
        if sig in tried:
            continue
        tried.add(sig)
        attempts += 1
        blamed = []
        try:
            ctx = run(brief, floor_model, ranks)
            report = checks.validate(brief, ctx)
            if report["ok"]:
                return ctx, report, attempts
            blamed = [z for c in report["checks"] for z in c["zones"]]
            if first is None:
                first = (ctx, report)
        except CannotPlace as e:
            if "no further position" in str(e):
                continue
            if first is None:
                first = (None, {"ok": False, "partial": getattr(e, "ctx", None),
                                "checks": [{"check": "Everything can be placed", "ok": False,
                                            "problems": [str(e)], "zones": []}]})
        order = [z for z in rooms if z in blamed] + [z for z in rooms if z not in blamed]
        for z in order:
            queue.append({**ranks, z: ranks.get(z, 0) + 1})
    ctx, report = first
    return ctx, report, attempts


def works(ctx: Context) -> dict:
    """What the layout costs in walls: the engine keeps every existing wall, so demolition is zero by construction."""
    new = [p for p in ctx.partitions if not p.existing]
    length = lambda ps: round(sum(math.dist(p.a, p.b) for p in ps), 1)
    return {"demolished_m": 0.0, "new_walls_m": length(new), "new_glass_m": length([p for p in new if p.wall == "GW"]),
            "new_doors": sum(1 for r in ctx.rooms if not r.existing),
            "existing_walls_kept_m": length([p for p in ctx.partitions if p.existing]),
            "existing_rooms_reused": sorted(r.existing for r in ctx.rooms if r.existing and r.code == "EXIST" and r.zone[:3] != "EX-"),
            "existing_rooms_spare": sorted(r.existing for r in ctx.rooms if r.zone[:3] == "EX-")}


def to_json(brief: dict, ctx: Context, report: dict) -> dict:
    r = lambda poly: [[round(x, 3), round(y, 3)] for x, y in poly.exterior.coords[:-1]]
    return {
        "schema": SCHEMA, "reference": brief.get("reference"), "building": brief["building"],
        "floor": brief["floor"], "unit": brief["unit"], "status": "ok" if report["ok"] else "refused",
        "checks": report, "notes": ctx.notes,
        "rooms": [{"zone": x.zone, "type": x.code, "label": x.label, "rect": [round(v, 3) for v in x.rect.bounds],
                   "area_m2": round(x.area, 2), "min_m2": x.min_m2, "existing": x.existing} for x in ctx.rooms],
        "open_floor_m2": round(ctx.open_floor().area, 2),
        "works": works(ctx),
        "partitions": [{"a": [round(v, 3) for v in p.a], "b": [round(v, 3) for v in p.b], "wall": p.wall, "zone": p.zone, "existing": p.existing} for p in ctx.partitions],
        "doors": [{"a": [round(v, 3) for v in d.a], "b": [round(v, 3) for v in d.b], "type": d.kind, "zone": d.zone,
                   "swing": r(d.swing) if d.swing else None} for d in ctx.doors],
        "pieces": [{"kind": p.kind, "zone": p.zone, "polygon": r(p.poly),
                    "facing": [round(v, 3) for v in p.facing] if p.facing else None} for p in ctx.pieces],
    }
