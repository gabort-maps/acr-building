"""Furniture for the four tenant-1 versions, placed by hand to ergonomic clearances, then checked.

Standards used: desk 1.6 x 0.8 (executive 1.8 x 0.8), 1.0 m chair zone behind a desk, chair 0.5 x 0.5,
0.8 m per seat at a meeting table and >= 1.2 m behind seated rows where people pass, 1.2 m in front of a
kitchen counter, 1.0 m aisles between shelving. Desks stand at right angles to the window (light from the side)
and the sitter faces the door where the room allows it.
"""
from shapely.geometry import box, Point, Polygon
from types import SimpleNamespace as NS

def P(kind, g, facing=None, solid=True): return NS(kind=kind, poly=g, facing=facing, solid=solid)
def chair(cx, cy, f, s=0.5): return P("chair", box(cx-s/2, cy-s/2, cx+s/2, cy+s/2), f)
def table(x0,y0,x1,y1): return P("table", box(x0,y0,x1,y1))
def desk(x0,y0,x1,y1): return P("desk", box(x0,y0,x1,y1))
def round_table(cx,cy,r): return P("table", Point(cx,cy).buffer(r, 32))
def low(x0,y0,x1,y1): return P("cabinet", box(x0,y0,x1,y1))
def shelf(x0,y0,x1,y1): return P("shelf", box(x0,y0,x1,y1))
def counter(x0,y0,x1,y1): return P("counter", box(x0,y0,x1,y1))
def tall(x0,y0,x1,y1): return P("tall", box(x0,y0,x1,y1))
E,W,N,S = (1,0),(-1,0),(0,1),(0,-1)

def office_c(y0):            # rooms 10/11 on side C: window on the sitter's left, facing the door corner
    return [desk(203.2,y0+2.05,204.8,y0+2.85), chair(204.0,y0+1.5,N),
            chair(203.6,y0+3.3,S), chair(204.4,y0+3.3,S), low(206.2,y0+0.45,206.65,y0+2.05)]

def common(v):
    f = []
    f += office_c(5.75) + office_c(10.80)                                   # 10, 11
    f += [desk(216.0,1.3,216.8,2.9), chair(217.3,2.1,W), chair(215.55,1.7,E), chair(215.55,2.5,E),
          low(218.08,1.15,218.53,2.75)]                                       # 07: faces its door
    f += [desk(210.2,1.3,211.0,2.9), chair(209.7,2.1,E), chair(211.45,1.7,W), chair(211.45,2.5,W),
          low(208.7,1.15,209.15,2.75)]                                       # 08: faces its door
    f += [desk(204.2,3.0,205.0,4.8), chair(203.7,3.9,E), low(202.8,3.2,203.25,4.6),
          chair(205.45,3.45,W), chair(205.45,4.35,W),
          round_table(206.6,1.95,0.5), chair(206.6,2.75,S), chair(206.6,1.15,N), chair(207.4,1.95,W), chair(205.8,1.95,E)]   # 09
    f += [shelf(221.13,10.8,221.63,13.45), shelf(219.06,10.77,221.08,11.27), shelf(218.86,11.32,219.36,12.9)]   # 05 storage
    f += [P("rack", box(221.35,16.7,221.95,17.7))]                           # 04 server rack
    if v == "3":
        f += [shelf(221.13,8.15,221.63,10.55), shelf(218.9,8.2,221.08,8.7), shelf(219.95,10.07,221.08,10.57)]  # 06 storage
    else:
        f += [desk(221.05,8.9,221.55,9.9), chair(220.65,9.4,E), P("chair", box(219.0,8.2,219.75,8.95), N)]      # 06 phone room
    return f

def kitchen_galley(v):        # 1.9 m wide: one run along the core wall, 1.3 m clear in front
    return [counter(220.1,16.6,220.7,19.7), tall(220.1,19.7,220.7,20.4)]

