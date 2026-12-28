"""Baren uden Home Assistant."""

import json
from pathlib import Path

import pytest

from custom_components.barmate import scan
from custom_components.barmate.bar import (
    Bar,
    BarError,
    from_menumate,
    guess,
    load_catalog,
    menumate_change,
)

CASES = json.loads((Path(__file__).parent / "cases.json").read_text(encoding="utf-8"))
CATALOG = load_catalog()


def bottle(kind, left=70, **more):
    return {"id": kind, "name": kind, "kind": kind, "size": 70, "left": left, **more}


def test_same_answers_as_the_screen():
    for name, kind in CASES["guess"]:
        assert guess(CATALOG, name) == kind, name
    for case in CASES["plan"]:
        plan = Bar(CATALOG, {"items": case["items"]}).plan(
            next(r for r in CATALOG["recipes"] if r["id"] == case["recipe"]), case["servings"]
        )
        assert plan == {key: case[key] for key in ("ok", "missing", "used")}


def test_make_and_undo():
    bar = Bar(CATALOG, {"items": [bottle("gin", 70), bottle("tonic", 100)]})
    plan = bar.plan(bar.recipe("gin_tonic"), 2)
    assert plan["ok"]
    assert bar.made("gin_tonic", 2, plan["used"], "nu") == []
    assert [i["left"] for i in bar.data["items"]] == [60, 70]
    bar.undo()
    assert [i["left"] for i in bar.data["items"]] == [70, 100]
    with pytest.raises(BarError):
        bar.undo()


def test_never_below_zero_and_undo_gives_only_back_what_was_taken():
    bar = Bar(CATALOG, {"items": [bottle("gin", 3)]})
    bar.made("gin_tonic", 1, [{"id": "gin", "amt": 5}, {"id": "gone", "amt": 5}], "nu")
    assert bar.data["items"][0]["left"] == 0
    bar.undo()
    assert bar.data["items"][0]["left"] == 3


def test_open_bottle_first_then_the_cheapest():
    bar = Bar(
        CATALOG,
        {
            "items": [
                bottle("gin", 70, id="dyr", price=400),
                bottle("gin", 70, id="billig", price=100),
                bottle("gin", 20, id="aaben", price=900),
                bottle("tonic", 100),
            ]
        },
    )
    assert bar.plan(bar.recipe("gin_tonic"))["used"][0]["id"] == "aaben"
    bar.data["items"].pop(2)
    assert bar.plan(bar.recipe("gin_tonic"))["used"][0]["id"] == "billig"


@pytest.mark.parametrize(
    "row",
    [
        {},
        {"name": "x", "kind": "findes_ikke"},
        {"name": "", "kind": "gin"},
        {"name": "x", "kind": "gin", "left": -1},
        {"name": "x", "kind": "gin", "left": "10"},
        {"name": "x", "kind": "gin", "left": float("nan")},
        {"name": "x", "kind": "gin", "size": 0},
        {"name": "x", "kind": "gin", "id": "../../x"},
        {"name": "x", "kind": "gin", "abv": 200},
        {"name": "x", "kind": "gin", "price": True},
    ],
)
def test_bad_bottles_are_refused_and_nothing_is_saved(row):
    bar = Bar(CATALOG)
    with pytest.raises(BarError):
        bar.save_items([bottle("vodka"), row])
    assert bar.data["items"] == []


def test_own_recipe():
    bar = Bar(CATALOG, {"items": [bottle("gin")]})
    key = bar.save_recipe({"name": "Min", "ing": [["gin", 5], ["mint", 3, "", "leaf"]]})
    bar.rate(key, {"stars": 4})
    assert bar.find_recipe("min")["own"]
    assert Bar(CATALOG, json.loads(json.dumps(bar.data))).data == bar.data
    for bad in ([], [["gin", 0]], [["water", 5]], [["gin", 5, "hack"]], ["gin"], [["gin"]]):
        with pytest.raises((BarError, ValueError, TypeError)):
            bar.save_recipe({"name": "x", "ing": bad})
    with pytest.raises(BarError):
        bar.save_recipe({"id": "mojito", "name": "x", "ing": [["gin", 5]]})
    bar.remove("recipes", key)
    assert key not in bar.data["ratings"]


@pytest.mark.parametrize(
    "data",
    [
        {"items": "x", "log": 3, "ratings": [], "settings": {"low": "x"}, "wishes": {}},
        {"items": [None, 4, {"kind": "gin"}], "recipes": [{}], "ratings": {"a": None}},
        {"settings": None},
    ],
)
def test_a_broken_file_still_opens_the_bar(data):
    bar = Bar(CATALOG, data)
    assert bar.data["items"] == []
    assert bar.data["settings"]["name"] == "BarMate"


def test_restore_refuses_other_files():
    bar = Bar(CATALOG, {"items": [bottle("gin")]})
    for bad in ({}, {"items": 1}, {"rum": []}):
        with pytest.raises(BarError):
            bar.restore(bad)
    assert len(bar.data["items"]) == 1


