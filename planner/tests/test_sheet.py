"""Regression: every figure printed on an offer sheet comes from the floor model."""
import json

import pytest

from planner import model, sheet

OUT = model.ROOT / "buildings" / "acr_a" / "out"
BUILDING = model.load_building("acr_a")

pytestmark = pytest.mark.skipif(not (OUT / "floor_4.json").exists(), reason="run 'python -m planner extract acr_a' first")


@pytest.mark.parametrize("floor", [f["id"] for f in BUILDING["floors"]])
def test_sheet_prints_the_model_areas(floor):
    fm = json.loads((OUT / f"floor_{floor}.json").read_text())
    svg = sheet.Sheet(BUILDING, fm).svg()
    for u in fm["units"]:
        assert f"{u['name']} {u['area_label_m2']} m²" in svg
    assert f"Total {sum(u['area_label_m2'] for u in fm['units'])} m²" in svg
    for t in fm["terraces"]:
        assert f">{t['area_label_m2']} m²<" in svg
    assert "not for construction" in svg


def test_fourth_floor_terraces_come_from_the_outline():
    fm = json.loads((OUT / "floor_4.json").read_text())
    assert [t["area_label_m2"] for t in fm["terraces"]] == [110, 54]
    assert "217" not in sheet.Sheet(BUILDING, fm).svg().split("LETTABLE AREA")[-1]


def test_sheet_is_true_to_scale():
    fm = json.loads((OUT / "floor_1.json").read_text())
    s = sheet.Sheet(BUILDING, fm)
    one_metre_pt = s.X(1.0) - s.X(0.0)
    assert abs(one_metre_pt - 1000 / 150 * 72 / 25.4) < 0.01
