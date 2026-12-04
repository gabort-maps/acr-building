"""Offer sheets: one A3 landscape page per floor at a true scale, as vector PDF.

Every figure printed on a sheet is computed here from the floor model: areas
from the outlines drawn in the area diagram, dimensions from the geometry.
"""
from __future__ import annotations

import json
import math
import subprocess
from html import escape
from pathlib import Path

from shapely.geometry import LineString, Point, Polygon, box
from shapely.ops import unary_union

from . import model

ROOT = model.ROOT
PAGE_W, PAGE_H = 1190.55, 841.89            # A3 landscape in points
PLAN = (150.0, 150.0, 1090.0, 640.0)        # where the plan may sit (leaves room for dimension chains)
INK, GREY, LIGHT, CORE, TERR, GLASS = "#262b29", "#8c918f", "#c9cdcb", "#edebe6", "#f3f2ee", "#6fa5d8"
NEW = "#b8402a"
CSS = f"""
text{{font-family:Inter,Helvetica,Arial,sans-serif;fill:{INK}}}
.dim{{font-size:7px}}.cap{{font-size:7.5px;font-weight:600;letter-spacing:1.6px}}.big{{font-size:15px;font-weight:300}}
.note{{font-size:6px;fill:{GREY};letter-spacing:1.2px}}.sub{{font-size:5.5px;fill:{GREY}}}.h{{font-size:6.5px;font-weight:600;letter-spacing:1.8px;fill:#5d6361}}
.title{{font-size:30px;font-weight:300}}.body{{font-size:11px}}.small{{font-size:6.5px;fill:#5d6361}}.tiny{{font-size:5.5px}}
.grey{{fill:{GREY}}}
"""


class SheetError(Exception):
    pass


def mm(metres: float, step: int = 1) -> str:
    v = int(round(metres * 1000 / step) * step)
    return f"{v:,}".replace(",", " ")


def _spread(cuts, gap=0.6):
    """Drop interior chain points that sit closer than gap to the previous one."""
    out = [cuts[0]]
    for v in cuts[1:-1]:
        if v - out[-1] >= gap and cuts[-1] - v >= gap:
            out.append(v)
    return out + [cuts[-1]]


def _cluster(values, tol=0.8):
    out = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


