"""Tenant layout for ACR A 1st floor east wing, on the agreed A3 sheet (planner/sheet.py), east wing and core only."""
import json, math, sys, copy
from pathlib import Path
from types import SimpleNamespace as NS
sys.path.insert(0, "/home/user/acr-building/planner")
from shapely.geometry import box, LineString, Polygon, Point
from shapely.ops import unary_union
from planner import layout, sheet, model
from planner.layout import Partition, Door

ROOT = "/home/user/acr-building/planner"
building = model.load_building("acr_a")
FM = json.load(open(f"{ROOT}/buildings/acr_a/out/floor_1.json"))
CTX = layout.context(FM, "N")
FREE = CTX.free
UNIT = Polygon([u for u in FM["units"] if u["id"] == "N"][0]["polygon"]["outer"])
LABEL_AREA = 284.0          # lettable area of the east wing, as in the title band
CLIP = box(220.78, 4.39, 260, 40)                      # core + east wing; the west wing is left off the sheet

# ------------------------------------------------------------------ plan lines
YC0, YC1 = 8.8, 10.0          # corridor along the south offices
XC1 = 235.4                   # east side of the corridor from the entrance
YN, XE = 15.75, 242.6         # open space edge (existing entrance wall line), end of open space
ROOM_E = box(228.45, 7.8, 233.08, 13.17)              # existing office, owner's plan
STUB = box(229.5, 15.45, 233.65, 15.75)               # existing entrance wall, owner's plan

def swing(h, f, n):
    w = math.dist(h, f); ux, uy = (f[0]-h[0])/w, (f[1]-h[1])/w
    arc = [(h[0]+w*(ux*math.cos(t)+n[0]*math.sin(t)), h[1]+w*(uy*math.cos(t)+n[1]*math.sin(t))) for t in [math.pi/2*i/12 for i in range(13)]]
    return Polygon([h] + arc[::-1])

def clip(a, b):
    g = LineString([a, b]).intersection(FREE.buffer(0.02))
    return [s for s in getattr(g, "geoms", [g]) if s.geom_type == "LineString" and s.length > 0.1]

def build():
    P, D = [], []
    def wall(a, b, doors=(), existing=False):
        line = LineString([a, b])
        for h, f, n in doors:
            line = line.difference(LineString([h, f]).buffer(0.02, cap_style=2))
        for seg in getattr(line, "geoms", [line]):
            if seg.length > 0.05:
                for s in clip(seg.coords[0], seg.coords[-1]):
                    P.append(Partition(s.coords[0], s.coords[-1], "PW", "x", existing=existing))
        for h, f, n in doors:
            D.append(Door(h, f, "HD", "x", swing(h, f, n)))
    # existing office 08: north and east walls; its door opens out, as on the owner's plan
    wall((228.45, 13.17), (233.08, 13.17), doors=[((233.0, 13.17), (232.05, 13.17), (0, 1))], existing=True)
    wall((233.08, 7.8), (233.08, 13.17), existing=True)
    # new walls; every door hinges next to a wall and opens into its room
    wall((XC1, YC1), (XC1, YN), doors=[((XC1, 15.6), (XC1, 14.7), (1, 0))])                 # 03
    wall((XC1, YN), (XE, YN))
    wall((XE, YN), (246.1, YN))
    wall((XE, YN), (XE, 20.6), doors=[((XE, 15.9), (XE, 16.8), (1, 0))])                   # 02
    wall((XC1, YC1), (246.1, YC1), doors=[((242.75, YC1), (243.65, YC1), (0, 1))])         # 04
    wall((XE, YC1), (XE, YN))
    wall((233.08, YC0), (246.1, YC0), doors=[((237.6, YC0), (236.7, YC0), (0, -1)),         # 05
                                            ((242.15, YC0), (241.25, YC0), (0, -1)),       # 06
                                            ((242.5, YC0), (243.4, YC0), (0, -1))])        # 07
    wall((237.78, 4.9), (237.78, YC0)); wall((242.31, 4.9), (242.31, YC0))
    return P, D

