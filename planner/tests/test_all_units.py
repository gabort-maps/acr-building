"""Regression: a standard unsketched brief must give a valid layout on every unit, at two fit-out levels."""
import json

import pytest

from planner import layout, model

OUT = model.ROOT / "buildings" / "acr_a" / "out"
BUILDING = model.load_building("acr_a")
CASES = [(f["id"], u["id"], level) for f in BUILDING["floors"] for u in f["units"] for level in ("L1", "L3")]

pytestmark = pytest.mark.skipif(not (OUT / "floor_4.json").exists(), reason="run 'python -m planner extract acr_a' first")


def standard_brief(fm, unit, level):
    """Desks for about 45% of the area, a meeting room, an office on larger units, kitchenette, lounge."""
    desks = int(unit["area_m2"] * 0.45 / 6) // 3 * 3
    rooms = {"M6": 1, "OF1": 1} if unit["area_m2"] > 100 else {"M4": 1}
    zones = [("WS", "Workstations")] + [(f"{k}-1", k) for k in rooms] + [("K", "Kitchenette"), ("LS", "Lounge")]
    return {"schema": "planner.brief/1", "reference": "standard", "building": "acr_a", "floor": fm["floor"], "unit": unit["id"],
            "floor_drawing_sha256": fm["source"]["sha256"], "fit_out_level": level, "workstations": {"WS2": desks},
            "rooms": rooms, "kitchen": {"type": "K1", "seats": 0}, "extras": ["LS"],
            "enclosures": {"office": {"wall": "PW", "door": "HD"}, "meeting": {"wall": "GW", "door": "GD"}}, "terrace": {},
            "zones": [{"key": k, "label": l, "rect": None} for k, l in zones]}


@pytest.mark.parametrize("floor,unit,level", CASES, ids=[f"floor{f}-{u}-{l}" for f, u, l in CASES])
def test_standard_brief_fits(floor, unit, level):
    fm = json.loads((OUT / f"floor_{floor}.json").read_text())
    u = next(x for x in fm["units"] if x["id"] == unit)
    ctx, report, attempts = layout.solve(standard_brief(fm, u, level), fm)
    assert report["ok"], (attempts, [c for c in report["checks"] if not c["ok"]])
