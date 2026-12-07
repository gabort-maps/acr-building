"""Four tenant layouts for ACR A 1st floor west wing, drawn on the agreed A3 sheet (planner/sheet.py)."""
import json, math, sys, copy
sys.path.insert(0, __import__('os').path.dirname(__file__)); import tenant_1_west_furniture as furn
from types import SimpleNamespace as NS
sys.path.insert(0, "/home/user/acr-building/planner")
from shapely.geometry import box, LineString, Polygon, Point
from shapely.ops import unary_union, polygonize
from planner import layout, sheet, model
from planner.layout import Partition, Door

ROOT = "/home/user/acr-building/planner"
building = model.load_building("acr_a")
FM = json.load(open(f"{ROOT}/buildings/acr_a/out/floor_1.json"))
CTX = layout.context(FM, "S")
FREE = CTX.free
COLS = unary_union([Polygon(c["polygon"]["outer"]) for c in FM["columns"]])

def swing(h, f, n):
    w = math.dist(h, f); ux, uy = (f[0]-h[0])/w, (f[1]-h[1])/w
    arc = [(h[0]+w*(ux*math.cos(t)+n[0]*math.sin(t)), h[1]+w*(uy*math.cos(t)+n[1]*math.sin(t))) for t in [math.pi/2*i/12 for i in range(13)]]
    return Polygon([h] + arc[::-1])

def clip(a, b):
    g = LineString([a, b]).intersection(FREE.buffer(0.02))
    return [s for s in getattr(g, "geoms", [g]) if s.geom_type == "LineString" and s.length > 0.1]

EXIST = {   # building.json existing rooms: walls as centre lines of the rect, door gaps
 "A": ((208.52,10.8,213.61,15.85), ("E",10.95,11.9)),
 "B": ((208.52,7.65,213.61,10.8), ("E",9.4,10.35)),
 "C": ((218.76,10.67,221.73,13.565), ("N",219.31,220.21)),
 "D": ((218.76,8.04,221.73,10.67), ("W",9.32,10.27))}

def rect_sides(r):
    x0,y0,x1,y1 = r
    return {"S":((x0,y0),(x1,y0)),"N":((x0,y1),(x1,y1)),"W":((x0,y0),(x0,y1)),"E":((x1,y0),(x1,y1))}

UNIT = Polygon([u for u in FM["units"] if u["id"] == "S"][0]["polygon"]["outer"])
LABEL_AREA = 378.0          # lettable area of the west wing, measured to the outer face of the facade

def round_to_total(raw, total):
    """One decimal per room, largest remainder, so the rooms add up to the label exactly."""
    fl = {n: math.floor(v * 10) / 10 for n, v in raw.items()}
    for n in sorted(raw, key=lambda n: -(raw[n] * 10 - math.floor(raw[n] * 10)))[:round((total - sum(fl.values())) * 10)]:
        fl[n] = round(fl[n] + .1, 1)
    return fl

def tiled_areas(rooms, P, D, THICK, cell=0.04):
    """Every bit of the wing outline goes to a room, with its columns and walls: room shapes reach out to the facade
    (outer face) and to the centre of the walls between rooms; what is left is entrance and corridor."""
    import numpy as np, shapely
    band = UNIT.difference(UNIT.buffer(-0.5))                       # facade and core walls
    G = {n: (g.union(g.buffer(0.55, join_style=2).intersection(band))).intersection(UNIT) for n, g, *_ in [(r[0], r[2]) for r in rooms] if n != "04"}
    x0, y0, x1, y1 = UNIT.bounds
    xs, ys = np.meshgrid(np.arange(x0 + cell/2, x1, cell), np.arange(y0 + cell/2, y1, cell))
    xs, ys = xs.ravel(), ys.ravel()
    inside = shapely.contains_xy(UNIT, xs, ys); xs, ys = xs[inside], ys[inside]
    pts = shapely.points(xs, ys)
    names = list(G); d = np.stack([shapely.distance(G[n], pts) for n in names])
    near = d.argmin(0); dmin = d.min(0)
    k = LABEL_AREA / UNIT.area; c2 = cell * cell * UNIT.area / (inside.sum() * cell * cell)   # cells scaled to the true outline area
    raw = {n: float((near[dmin <= 0.12] == i).sum()) * c2 * k for i, n in enumerate(names)}
    rest_a = float((dmin > 0.12).sum()) * c2 * k
    area = round_to_total(raw, round(LABEL_AREA - rest_a, 1))
    area["04"] = 2.75                                 # server: in the core, outside the lettable area (owner's figure)
    rest = UNIT.difference(unary_union([g.buffer(0.12) for g in G.values()]))
    rest = max(getattr(rest, "geoms", [rest]), key=lambda g: g.area) if not rest.is_empty else Polygon()
    return area, rest, rest_a