# ------------------------------------------------------------------ furniture
def Pc(kind, g, facing=None): return NS(kind=kind, poly=g, facing=facing, solid=True)
def furniture():
    out = []
    desk = lambda *b: out.append(Pc("desk", box(*b)))
    chair = lambda x, y, f: out.append(Pc("chair", box(x-.25, y-.25, x+.25, y+.25), f))
    out.append(Pc("counter", box(228.35, 18.0, 228.95, 20.4)))                  # kitchenette on the wet wall
    out.append(Pc("table", box(230.12, 18.3, 230.52, 20.1)))                     # thin bar
    for y in (18.6, 19.2, 19.8): out.append(Pc("stool", Point(230.75, y).buffer(.2, 24)))
    for bx in (232.3, 235.7, 239.1):                                             # benches at right angles to side A
        for y0 in (17.25, 18.85):
            desk(bx, y0, bx+.8, y0+1.6); desk(bx+.8, y0, bx+1.6, y0+1.6)
            chair(bx-.45, y0+.8, (1, 0)); chair(bx+2.05, y0+.8, (-1, 0))
    for y0 in (16.9, 18.6):                                                      # 02
        desk(243.4, y0, 244.2, y0+1.6); chair(244.65, y0+.8, (-1, 0))
    for y0 in (11.3, 13.3):                                                      # 04
        desk(243.9, y0, 245.5, y0+.8); chair(244.7, y0+1.25, (0, -1))
    out.append(Pc("table", box(236.9, 12.3, 241.7, 13.5)))                       # 03 meeting, 13 seats
    for i in range(6):
        x = 237.3 + .8*i; chair(x, 11.95, (0, 1)); chair(x, 13.85, (0, -1))
    chair(236.55, 12.9, (1, 0))
    out.append(Pc("cabinet", box(242.1, 12.0, 242.5, 13.8)))
    for dx, cab in ((234.8, 237.2), (238.7, 241.7), (243.4, None)):              # 05-07
        desk(dx, 5.6, dx+.8, 7.4); chair(dx+1.25, 6.5, (-1, 0))
        for y in (6.0, 7.0): chair(dx-.5 if dx < 235 else dx-.45, y, (1, 0))
        if cab: out.append(Pc("cabinet", box(cab, 5.4, cab+.5, 7.4)))
    for y0 in (8.3, 9.9):                                                        # 08
        desk(229.9, y0, 230.7, y0+1.6); desk(230.7, y0, 231.5, y0+1.6)
        chair(229.45, y0+.8, (1, 0)); chair(231.95, y0+.8, (-1, 0))
    return out

# ------------------------------------------------------------------ areas: the wing outline split on wall centre lines
def areas():
    INF = 1e3
    Z = {"01 Open space": box(-INF, YN, XE, INF), "02 Office": box(XE, YN, INF, INF), "03 Meeting room": box(XC1, YC1, XE, YN),
         "04 Office": box(XE, YC1, INF, YN), "05 Office": box(233.08, -INF, 237.78, YC0), "06 Office": box(237.78, -INF, 242.31, YC0),
         "07 Office": box(242.31, -INF, INF, YC0), "08 Office": box(-INF, -INF, 233.08, 13.17)}
    G = {n: UNIT.intersection(z) for n, z in Z.items()}
    G["09 Entrance, corridor"] = UNIT.difference(unary_union(list(G.values())))
    k = LABEL_AREA / UNIT.area
    raw = {n: g.area * k for n, g in G.items()}
    fl = {n: math.floor(v * 10) / 10 for n, v in raw.items()}
    for n in sorted(raw, key=lambda n: -(raw[n]*10 - math.floor(raw[n]*10)))[:round((round(LABEL_AREA, 1) - sum(fl.values())) * 10)]:
        fl[n] += .1
    return fl

AT = {"01 Open space": (236.3, 16.55), "02 Office": (244.95, 16.35), "03 Meeting room": (239.4, 14.8), "04 Office": (243.75, 15.3),
      "05 Office": (235.3, 8.2), "06 Office": (239.6, 8.2), "07 Office": (244.7, 8.2), "08 Office": (230.7, 12.4),
      "09 Entrance, corridor": (231.0, 14.3)}