def furniture(v):
    f = common(v)
    if v in "012":
        # 01 office: executive desk facing the door, two visitors, round table for four, low cabinet
        f += [desk(203.7,16.6,204.5,18.4), chair(203.2,17.5,E), chair(204.95,17.05,W), chair(204.95,17.95,W),
              round_table(206.4,19.3,0.55), chair(206.4,20.15,S), chair(206.4,18.45,N), chair(207.25,19.3,W), chair(205.55,19.3,E),
              low(207.9,17.0,208.35,18.6)]
        # 12 storage: shelves on three walls, one double-sided rack, aisles 1.0 m or more
        f += [shelf(208.9,11.2,209.4,15.3), shelf(209.6,15.0,212.9,15.5), shelf(212.85,12.3,213.35,14.8),
              shelf(210.6,11.8,211.6,14.0)]
        # 13 open office: a bench of six between the columns, a bench of four at right angles to the atrium glazing
        for x in (208.7, 210.3, 211.9):
            f += [desk(x,7.1,x+1.6,7.9), desk(x,7.9,x+1.6,8.7), chair(x+0.8,6.55,N), chair(x+0.8,9.25,S)]
        for x in (215.3, 216.9):
            f += [desk(x,5.0,x+1.6,5.8), desk(x,5.8,x+1.6,6.6), chair(x+0.8,4.45,N), chair(x+0.8,7.15,S)]
        # 02 meeting room
        if v == "0":
            x0, n = 209.75, 6
        else:
            x0, n = 210.0, 7
        L = n * 0.8
        f += [table(x0,17.75,x0+L,18.95), low(208.6,17.4,209.05,19.3)]
        for i in range(n):
            f += [chair(x0+0.4+0.8*i,17.35,N), chair(x0+0.4+0.8*i,19.35,S)]
        f += [chair(x0+L+0.4,18.35,W)]
        if v in "12":
            f += [low(218.15,17.6,218.6,19.6)]                               # sideboard for coffee and catering
        # 03 kitchen
        if v == "0":
            f += [counter(220.1,16.6,220.7,19.7), tall(220.1,19.7,220.7,20.4), table(217.35,17.8,218.25,19.6)]
            for y in (18.1,18.7,19.3):
                f += [chair(217.0,y,E), chair(218.6,y,W)]
        else:
            f += kitchen_galley(v)
    else:
        # 01 open space: three benches of four at right angles to side A, between the pillars
        for x in (204.05, 209.25, 213.65):     # 0.65 m towards side C; 0.48 m left behind the window-side chairs
            for y in (17.3, 18.9):
                f += [desk(x,y,x+0.8,y+1.6), desk(x+0.8,y,x+1.6,y+1.6), chair(x-0.45,y+0.8,E), chair(x+2.05,y+0.8,W)]
        # kitchenette along the core wall and a table for four
        f += [counter(220.1,16.6,220.7,19.7), tall(220.1,19.7,220.7,20.4), P("table", box(218.5,17.2,218.9,19.6))]   # bar, 0.4 m deep, parallel to the counter, 1.2 m clear between them
        for y in (17.5, 18.1, 18.7, 19.3):                      # high stools facing the counter, backs to the desks 1.6 m away
            f += [P("stool", Point(218.15,y).buffer(0.2, 24))]
        # 02 meeting room inside A+B: table for 13, screen wall at the south end
        f += [table(210.46,9.35,211.66,14.15), low(209.8,7.72,212.3,8.17)]
        for i in range(6):
            y = 9.75 + 0.8*i
            f += [chair(209.95,y,E), chair(212.17,y,W)]
        f += [chair(211.06,14.6,S)]
        # 03 office on the atrium side: faces its door, glazing on the right
        f += [desk(216.2,5.0,217.8,5.8), chair(217.0,4.5,N), chair(216.6,6.25,S), chair(217.4,6.25,S),
              low(215.3,4.0,215.75,5.6)]
        # 13 open area: a breakout table for six
        f += [table(210.05,5.65,212.05,6.55)]
        for x in (210.4,211.05,211.7):
            f += [chair(x,6.9,S), chair(x,5.3,N)]
    return f