def build(v):
    P = []; D = []; DEMO = []; PIECES = []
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
    def existing_room(rid, drop_sides=(), keep_door=True):
        r, (side, d0, d1) = EXIST[rid]
        for s, (a, b) in rect_sides(r).items():
            if s in drop_sides:
                DEMO.extend(clip(a, b)); continue
            dd = []
            if s == side:
                along = s in "WE"
                da = (a[0], d0) if along else (d0, a[1]); db = (a[0], d1) if along else (d1, a[1])
                out = {"N":(0,1),"S":(0,-1),"E":(1,0),"W":(-1,0)}[s]
                dd = [(db, da, out)]          # existing doors open out, as drawn on the owner's plan
            wall(a, b, dd if keep_door else (), existing=True)

    # ---- offices on sides C and B (all four versions)
    wall((202.57,5.70),(206.75,5.70)); wall((202.57,10.75),(206.75,10.75))
    wall((206.75,3.65),(206.75,15.85), doors=[((206.75,10.65),(206.75,9.75),(-1,0)), ((206.75,15.75),(206.75,14.85),(-1,0))])
    wall((206.75,3.65),(218.75,3.65), doors=[((208.46,3.65),(207.56,3.65),(0,-1)), ((213.46,3.65),(212.56,3.65),(0,-1)), ((213.71,3.65),(214.61,3.65),(0,-1))])
    wall((208.56,0.70),(208.56,3.65)); wall((213.56,0.70),(213.56,3.65))
    existing_room("C"); existing_room("D")
    counter = None
    if v in "012":                                      # concept 1
        existing_room("A"); existing_room("B", drop_sides=("W","S","E"))
        wall((202.57,15.85),(208.16,15.85), doors=[((208.06,15.85),(207.16,15.85),(0,1))])
        wall((208.47,16.13),(208.47,20.75))
        if v == "0":
            wall((216.2,15.85),(216.2,20.75))
            wall((213.97,15.85),(218.42,15.85), doors=[((216.10,15.85),(215.20,15.85),(0,1)), ((216.30,15.85),(217.20,15.85),(0,1))])
            kitchen = box(216.25,15.9,220.7,20.75); meet = box(208.52,15.9,216.15,20.75)
        if v == "1":
            wall((218.74,16.07),(218.74,20.75))
            wall((213.97,15.44),(218.42,15.44), doors=[((218.32,15.44),(217.42,15.44),(0,1))])
            DEMO.append(LineString([(219.06,15.44),(220.7,15.44)]))
            wall((219.06,15.44),(220.70,15.44), doors=[((220.60,15.44),(219.70,15.44),(0,1))])
            kitchen = box(218.79,15.47,220.7,20.75); meet = box(208.52,15.47,218.69,20.75)
        if v == "2":
            wall((218.74,16.07),(218.74,20.75), doors=[((218.74,16.17),(218.74,17.07),(1,0))])
            wall((213.97,15.85),(217.44,15.85))
            wall((217.44,15.85),(217.44,17.30), doors=[((217.44,15.97),(217.44,16.87),(-1,0))])
            wall((217.44,17.30),(218.74,17.30))
            kitchen = box(218.79,16.0,220.7,20.75); meet = box(208.52,15.9,218.69,20.75).difference(box(217.39,15.8,218.79,17.35))
        counter = box(220.10,16.6,220.70,20.40)
        rooms = [("01","Office",box(202.6,15.9,208.42,20.75),(205.5,18.6)),
                 ("02","Meeting room",meet,(212.5,18.6)),
                 ("03","Kitchen",kitchen,((218.2,18.9) if v=="0" else (219.62,19.6))),
                 ("07","Office",box(213.61,0.75,218.7,3.6),None),("08","Office",box(208.61,0.75,213.51,3.6),None),
                 ("09","Office",unary_union([box(202.6,0.75,208.51,3.6),box(202.6,3.6,206.7,5.65)]),(204.6,2.2)),
                 ("10","Office",box(202.6,5.75,206.7,10.7),None),("11","Office",box(202.6,10.8,206.7,15.8),None),
                 ("12","Storage",box(208.57,10.85,213.56,15.8),None),
                 ("13","Open office",box(206.8,3.7,218.7,10.7).difference(box(208.47,10.75,213.66,16)),(211.0,6.3))]
        names = {"05":"Storage","06":"Phone room"}
    else:                                               # concept 2
        existing_room("A", drop_sides=("S",)); existing_room("B", drop_sides=("N",))
        wall((202.57,15.85),(206.75,15.85))
        wall((215.2,3.65),(215.2,7.75), doors=[((215.2,7.65),(215.2,6.75),(1,0))])
        wall((215.2,7.75),(218.75,7.75))
        counter = box(220.10,16.6,220.70,20.40)
        rooms = [("01","Open space",box(202.6,15.9,220.7,20.75),"=(207.45,18.6)"),
                 ("02","Meeting room",box(208.57,7.7,213.56,15.8),"=(211.06,8.85)"),
                 ("03","Office",box(215.25,3.7,218.7,7.7),None),
                 ("07","Office",box(213.61,0.75,218.7,3.6),None),("08","Office",box(208.61,0.75,213.51,3.6),None),
                 ("09","Office",unary_union([box(202.6,0.75,208.51,3.6),box(202.6,3.6,206.7,5.65)]),(204.6,2.2)),
                 ("10","Office",box(202.6,5.75,206.7,10.7),None),("11","Office",box(202.6,10.8,206.7,15.8),None),
                 ("13","Open area",box(206.8,3.7,215.15,7.6),(210.9,5.0))]
        names = {"05":"Storage","06":"Storage"}
    PIECES = furn.furniture(v)
    rooms += [("04","Server",box(220.9,15.53,222.0,17.76),"=(221.45,16.25)"),
              ("05",names["05"],box(218.81,10.72,221.68,13.52),None),
              ("06",names["06"],box(218.81,8.09,221.68,10.62),None)]
    THICK = box(218.42,15.39,220.85,16.0) if v in "023" else None
    walls_poly = unary_union([p.poly for p in P] + ([THICK] if THICK else []))
    AREA, rest, rest_a = tiled_areas(rooms, P, D, THICK)
    if rest_a > 0.05:
        rooms.append(("14", "Entrance, corridor", rest, None))
        AREA.update(round_to_total({**{k: a for k, a in AREA.items() if k != "04"}, "14": rest_a}, LABEL_AREA))
    labels = []
    for n, name, g, at in rooms:
        a = AREA[n]
        fixed = isinstance(at, str)
        if fixed: at = eval(at[1:])
        busy = unary_union([q.poly for q in PIECES if q.poly.intersects(g.buffer(0.3))] + [d.swing for d in D if d.swing.intersects(g)] + [g.exterior.buffer(0.25), walls_poly, COLS])
        x0,y0,x1,y1 = g.bounds
        cand = [Point(x0+0.6+i*0.15, y0+0.4+j*0.15) for i in range(int((x1-x0-1.2)/0.15)+1) for j in range(int((y1-y0-0.8)/0.15)+1)]
        cand = [c for c in cand if g.buffer(-0.3).contains(c) and FREE.contains(c)] or [g.representative_point()]
        best = max(cand, key=lambda c: min(busy.distance(c), 1.2) - 0.05*Point(at or (g.centroid.x, g.centroid.y)).distance(c))
        if not fixed: at = (best.x, best.y)
        labels.append((at[0], at[1], f"{n}  {name}", round(a, 1)))
    return P, D, DEMO, PIECES, labels, THICK