def clipped_floor():
    fm = copy.deepcopy(FM)
    fm["units"] = [u for u in fm["units"] if u["id"] == "N"]
    fm["footprint"]["outer"] = list(Polygon(fm["footprint"]["outer"]).intersection(CLIP).exterior.coords)[:-1]
    keep = lambda g: g.intersects(CLIP)
    walls = []
    for w in fm["walls"]:
        g = Polygon(w["outer"]).intersection(CLIP)
        for p in getattr(g, "geoms", [g]):
            if p.geom_type == "Polygon" and p.area > 1e-4:
                walls.append({**w, "outer": list(p.exterior.coords)[:-1]})
    fm["walls"] = walls
    fm["columns"] = [c for c in fm["columns"] if CLIP.contains(Point(c["centre"]))]
    fm["windows"] = [s for s in fm["windows"] if CLIP.contains(LineString(s))]
    fm["core_lines"] = [s for s in fm["core_lines"] if CLIP.contains(LineString(s))]
    fm["door_swings"] = [d for d in fm["door_swings"] if CLIP.contains(Point(d[0], d[1]))]
    fm["notes"] = [n for n in fm["notes"] if CLIP.contains(Point(n["at"]))]
    if fm.get("core"):
        fm["core"]["polygon"] = list(Polygon(fm["core"]["polygon"]).intersection(CLIP).exterior.coords)[:-1]
    return fm

class EastSheet(sheet.Sheet):
    def __init__(self):
        self.P, self.D = build()
        self.PIECES = furniture()
        self.A = areas()
        ctx = NS(partitions=self.P, doors=self.D, rooms=[], pieces=self.PIECES, unit=CTX.unit)
        super().__init__(building, clipped_floor(), layout=ctx, title_suffix=" · tenant layout",
                         reference="Tenant 1 · east wing · open space along side A, meeting room in the middle")
    def furniture(self):
        self.poly(list(STUB.exterior.coords[:-1]), sheet.INK)                   # existing entrance wall
        for p in self.P:
            if p.existing: self.line(p.a, p.b, sheet.INK, 1.1)
            else: self.line(p.a, p.b, sheet.NEW, 0.1 * self.k)
        for d in self.D:
            self.poly(d.swing.exterior.coords[:-1], "none", sheet.INK, 0.35)
        fills = {"counter": "#e3e5e4", "cabinet": "#e3e5e4"}
        for q in sorted(self.PIECES, key=lambda q: q.kind != "chair"):
            self.poly(list(q.poly.exterior.coords[:-1]), fills.get(q.kind, "#ffffff"), sheet.INK, 0.4)
            if q.kind == "chair" and q.facing:
                c = q.poly.centroid; x0, y0, x1, y1 = q.poly.bounds; h = (x1-x0)/2
                bx, by = c.x - q.facing[0]*h, c.y - q.facing[1]*h
                tx, ty = -q.facing[1]*h*.8, q.facing[0]*h*.8
                self.line((bx-tx, by-ty), (bx+tx, by+ty), sheet.INK, 1.1)
        self.room_labels = [(x, y, n, self.A[n]) for n, (x, y) in AT.items()]

    def labels(self):                                  # room areas only: the wing total is in the title band
        units, self.units = self.units, []
        super().labels()
        self.units = units
    def dimensions(self):
        x0, y0, x1, y1 = self.extent.bounds
        top, left, right = self.column_lines()
        ty = self.Y(y1)
        self.chain_h([x0, x1], ty - 62)
        self.chain_h(top, ty - 32, 10)
        self.chain_v([y0, y1], self.X(self.fp.bounds[0]) - 32)
        rx = self.X(x1)
        self.chain_v(right, rx + 32, 10, side=1)
        return []

def works(s):
    L = lambda ps: round(sum(math.dist(p.a, p.b) for p in ps), 1)
    return lambda ctx: {"demolished_m": 0.0, "new_walls_m": L([p for p in s.P if not p.existing]), "new_glass_m": 0.0,
                        "existing_walls_kept_m": L([p for p in s.P if p.existing])}

if __name__ == "__main__":
    out = Path(sys.argv[1])
    s = EastSheet()
    layout.works = works(s)
    svg = s.svg()
    for n, a in s.A.items(): print(f"{n:24s}{a:6.1f}")
    print("total", round(sum(s.A.values()), 1))
    sheet.to_pdf([svg], out / "tenant_1_east_sheet.pdf", out / "tenant_1_east_sheet_")