class Sheet:
    def __init__(self, building: dict, fm: dict, layout=None, title_suffix: str = "", reference: str = ""):
        self.b, self.fm, self.layout = building, fm, layout
        self.scale = building["sheet"]["scale"]
        self.k = 1000 / self.scale * 72 / 25.4
        self.units = [(u, Polygon(u["polygon"]["outer"])) for u in fm["units"]]
        self.terraces = [(t, Polygon(t["polygon"])) for t in fm["terraces"]]
        self.fp = Polygon(fm["footprint"]["outer"])
        # Dimensions and placement follow what is let: units and terraces.
        self.extent = unary_union([p for _, p in self.units] + [p for _, p in self.terraces])
        x0, y0, x1, y1 = unary_union([self.extent, self.fp]).bounds
        w, h = (x1 - x0) * self.k, (y1 - y0) * self.k
        if w > PLAN[2] - PLAN[0] or h > PLAN[3] - PLAN[1]:
            raise SheetError(f"floor {fm['floor']} is {x1 - x0:.1f} x {y1 - y0:.1f} m and does not fit A3 at 1:{self.scale}")
        self.ox = PLAN[0] + (PLAN[2] - PLAN[0] - w) / 2 - x0 * self.k
        self.oy = PLAN[1] + (PLAN[3] - PLAN[1] - h) / 2 + y1 * self.k
        self.o = []
        self.room_labels = []
        self.title = fm["name"] + title_suffix
        self.reference = reference

    # ------------------------------------------------------------ helpers
    def X(self, x): return round(self.ox + x * self.k, 2)
    def Y(self, y): return round(self.oy - y * self.k, 2)
    def pts(self, coords): return " ".join(f"{self.X(x)},{self.Y(y)}" for x, y in coords)

    def poly(self, coords, fill="none", stroke="none", sw=0.0, extra=""):
        self.o.append(f'<polygon points="{self.pts(coords)}" fill="{fill}" stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def line(self, a, b, stroke=INK, sw=0.35, extra=""):
        self.o.append(f'<line x1="{self.X(a[0])}" y1="{self.Y(a[1])}" x2="{self.X(b[0])}" y2="{self.Y(b[1])}" stroke="{stroke}" stroke-width="{sw}" {extra}/>')

    def text(self, x, y, s, cls, anchor="middle", rot=None, extra=""):
        tr = f' transform="rotate({rot} {x:.1f} {y:.1f})"' if rot is not None else ""
        self.o.append(f'<text x="{x:.1f}" y="{y:.1f}" class="{cls}" text-anchor="{anchor}"{tr} {extra}>{escape(s)}</text>')

    def raw_line(self, x1, y1, x2, y2, sw=0.35, stroke=INK):
        self.o.append(f'<line x1="{x1:.2f}" y1="{y1:.2f}" x2="{x2:.2f}" y2="{y2:.2f}" stroke="{stroke}" stroke-width="{sw}"/>')

    def spaced(self, s):  # letter-spaced capitals read as a label
        return s.upper()

    # --------------------------------------------------------------- plan
    def plan(self):
        fm = self.fm
        for t, p in self.terraces:
            self.poly(p.exterior.coords[:-1], TERR, LIGHT, 1.4)
        if fm.get("core"):
            self.poly(fm["core"]["polygon"], CORE)
        near = self.fp.buffer(1.5)
        within = self.fp.buffer(0.3)
        for a, b in fm["core_lines"]:
            if within.contains(LineString([a, b])):
                self.line(a, b, GREY, 0.3)
        edge = self.fp.exterior
        for a, b in fm["windows"]:
            seg = LineString([a, b])
            crossing = seg.intersects(edge) and min(edge.distance(Point(a)), edge.distance(Point(b))) > 0.3
            inside = self.fp.buffer(0.3).contains(seg)
            if not crossing and inside:                           # tick marks across the facade are drafting aids
                self.line(a, b, GREY, 0.3)
        for cx, cy, r, a0, a1 in fm["door_swings"]:
            if 0.5 <= r <= 1.3 and near.contains(Point(cx, cy)):
                if a1 < a0:
                    a1 += 360
                p0 = (cx + r * math.cos(math.radians(a0)), cy + r * math.sin(math.radians(a0)))
                p1 = (cx + r * math.cos(math.radians(a1)), cy + r * math.sin(math.radians(a1)))
                R = r * self.k
                self.o.append(f'<path d="M{self.X(cx)},{self.Y(cy)} L{self.X(p0[0])},{self.Y(p0[1])} A{R:.2f},{R:.2f} 0 0 0 {self.X(p1[0])},{self.Y(p1[1])}" fill="none" stroke="{INK}" stroke-width="0.35"/>')
        for w in fm["walls"]:
            self.poly(w["outer"], INK)
        for c in fm["columns"]:
            self.poly(c["polygon"]["outer"], INK)
        if self.layout is not None:
            self.furniture()
        self.labels()

    def furniture(self):
        ctx = self.layout
        for p in ctx.partitions:                               # existing walls thin and black; new work in colour
            if p.existing:
                self.line(p.a, p.b, INK, 1.1)
            elif p.wall == "GW":
                self.line(p.a, p.b, GLASS, 1.6)
            else:
                self.line(p.a, p.b, NEW, 0.1 * self.k if p.wall == "PW" else 0.14 * self.k)
        for d in ctx.doors:
            if d.swing is not None:
                self.poly(d.swing.exterior.coords[:-1], "none", INK, 0.35)
            else:
                dx, dy = d.b[0] - d.a[0], d.b[1] - d.a[1]
                self.line((d.a[0] + dx * .5, d.a[1] + dy * .5), (d.b[0] + dx * .45, d.b[1] + dy * .45), GLASS, 2.2, 'stroke-linecap="round"')
        fills = {"counter": "#e3e5e4", "tall": "#c9cdcb", "shelf": "#e3e5e4", "booth": "#e3e5e4", "pedestal": "#e3e5e4",
                 "divider": INK, "shower": "#e3eef5"}
        for r in ctx.rooms:                                    # room name and its measured area
            if r.label:
                x0, y0, x1, y1 = r.rect.bounds
                busy = unary_union([q.poly for q in ctx.pieces if q.poly.intersects(r.rect)]
                                   + [d.swing for d in ctx.doors if d.swing is not None and d.swing.intersects(r.rect)]
                                   + [r.rect.exterior.buffer(0.25)])
                pts_ = [(x0 + 0.8 + i * 0.3, y0 + 0.4 + j * 0.3) for i in range(int((x1 - x0 - 1.6) / 0.3) + 1) for j in range(int((y1 - y0 - 0.8) / 0.3) + 1)]
                px, py = max(pts_, key=lambda p: (round(busy.distance(Point(p)), 2), -p[0], -p[1])) if pts_ else ((x0 + x1) / 2, (y0 + y1) / 2)
                self.room_labels.append((px, py, r.label + (" (existing)" if r.existing and "annex" not in r.label and r.label != "Existing room" else ""), r.area))
        for p in sorted((q for q in ctx.pieces if q.kind != "aisle"), key=lambda q: q.kind not in ("chair", "armchair")):
            coords = list(p.poly.exterior.coords[:-1])
            self.poly(coords, fills.get(p.kind, "#ffffff"), INK, 0.4)
            if p.facing and len(coords) == 4:
                c = p.poly.centroid
                half = math.dist(coords[0], coords[1]) / 2
                bx, by = c.x - p.facing[0] * half, c.y - p.facing[1] * half
                tx, ty = -p.facing[1] * half * .8, p.facing[0] * half * .8
                self.line((bx - tx, by - ty), (bx + tx, by + ty), INK, 1.1)

    def label_point(self, poly):
        if self.layout is None:
            p = poly.buffer(-1.5).centroid if not poly.buffer(-1.5).is_empty else poly.centroid
            return (p.x, p.y) if poly.contains(p) else poly.representative_point().coords[0]
        busy = unary_union([q.poly for q in self.layout.pieces] + [w.poly for w in self.layout.partitions]
                           + [w for w in (Polygon(x["outer"]) for x in self.fm["walls"]) if w.intersects(poly)])
        inner = poly.buffer(-0.8)
        x0, y0, x1, y1 = poly.bounds
        best = max(((busy.distance(Point(x0 + i * 0.5, y0 + j * 0.5)), -i, -j, x0 + i * 0.5, y0 + j * 0.5)
                    for i in range(int((x1 - x0) / 0.5) + 1) for j in range(int((y1 - y0) / 0.5) + 1)
                    if inner.contains(Point(x0 + i * 0.5, y0 + j * 0.5))), default=None)
        return (best[3], best[4]) if best else poly.representative_point().coords[0]

    def labels(self):
        for u, p in self.units:
            x, y = self.label_point(p)
            if self.layout is None:
                self.text(self.X(x), self.Y(y) - 4, self.spaced(u["name"]), "cap")
                self.text(self.X(x), self.Y(y) + 13, f"{u['area_label_m2']} m²", "big")
            else:
                if not self.layout.unit.equals(p):
                    c = p.buffer(-1.5).centroid
                    x, y = c.x, c.y
                self.text(self.X(x), self.Y(y) + 2, f"{u['area_label_m2']} m²", "dim grey")    # areas only, small and grey
        for px, py, name, area in self.room_labels:
            self.text(self.X(px), self.Y(py) - 1, name, "tiny", extra='font-weight="600"')
            self.text(self.X(px), self.Y(py) + 6, f"{area:.1f} m²", "tiny grey")
        for t, p in self.terraces:
            c = p.buffer(-1.0).representative_point() if not p.buffer(-1.0).is_empty else p.representative_point()
            self.text(self.X(c.x), self.Y(c.y) - 3, self.spaced(t["name"]), "note")
            self.text(self.X(c.x), self.Y(c.y) + 8, f"{t['area_label_m2']} m²", "body grey")
        for n in self.fm["notes"]:
            x, y = self.X(n["at"][0]), self.Y(n["at"][1])
            if n.get("text"):
                self.text(x, y, self.spaced(n["text"]), "note" if n["text"] != "WC" else "dim", extra='font-weight="600"' if n["text"] == "WC" else "")
            if n.get("sub"):
                self.text(x, y + (8 if n.get("text") else 0), n["sub"], "sub")

    # ---------------------------------------------------------- dimensions
    def chain_h(self, xs, y_pt, step=1):
        """Horizontal dimension chain at sheet height y_pt through drawing x positions."""
        self.raw_line(self.X(xs[0]) - 4, y_pt, self.X(xs[-1]) + 4, y_pt)
        for x in xs:
            px = self.X(x)
            self.raw_line(px, y_pt - 5, px, y_pt + 16, 0.25)
            self.raw_line(px - 3, y_pt + 3, px + 3, y_pt - 3, 0.5)
        for a, b in zip(xs, xs[1:]):
            self.text((self.X(a) + self.X(b)) / 2, y_pt - 4, mm(b - a, step), "dim")

    def chain_v(self, ys, x_pt, step=1, side=-1):
        self.raw_line(x_pt, self.Y(ys[0]) + 4, x_pt, self.Y(ys[-1]) - 4)
        for y in ys:
            py = self.Y(y)
            self.raw_line(x_pt - 5 * side * -1, py, x_pt + 16 * side * -1, py, 0.25)
            self.raw_line(x_pt - 3, py + 3, x_pt + 3, py - 3, 0.5)
        for a, b in zip(ys, ys[1:]):
            cy = (self.Y(a) + self.Y(b)) / 2
            self.text(x_pt + 6 * side, cy, mm(b - a, step), "dim", rot=-90)

    def column_lines(self):
        cols = [c["centre"] for c in self.fm["columns"] if self.fp.buffer(0.2).contains(Point(c["centre"]))]
        x0, y0, x1, y1 = self.fp.bounds
        top = _cluster([c[0] for c in cols if c[1] > y1 - 1.2])
        left = _cluster([c[1] for c in cols if c[0] < x0 + 1.2])
        right = _cluster([c[1] for c in cols if c[0] > x1 - 1.2])
        return top, left, right

    def column_spacing(self):
        """Centre-to-centre distances between neighbouring lines of free-standing columns, both ways."""
        out = []
        for _, p in self.units:
            cols = [c["centre"] for c in self.fm["columns"]
                    if p.contains(Point(c["centre"])) and p.exterior.distance(Point(c["centre"])) > 1.5]
            for axis in (0, 1):
                lines = _cluster([c[axis] for c in cols])
                out += [b - a for a, b in zip(lines, lines[1:]) if 2.5 <= b - a <= 9.0]
        return out

    def dimensions(self):
        x0, y0, x1, y1 = self.extent.bounds
        top, left, right = self.column_lines()
        spans = []
        ty = self.Y(y1)
        self.chain_h([x0, x1], ty - 62)
        if len(top) >= 3:                                   # column centres, rounded to 10 mm
            self.chain_h(top, ty - 32, 10)
            spans += [b - a for a, b in zip(top, top[1:])]
        else:                                               # no column row: chain through the parts of the floor
            cuts = sorted({round(v, 3) for _, p in self.units + self.terraces for v in (p.bounds[0], p.bounds[2])})
            self.chain_h(_spread(cuts), ty - 32)
        lx, rx = self.X(x0), self.X(x1)
        self.chain_v([y0, y1], lx - 62)
        if len(left) >= 3:
            self.chain_v(left, lx - 32, 10)
            spans += [b - a for a, b in zip(left, left[1:])]
        else:
            cuts = sorted({round(v, 3) for _, p in self.units + self.terraces for v in (p.bounds[1], p.bounds[3])})
            self.chain_v(_spread(cuts), lx - 32)
        if len(right) >= 3:
            self.chain_v(right, rx + 32, 10, side=1)
            spans += [b - a for a, b in zip(right, right[1:])]
        return spans

    # ---------------------------------------------------------- title band
    def north(self):
        cx, cy, r = 1120.0, 118.0, 16.0
        a = math.radians(self.b["north_angle_deg"])
        dx, dy = math.cos(a), -math.sin(a)
        self.o.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{INK}" stroke-width="0.6"/>')
        tip = (cx + dx * r, cy + dy * r)
        tail = (cx - dx * r, cy - dy * r)
        self.raw_line(tail[0], tail[1], tip[0], tip[1], 0.6)
        l = (tip[0] - dx * 9 - dy * 3.5, tip[1] - dy * 9 + dx * 3.5)
        rr = (tip[0] - dx * 9 + dy * 3.5, tip[1] - dy * 9 - dx * 3.5)
        self.o.append(f'<polygon points="{tip[0]:.1f},{tip[1]:.1f} {l[0]:.1f},{l[1]:.1f} {rr[0]:.1f},{rr[1]:.1f}" fill="{INK}"/>')
        self.text(cx + dx * (r + 10), cy + dy * (r + 10) + 2.5, "N", "cap")

    def diagram(self, x_left, y_top, poly, unit, box_w=112.0, box_h=96.0):
        """The unit outline with every edge length, so the area can be recomputed from the sheet."""
        bx0, by0, bx1, by1 = poly.bounds
        s = min(box_w / (bx1 - bx0), box_h / (by1 - by0))
        w = (bx1 - bx0) * s
        PX = lambda x: x_left + (x - bx0) * s
        PY = lambda y: y_top + (by1 - y) * s
        ring = list(poly.exterior.coords)
        if not poly.exterior.is_ccw:
            ring.reverse()
        self.o.append('<polygon points="' + " ".join(f"{PX(x):.1f},{PY(y):.1f}" for x, y in ring[:-1])
                      + f'" fill="#f1f2ee" stroke="{INK}" stroke-width="0.6"/>')
        short = []
        for a, b in zip(ring, ring[1:]):
            length = math.dist(a, b)
            if length < 1.3:
                short.append(mm(length))
                continue
            nx, ny = (b[1] - a[1]) / length, -(b[0] - a[0]) / length      # outward for a counter-clockwise ring
            mx, my = PX((a[0] + b[0]) / 2) + nx * 6, PY((a[1] + b[1]) / 2) - ny * 6
            if abs(nx) > abs(ny):
                self.text(mx + (4 if nx > 0 else -1), my, mm(length), "tiny", rot=-90)
            else:
                self.text(mx, my + (5 if ny < 0 else 0), mm(length), "tiny")
        c = poly.buffer(-1.0).centroid if not poly.buffer(-1.0).is_empty else poly.centroid
        self.text(PX(c.x), PY(c.y) - 2, self.spaced(unit["name"]), "note", extra=f'fill="{INK}" font-weight="600"')
        self.text(PX(c.x), PY(c.y) + 11, f"{unit['area_label_m2']} m²", "body")
        return w, short

    def band(self, spans):
        b, fm = self.b, self.fm
        y = 664.0
        self.raw_line(60, y, PAGE_W - 60, y, 0.5, GREY)
        self.text(60, y + 30, self.spaced(b["name"]), "cap", "start")
        size = min(30.0, 270 / (0.5 * len(self.title)))          # long titles shrink to stay clear of the diagram
        self.text(60, y + 68, self.title, "title", "start", extra=f'style="font-size:{size:.1f}px"')
        self.text(60, y + 92, b["address"], "small", "start")
        if self.reference:
            self.text(60, y + 104, self.reference, "small", "start")

        self.text(335, y + 22, "LETTABLE AREA · DIAGRAM", "h", "start")
        x, shorts = 350.0, []
        for u, p in self.units:
            w, short = self.diagram(x, y + 38, p, u)
            if short:
                shorts.append(f"{u['name'].lower()}: short edges {', '.join(short)}")
            x += w + 42
        for i, s in enumerate(shorts):
            self.text(350, y + 160 + i * 7, s, "tiny", "start")

        self.text(650, y + 22, "LETTABLE AREA", "h", "start")
        yy = y + 44
        for u, _ in self.units:
            self.text(650, yy, f"{u['name']} {u['area_label_m2']} m²", "body", "start")
            yy += 18
        total = sum(u["area_label_m2"] for u, _ in self.units)
        self.text(650, yy, f"Total {total} m²", "body", "start", extra='font-weight="600"')
        yy += 16
        if self.terraces:
            name = "Roof terraces" if any("roof" in t["name"].lower() for t, _ in self.terraces) else "Terraces"
            self.text(650, yy + 6, f"{name} {' + '.join(str(t['area_label_m2']) for t, _ in self.terraces)} m²", "body", "start")
            yy += 20
        self.text(650, yy + 2, b["sheet"]["area_basis"], "tiny", "start")
        if self.terraces:
            self.text(650, yy + 10, b["sheet"]["terrace_basis"], "tiny", "start")

        self.text(822, y + 22, "BUILDING", "h", "start")
        facts = []
        if fm.get("clear_height_m"):
            facts.append(f"Clear height {fm['clear_height_m']['value']} m")
        grid = self.column_spacing()
        if grid:
            facts.append(f"Column spacing {min(grid):.1f}–{max(grid):.1f} m")
        if fm.get("core_note"):
            facts.append(fm["core_note"])
        for i, f in enumerate(facts):
            self.text(822, y + 44 + i * 18, f, "body", "start")
        if self.layout is not None and any(p.existing for p in self.layout.partitions):
            from .layout import works
            w = works(self.layout)
            yy = y + 44 + len(facts) * 18 + 6
            self.raw_line(822, yy - 3, 846, yy - 3, 1.1)
            self.text(852, yy, f"Existing wall, kept · {w['existing_walls_kept_m']:.1f} m", "small", "start")
            self.raw_line(822, yy + 9, 846, yy + 9, 2.2, NEW)
            self.text(852, yy + 12, f"New wall · {w['new_walls_m'] - w['new_glass_m']:.1f} m", "small", "start")
            self.raw_line(822, yy + 21, 846, yy + 21, 1.6, GLASS)
            self.text(852, yy + 24, f"New glass wall · {w['new_glass_m']:.1f} m", "small", "start")
            self.text(822, yy + 38, f"Demolition {w['demolished_m']:.0f} m", "small", "start", extra='font-weight="600"')

        self.text(1010, y + 22, f"SCALE 1:{self.scale} ON A3", "h", "start")
        sy, sx = y + 46, 1010.0
        for i, (a, c) in enumerate(((0, 1), (1, 2), (2, 5))):
            self.o.append(f'<rect x="{sx + a * self.k:.2f}" y="{sy}" width="{(c - a) * self.k:.2f}" height="3.4" fill="{INK if i % 2 == 0 else "#fff"}" stroke="{INK}" stroke-width="0.4"/>')
        for v, lab in ((0, "0"), (1, "1"), (2, "2"), (5, "5 m")):
            self.text(sx + v * self.k, sy + 15, lab, "small", "middle" if v < 5 else "start")
        self.text(1010, y + 88, b["sheet"]["disclaimer"], "small", "start")

    def svg(self) -> str:
        self.plan()
        spans = self.dimensions()
        self.north()
        self.band(spans)
        return (f'<svg xmlns="http://www.w3.org/2000/svg" width="420mm" height="297mm" viewBox="0 0 {PAGE_W} {PAGE_H}">'
                f"<style>{CSS}</style><rect width='{PAGE_W}' height='{PAGE_H}' fill='#fff'/>" + "\n".join(self.o) + "</svg>")


def to_pdf(svgs: list[str], pdf: Path, png_prefix: Path | None = None):
    html = pdf.with_suffix(".html")
    html.write_text("<!doctype html><meta charset='utf-8'><style>@page{size:420mm 297mm;margin:0}body{margin:0}"
                    "svg{display:block;page-break-after:always}</style>" + "".join(svgs))
    script = (
        "const {chromium}=require('playwright');(async()=>{const [h,pdf,png]=process.argv.slice(1);"
        "const b=await chromium.launch();const p=await b.newPage({viewport:{width:1588,height:1123},deviceScaleFactor:1.5});"
        "await p.goto('file://'+h);await p.evaluate(()=>document.fonts.ready);"
        "await p.pdf({path:pdf,width:'420mm',height:'297mm',printBackground:true});"
        "if(png){const s=await p.$$('svg');for(let i=0;i<s.length;i++)await s[i].screenshot({path:png+i+'.png'});}"
        "await b.close();})();"
    )
    subprocess.run(["node", "-e", script, str(html), str(pdf)] + ([str(png_prefix)] if png_prefix else []), check=True, cwd="/")
    html.unlink()


def offer_set(building_id: str) -> Path:
    building = model.load_building(building_id)
    out = ROOT / "buildings" / building_id / "out"
    svgs = [Sheet(building, json.loads((out / f"floor_{f['id']}.json").read_text())).svg() for f in building["floors"]]
    target = out / "sheets"
    target.mkdir(exist_ok=True)
    pdf = target / f"{building_id.upper()}_offer_plans_all_floors.pdf"
    to_pdf(svgs, pdf, target / "offer_")
    return pdf


def layout_sheet(building: dict, fm: dict, ctx, reference: str, pdf: Path):
    svg = Sheet(building, fm, layout=ctx, title_suffix=" · office layout", reference=reference).svg()
    to_pdf([svg], pdf, pdf.with_suffix(""))
    return pdf