TITLES = {"0":"Concept 1 · kitchen beside the meeting room",
          "1":"Concept 1 · small kitchen, thick wall removed",
          "2":"Concept 1 · small kitchen, step-in lobby",
          "3":"Concept 2 · open space with kitchenette"}

class TenantSheet(sheet.Sheet):
    def __init__(self, v):
        self.v = v
        self.P, self.D, self.DEMO, self.PIECES, self.L, self.THICK = build(v)
        fm = copy.deepcopy(FM)
        # the owner's plan shows the wall at 219.2-220.1 closed: drop the DWG door swing there
        fm["door_swings"] = [s for s in fm["door_swings"] if not (abs(s[0]-219.186) < 0.05 and abs(s[1]-15.489) < 0.05)]
        if v == "1":   # demolished: DWG wall east of the column
            fm["walls"] = [w for w in fm["walls"] if not box(219.07,15.3,220.72,15.55).contains(Polygon(w["outer"]))]
        ctx = NS(partitions=self.P, doors=self.D, rooms=[], pieces=self.PIECES, unit=CTX.unit)
        super().__init__(building, fm, layout=ctx, title_suffix=" · tenant layout", reference=f"Tenant 1 · west wing · {TITLES[v]}")
    def furniture(self):
        if self.THICK is not None:   # existing thick wall at the kitchen, as on the owner's plan
            self.poly(list(self.THICK.exterior.coords[:-1]), sheet.INK)
        for p in self.P:
            if p.existing: self.line(p.a, p.b, sheet.INK, 1.1)
            else: self.line(p.a, p.b, sheet.NEW, 0.1 * self.k)
        for s in self.DEMO:
            a, b = s.coords[0], s.coords[-1]
            self.line(a, b, sheet.GREY, 1.0, 'stroke-dasharray="3 2"')
        for d in self.D:
            self.poly(d.swing.exterior.coords[:-1], "none", sheet.INK, 0.35)
        fills = {"counter":"#e3e5e4","tall":"#c9cdcb","shelf":"#e3e5e4","cabinet":"#e3e5e4","rack":"#c9cdcb"}
        for q in sorted(self.PIECES, key=lambda q: q.kind != "chair"):
            self.poly(list(q.poly.exterior.coords[:-1]), fills.get(q.kind, "#ffffff"), sheet.INK, 0.4)
            if q.kind == "chair" and q.facing:
                c = q.poly.centroid; x0,y0,x1,y1 = q.poly.bounds; h = (x1-x0)/2
                bx, by = c.x - q.facing[0]*h, c.y - q.facing[1]*h
                tx, ty = -q.facing[1]*h*.8, q.facing[0]*h*.8
                self.line((bx-tx,by-ty),(bx+tx,by+ty), sheet.INK, 1.1)
        self.room_labels = [l for l in self.L if not (self.v in "12" and l[2].startswith("03"))]
        for l in self.L:
            if self.v in "12" and l[2].startswith("03"):      # 1.3 m clear: name runs along the galley
                self.text(self.X(219.40), self.Y(18.1), l[2], "tiny", rot=-90, extra='font-weight="600"')
                self.text(self.X(219.40) + 7, self.Y(18.1), f"{l[3]:.1f} m²", "tiny grey", rot=-90)
    def band(self, spans):
        super().band(spans)
        y = 664.0; facts = 3
        yy = y + 44 + facts * 18 + 6
        self.o.append(f'<line x1="822" y1="{yy+47:.1f}" x2="846" y2="{yy+47:.1f}" stroke="{sheet.GREY}" stroke-width="1" stroke-dasharray="3 2"/>')
        self.text(852, yy + 50, "Wall removed", "small", "start")

def works_for(s):
    L = lambda ps: round(sum(math.dist(p.a, p.b) for p in ps), 1)
    return lambda ctx: {"demolished_m": round(sum(g.length for g in s.DEMO), 1), "new_walls_m": L([p for p in s.P if not p.existing]),
                        "new_glass_m": 0.0, "existing_walls_kept_m": L([p for p in s.P if p.existing])}

if __name__ == "__main__":
    out = sys.argv[1]
    for v in "0123":
        s = TenantSheet(v)
        layout.works = works_for(s)
        svg = s.svg()
        for x in s.L: print(v, x[2], x[3])
        sheet.to_pdf([svg], __import__("pathlib").Path(f"{out}/tenant_1_west_sheet_{v}.pdf"), __import__("pathlib").Path(f"{out}/tenant_1_west_sheet_{v}_"))
