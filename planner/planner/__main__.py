"""Command line:
    python -m planner extract <building_id>   floor models and area check
    python -m planner form <building_id>      brief form (HTML)
    python -m planner sheets <building_id>    offer sheets, one A3 page per floor (PDF)
    python -m planner layout <brief.json>     checked layout (JSON, sheet PDF, 3D job); --preview or --render renders it in Blender; --debug draws a refused one
"""
import sys

import json
import re
from pathlib import Path

from . import checks, draw, form, layout, model, sheet, sketchup


def run_layout(brief_path: Path, debug: bool, render: str = "") -> int:
    brief = json.loads(brief_path.read_text())
    out_dir = model.ROOT / "buildings" / brief["building"] / "out"
    fm = json.loads((out_dir / f"floor_{brief['floor']}.json").read_text())
    name = re.sub(r"[^a-z0-9]+", "_", (brief.get("reference") or brief_path.stem).lower()).strip("_")
    print(f"{brief.get('reference') or brief_path.name}: floor {brief['floor']}, unit {brief['unit']}")
    ctx, report, attempts = layout.solve(brief, fm)
    if attempts > 1:
        print(f"  ({attempts} arrangements tried)")
    if ctx is None:
        print(f"  REFUSED  {report['checks'][0]['problems'][0]}")
        partial = report.get("partial")
        if debug and partial is not None:
            target = out_dir / "layouts"
            target.mkdir(exist_ok=True)
            svg = target / f"{name}_partial.svg"
            svg.write_text(draw.svg(fm, partial, "PARTIAL: " + report["checks"][0]["problems"][0][:70], {"ok": False}))
            draw.to_png(svg, target / f"{name}_partial.png")
            if partial.reserved is not None:
                print("  reserved open office:", [round(v, 2) for v in partial.reserved.bounds])
            for r in partial.rooms:
                print(f"    {r.label or r.zone:<26}{[round(v, 1) for v in r.rect.bounds]}")
        return 1
    for c in report["checks"]:
        print(f"  {'pass' if c['ok'] else 'FAIL'}  {c['check']}")
        for p in c["problems"]:
            print(f"          - {p}")
    for n in ctx.notes:
        print(f"  note  {n}")
    w = layout.works(ctx)
    if w["existing_walls_kept_m"]:
        print(f"  works: demolition {w['demolished_m']:.0f} m, new walls {w['new_walls_m']:.1f} m (of which glass {w['new_glass_m']:.1f} m), "
              f"existing rooms reused {w['existing_rooms_reused']}, left as they are {w['existing_rooms_spare']}")
    for r in ctx.rooms:
        print(f"    {r.label or r.zone:<26}{r.area:6.1f} m2" + (f"  (asked {r.min_m2:g})" if r.min_m2 else "") + ("  existing room " + r.existing if r.existing else "  new"))
    target = out_dir / "layouts"
    target.mkdir(exist_ok=True)
    (target / f"{name}.json").write_text(json.dumps(layout.to_json(brief, ctx, report), indent=1))
    if report["ok"] or debug:
        unit = next(u for u in fm["units"] if u["id"] == brief["unit"])
        svg = target / f"{name}.svg"
        svg.write_text(draw.svg(fm, ctx, f"{fm['name']} · {unit['name']} · {brief.get('reference') or ''}", report))
        draw.to_png(svg, target / f"{name}.png")
        print(f"  drawing: {target / (name + '.png')}")
    if report["ok"]:
        pdf = sheet.layout_sheet(model.load_building(brief["building"]), fm, ctx, brief.get("reference") or "", target / f"{name}_sheet.pdf")
        print(f"  sheet:   {pdf}")
        script = target / f"{name}_sketchup.py"
        unit_cfg = next(u for u in fm["units"] if u["id"] == brief["unit"])
        views = unit_cfg.get("views") or sketchup.default_views(ctx)
        script.write_text(sketchup.script(fm, ctx, views))
        print(f"  3D:      {script}  (build script for the SketchUp connector)")
        building = model.load_building(brief["building"])
        sun = building.get("render", {}).get("sun_time", {"day_of_year": 258, "hour": 14.5})
        job = target / f"{name}_3d.json"
        ids = [f["id"] for f in building["floors"]]
        i = ids.index(brief["floor"])
        below = json.loads((out_dir / f"floor_{ids[i - 1]}.json").read_text()) if i > 0 else None
        job.write_text(json.dumps({"data": sketchup.data(fm, ctx, views, below), "north_angle_deg": building["north_angle_deg"],
                                   "prefix": name, "sun_time": [sun["day_of_year"], sun["hour"]], "save_blend": True}))
        if render:
            import subprocess
            import sys
            out = out_dir / "renders"
            cmd = [sys.executable, "-m", "planner.blender_scene", str(job), str(out)] + (["preview"] if render == "preview" else [])
            subprocess.run(cmd, check=True, cwd=str(model.ROOT))
            print(f"  renders: {out}")
        else:
            print(f"  3D job:  {job}  (add --render or --preview to render it in Blender)")
    print("  LAYOUT OK" if report["ok"] else "  LAYOUT REFUSED: no sheet is issued")
    return 0 if report["ok"] else 1


def main(argv):
    if len(argv) >= 3 and argv[1] == "layout":
        return run_layout(Path(argv[2]), "--debug" in argv, "preview" if "--preview" in argv else "full" if "--render" in argv else "")
    if len(argv) == 3 and argv[1] == "sheets":
        print(sheet.offer_set(argv[2]))
        return 0
    if len(argv) != 3 or argv[1] not in ("extract", "form"):
        print(__doc__)
        return 2
    if argv[1] == "form":
        print(form.build(argv[2]))
        return 0
    building = model.load_building(argv[2])
    expect = {(f["id"], u["id"]): u.get("expect_m2") for f in building["floors"] for u in f["units"]}
    failed = False
    print(f"{building['name']}")
    for fm in model.build_all(argv[2]):
        for u in fm["units"]:
            want = expect[(fm["floor"], u["id"])]
            ok = want is None or want == u["area_label_m2"]
            failed |= not ok
            c = u["check"]
            print(f"  floor {fm['floor']:<2} {u['name']:<11} {u['area_m2']:>8.2f} m²  -> {u['area_label_m2']:>4} m²"
                  f"   expected {want}   {'OK' if ok else 'MISMATCH'}"
                  f"   on drawn walls {c['on_drawn_walls']:.0%}, inside proposal {c['inside_proposed_footprint']:.1%}")
            gaps = c["unsupported_stretches"]
            if gaps:
                longest = max(gaps, key=lambda g: g["length_m"])
                print(f"             {len(gaps)} stretches without a drawn wall (openings, core partitions);"
                      f" longest {longest['length_m']} m at {longest['from']}")
        print(f"           walls {len(fm['walls'])}, columns {len(fm['columns'])}, windows {len(fm['windows'])},"
              f" doors {len(fm['doors'])}, swings {len(fm['door_swings'])}")
    for skipped in building.get("not_supported", []):
        print(f"  REFUSED {skipped['source']}: {skipped['reason']}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
