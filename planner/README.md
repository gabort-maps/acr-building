# planner

Turns construction drawings (DWG) into offer sheets, furnished layouts and 3D
views without manual drafting. Nothing is generated: every number in an output
is read from the drawing or from a config file and recomputed on every run.

## Status

| Stage | State |
| --- | --- |
| 1. Floor model from DWG | Working for Building A floors 0 to 4 |
| 2. Offer sheets | Working: five A3 sheets at 1:150 for Building A, plus a layout sheet per brief |
| 3a. Brief form (programme, fit-out, rough sketch) | Working for Building A floors 0 to 4 |
| 3b. Layout engine that reads the brief | Working: rooms, workstations, kitchen, lounge, reception, booths. Terrace furniture not yet |
| 4. 3D and renders | Working: Blender (Cycles) renders driven by the checked layout: three eye-level views, dollhouse, colour plan. Also a SketchUp export |
| 5. Packaging | Not started |

## What is general and what is per building

- `planner/` is the engine. It contains no building-specific numbers.
- `profiles/<name>.json` describes one drawing convention: layer names, units.
- `buildings/<id>/building.json` describes one building: floors, source files,
  unit outlines, area rules.
- `buildings/<id>/source/` holds the DWGs. It is not committed.

## Run

    pip install -r requirements.txt
    python -m planner extract acr_a      # writes buildings/acr_a/out/floor_<n>.json
    python -m planner sheets acr_a       # writes out/sheets/ACR_A_offer_plans_all_floors.pdf
    python -m planner form acr_a         # writes buildings/acr_a/out/brief_form.html
    python -m planner layout buildings/acr_a/briefs/example_4_S.json   # checked layout: JSON, SVG, PNG
    python -m pytest tests

`extract` prints each unit's measured area, the figure it would print on a
sheet, and how much of the outline lies on drawn walls. It exits non-zero if a
figure differs from the `expect_m2` recorded in the building config.

## Naming a place

`planner/navigate.py` cuts each unit into bays (counted from the end wall) and
rows (courtyard side to back side) along the free-standing column lines. The
brief form and the layout engine share these cells, so "bay 2, courtyard side"
is one rectangle for both.

## The brief

The form replaces a free-text prompt. It emits `planner.brief/1`: the unit,
the programme, walls and doors, the rough sketch as cells and a rectangle per
zone, and a capacity check against `rules/programme.json`. It issues no brief
for a programme that cannot fit.

## The layout engine

`planner/layout.py` places by calculation from wall faces, door swings and the
clearances in `rules/furniture.json`. It tries candidate positions in a fixed
order and keeps the first that satisfies every rule, so one brief always gives
one layout. `planner/checks.py` then re-checks the result independently:
counts, free floor, overlaps, door swings, chair space, chairs facing their
table, walls meeting walls, and a 0.9 m route from the entrance to every room,
desk and seat. A layout that fails any check is refused and no drawing is
issued (`--debug` draws it anyway, marked as refused).

If a check fails, `layout.solve` moves the rooms one at a time to their
next-best position and tries again, in a fixed order, up to 16 arrangements.
An entrance is a door between the unit and the shared core; where the drawing
shows none, name it under the unit's `entrances` in `building.json`.
`tests/test_all_units.py` runs a standard brief on every unit at two fit-out
levels and must stay green.

Sketched zones are honoured; unsketched parts are placed by the engine. Rooms
are tucked into corners. With middle-management or executive fit-out, desks
form T-clusters against the building's walls; otherwise, and for any that do
not fit on a wall, they form free-standing bench blocks of up to eight.

## Renders

`planner/blender_scene.py` builds the scene in Blender from the same data as
the 2D sheet and renders it with Cycles on CPU, so no PC or GPU is needed:

    python -m planner layout <brief.json> --preview    # five views at half size, about a minute
    python -m planner layout <brief.json> --render     # full quality

Furniture is generated in code from `rules/furniture.json` dimensions. Tall
parts are built twice, full height and cut at 1.2 m, so cutaway views need no
boolean operations. The sun is placed from the building's true orientation
(`north_angle_deg`) and the time in `render.sun_time`. Camera positions come
from the unit's `views` in `building.json`; without them the engine picks
three standing points on walkable floor.

## Fitting a tenant into rooms that already stand

Existing partitions are config data per unit (`existing_rooms`, with source).
The engine never removes a wall, so demolition is zero by construction. It
first assigns requested rooms to existing rooms that are at least as large,
then builds the rest new, and reports metres of new wall. Zones can ask for
rooms by minimum area (`type`: ROOM, MEET, STORE, WC; `min_m2`), give a door
side, and enter an existing room through a new one (`annex`). `wet_wall` ties
kitchenettes and WCs to the shared WC block. Unsketched briefs with many rooms
are often refused; a zoning sketch in the brief is the reliable route.

Known regression: `tests/test_all_units.py::floor0-N-L3` fails since these
rules were added (a meeting room ends up without a 0.9 m route).

Known failures since the window-post rule was tightened (Dec 2026):
`floor0-N-L1`, `floor2-N-L1`, `floor4-N-L1`. The layouts these tests used
to accept had new walls ending on glass (or on a line the drawing shows
thinner than 5 cm, which was wrongly counted as wall). A new wall now ends
only on a wall or pillar at least 5 cm thick, or in line with a window
post (within 5 cm sideways, 30 cm reach). Glazing bars inside a window unit
(about 2 cm) are not posts.

## Adding a floor or a building

1. Put the DWG in `buildings/<id>/source/`.
2. If the drawing uses different layer names, add a profile.
3. Add the floor to `building.json` with its unit outlines. `model.footprint()`
   proposes the outer face from the wall geometry; the outline is confirmed
   once by a person and then re-checked against the drawing on every run.

## Known limits

- `E_01_pince.DWG` (basement) is not in metres and is refused.
- Terrace outlines are config data (floor 3 from the issued sheets, floor 4 from the built-state override); terrace furniture is not placed yet.
- A brief that cannot fit takes up to a minute to be refused; one that fits takes seconds.
- The footprint proposal is exact on floors 0 to 2 and within about 1% on
  floors 3 and 4, where terrace doors and inset windows confuse it. That is
  why outlines are confirmed data and not taken from the proposal.