def test_settings_only_take_the_right_entities():
    bar = Bar(CATALOG)
    for bad in ({"scene": "lock.door"}, {"todo": "light.x"}, {"ai": "sensor.x"}, {"low": 0}):
        with pytest.raises(BarError):
            bar.settings(bad)
    bar.settings({"scene": "scene.bar", "name": "  "})
    assert bar.data["settings"]["name"] == "BarMate"


def test_numbers():
    items = [bottle("gin", 105, price=100), bottle("vodka", 10), bottle("tonic")]
    bar = Bar(CATALOG, {"items": items})
    assert (bar.count(), bar.value(), [i["id"] for i in bar.low()]) == (3, 150, ["vodka"])


def test_menumate_stock():
    rows = [
        {"name": "limefrugt", "amount": 4, "unit": "stk", "text": "4 limefrugt"},
        {"name": "appelsinjuice", "amount": 1, "unit": "l"},
        {"name": "piskefløde", "amount": 500, "unit": "ml"},
        {"name": "sukker", "amount": 1, "unit": "kg"},
        {"name": "sukkerærter", "amount": 200, "unit": "g"},
        {"name": "hakket oksekød", "amount": 450, "unit": "g"},
        {"name": "appelsinmarmelade", "amount": 1, "unit": "stk"},
        {"name": "citron", "amount": 0, "unit": "stk"},
        {"name": "rødvin", "amount": 1, "unit": "stk"},
        {"name": "cola", "amount": None, "unit": None},
        "rod",
        {"amount": 1},
    ]
    found = from_menumate(CATALOG, rows)
    assert [(i["kind"], i["left"]) for i in found] == [
        ("lime", 4),
        ("orange_juice", 100),
        ("cream", 50),
        ("sugar", 1),
        ("cola", 150),
    ]
    assert menumate_change(found[0], 0.67) == {"name": "limefrugt", "unit": "stk", "change": -1}
    assert menumate_change(found[0], 0.25) is None
    assert menumate_change(found[1], 9) == {"name": "appelsinjuice", "unit": "l", "change": -0.09}
    assert menumate_change(found[3], 1) is None
    assert from_menumate(CATALOG, None) == []


def test_do_not_touch():
    bar = Bar(CATALOG, {"items": [bottle("gin", 70, keep=True), bottle("tonic", 100)]})
    assert bar.plan(bar.recipe("gin_tonic"))["missing"] == ["gin"]
    assert (bar.count(), bar.data["items"][0]["keep"]) == (1, True)
    bar.save_items([bottle("gin", 70, id="ny")])
    assert bar.plan(bar.recipe("gin_tonic"))["used"][0]["id"] == "ny"


def test_food_comes_only_from_the_shelf():
    bar = Bar(CATALOG, {"items": [bottle("red_wine", 75, name="Rioja"), bottle("gin")]})
    assert bar.pair_food("Bøf med bearnaise")["bottle"]["name"] == "Rioja"
    assert bar.pair_food("Dampet laks") is None
    assert bar.pair_food("Noget helt andet") is None
    assert bar.pair_food("") is None
    bar.data["items"][0]["keep"] = True
    assert bar.pair_food("Bøf") is None
    assert bar.data["settings"]["pair"] is False


def test_prices_never_overwrite_your_own():
    bar = Bar(CATALOG, {"items": [bottle("gin", price=300), bottle("vodka")]})
    answer = scan.parse_prices(bar.data["items"], 'ok {"1": 99, "2": 130.4, "3": 5}')
    assert answer == {"gin": 99, "vodka": 130}
    assert bar.set_prices(answer) == 1
    assert [(i["price"], i.get("est")) for i in bar.data["items"]] == [(300, None), (130, True)]
    assert Bar(CATALOG, bar.data).data["items"] == bar.data["items"]
    assert scan.parse_prices(bar.data["items"], {"1": None, "2": -3}) == {}


def test_scan_answers():
    one = {"name": "Aperol", "kind": "aperol", "size_cl": 70, "abv": 11, "fill": 0.5}
    text = "Her: " + json.dumps({"bottles": [{**one, "count": 2, "price": 109.6}]}) + " ok"
    good = {"name": "Aperol", "kind": "aperol", "size": 70, "left": 105, "abv": 11}
    assert scan.parse(CATALOG, text) == [{**good, "price": 110, "est": True}]
    twice = scan.parse(CATALOG, {"bottles": [one, one, {"name": None}, 4]})
    assert [(b["name"], b["left"]) for b in twice] == [("Aperol", 70)]
    odd = {"name": "Gordon's Gin", "kind": "x", "size_cl": -4, "fill": "?", "count": True}
    odd = scan.parse(CATALOG, odd)[0]
    assert (odd["kind"], odd["size"], odd["left"]) == ("gin", 70, 70)
    for bad in ("nej", "{", '{"name":null}', "[1]", None, {"bottles": []}, {"bottles": "x"}):
        with pytest.raises(scan.ScanError):
            scan.parse(CATALOG, bad)
    for bad in ("", "data:image/png;base64,AAAA", "data:image/jpeg;base64,AAAA"):
        with pytest.raises(scan.ScanError):
            scan.picture(bad)
