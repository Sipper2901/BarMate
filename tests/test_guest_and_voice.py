"""Gæstemenuen uden login og stemmestyringen."""

import pytest
from homeassistant.components import conversation
from homeassistant.core import Context
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import async_capture_events
from test_integration import entry, open_bar, talk, ws  # noqa: F401

from custom_components.barmate import guest
from custom_components.barmate.bar import load_catalog
from custom_components.barmate.const import EVENT_WISH
from custom_components.barmate.voice import SAY, SENTENCES

STOCK = [
    {"name": "Gin", "kind": "gin", "size": 70, "left": 140},
    {"name": "Tonic", "kind": "tonic", "size": 100, "left": 100},
    {"name": "Riesling", "kind": "white_wine", "size": 75, "left": 75},
    {"name": "Lime", "kind": "lime", "size": 1, "left": 3},
]


@pytest.fixture
async def page(hass, entry, ws, hass_client_no_auth):  # noqa: F811
    await ws.do("items", items=STOCK)
    await ws.do("guest", on=True)
    client = await hass_client_no_auth()
    path = entry.runtime_data.guests.public()["path"]

    async def order(**data):
        response = await client.post(f"{path}/menu", json=data)
        return response.status, await response.json()

    async def menu():
        response = await client.get(f"{path}/menu")
        return await response.json() if response.status == 200 else response.status

    page.client, page.path, page.order, page.menu = client, path, order, menu
    return page


async def test_closed_until_it_is_turned_on(hass, entry, ws, hass_client_no_auth):  # noqa: F811
    client = await hass_client_no_auth()
    for path in ("", "x", "None", "/menu", "x/menu"):
        assert (await client.get(f"{guest.URL}/{path}")).status in (401, 404), path
    await ws.do("guest", on=True)
    token = entry.runtime_data.guests.token
    assert (await client.get(f"{guest.URL}/{token}")).status == 200
    await ws.do("guest", on=False)
    assert (await client.get(f"{guest.URL}/{token}")).status == 404
    await ws.do("guest", on=True)
    assert entry.runtime_data.guests.token == token  # samme kode kan bruges igen
    await ws.do("guest", on=True, renew=True)
    assert entry.runtime_data.guests.token != token
    assert (await client.get(f"{guest.URL}/{token}")).status == 404


async def test_the_page_is_locked_down(hass, page):
    response = await page.client.get(page.path)
    text = await response.text()
    assert "guest.js" in text and "{{" not in text
    policy = response.headers["Content-Security-Policy"]
    assert "default-src 'none'" in policy and "script-src 'self'" in policy
    url = hass.data["barmate"]["url"].replace("barmate.js", "guest.js")
    assert (await page.client.get(url)).status == 200
    # Gæsten kan ikke komme videre til noget andet
    assert (await page.client.get("/api/barmate/backup")).status == 401


async def test_an_order_from_start_to_finish(hass, entry, ws, page):  # noqa: F811
    events = async_capture_events(hass, EVENT_WISH)
    assert (await page.menu())["drinks"] == []
    assert await page.order(who="Anna", recipe="gin_tonic") == (400, {"message": "closed"})
    await ws.do("open", open=True)
    menu = await page.menu()
    names = {d["id"] for d in menu["drinks"]}
    assert "gin_tonic" in names and "negroni" not in names
    assert "Riesling" not in str(menu)  # gæster ser drinks og ikke lageret
    status, answer = await page.order(who=" Anna ", recipe="gin_tonic")
    assert status == 200
    await hass.async_block_till_done()
    assert events[0].data == {"who": "Anna", "text": "Gin & Tonic", "order": True}
    assert (await page.menu())["waiting"] == [answer["id"]]
    gin = entry.runtime_data.bar.data["items"][0]["id"]
    await ws.do("make", recipe="gin_tonic", used=[{"id": gin, "amt": 5}])
    menu = await page.menu()
    assert (menu["waiting"], menu["done"]) == ([], [answer["id"]])


async def test_own_words_ready_and_refused(entry, ws, page):  # noqa: F811
    await ws.do("open", open=True)
    _, first = await page.order(who="Bo", text="<b>noget friskt</b>")
    _, second = await page.order(who="Bo", text="noget andet")
    assert (await ws.do("served", id=first["id"]))["success"]
    assert (await ws.do("remove", what="wishes", id=second["id"]))["success"]
    menu = await page.menu()
    assert (menu["waiting"], menu["done"]) == ([], [first["id"]])
    assert not (await ws.do("served", id="findesikke"))["success"]


@pytest.mark.parametrize(
    ("data", "why"),
    [
        ({"recipe": "gin_tonic"}, "who"),
        ({"who": "  ", "recipe": "gin_tonic"}, "who"),
        ({"who": 5, "text": "x"}, "who"),
        ({"who": "A", "recipe": "negroni"}, "recipe"),
        ({"who": "A", "recipe": ["gin_tonic"]}, "recipe"),
        ({"who": "A"}, "text"),
        ({"who": "A", "text": " "}, "text"),
        ({"who": "A", "text": {"a": 1}}, "text"),
    ],
)
async def test_bad_orders(entry, ws, page, data, why):  # noqa: F811
    await ws.do("open", open=True)
    assert await page.order(**data) == (400, {"message": why})
    assert entry.runtime_data.bar.data["wishes"] == []


async def test_limits(entry, ws, page):  # noqa: F811
    await ws.do("open", open=True)
    url = f"{page.path}/menu"
    assert (await page.client.post(url, data=b"x" * 3000)).status == 413
    assert (await page.client.post(url, data=b"{nej")).status == 400
    assert (await page.client.post(url, data=b"[1]")).status == 400
    codes = [(await page.order(who="A", text=f"nr {n}"))[0] for n in range(guest.PER_MINUTE + 2)]
    assert codes == [200] * guest.PER_MINUTE + [429, 429]


async def test_the_link_survives_and_is_never_in_a_backup(hass, entry, ws, page):  # noqa: F811
    mate = entry.runtime_data
    token = mate.guests.token
    assert token not in str(mate.backup())
    await ws.do("restore", bar=mate.backup()["bar"])
    assert mate.guests.token == token
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.guests.token == token and entry.runtime_data.guests.on


# ---- stemmen ----


@pytest.fixture
async def ask(hass, hass_ws_client):
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "conversation", {})
    bar = await open_bar(hass)
    talker = await talk(hass, hass_ws_client)
    await talker.do("items", items=STOCK)
    await talker.do("settings", settings={"language": "da"})

    async def say(text, language="da"):
        result = await conversation.async_converse(hass, text, None, Context(), language)
        return result.response.speech["plain"]["speech"]

    say.bar, say.ws = bar.runtime_data, talker
    return say


async def test_the_bar_answers(ask):
    assert "Gin & Tonic" in await ask("Hvad kan jeg lave i baren?")
    assert (await ask("drej lykkehjulet")).startswith("Hjulet siger ")
    assert "campari" in (await ask("hvordan laver jeg en negroni i baren")).lower()
    assert await ask("hvordan laver jeg en stol i baren") == SAY["unknown"][0]
    assert await ask("hvad skal vi drikke til laks") == "Til laks passer din Riesling godt."
    assert "xyz" in await ask("hvilken vin passer til xyz")
    assert await ask("hvad skal drikkes først") == SAY["first_none"][0]
    assert await ask("åbn baren") == "Baren er åben." and ask.bar.open
    assert await ask("luk baren") == "Baren er lukket." and not ask.bar.open


async def test_the_bar_answers_in_english(ask):
    await ask.ws.do("settings", settings={"language": "en"})
    assert "Gin & Tonic" in await ask("what can I make at the bar", "en")
    assert await ask("which wine goes with salmon", "en") == "Your Riesling goes well with salmon."
    assert "gin" in await ask("how do I make a gin & tonic at the bar", "en")


async def test_voice_can_be_turned_off(ask):
    await ask.ws.do("settings", settings={"voice": False})
    assert "Hjulet siger" not in await ask("drej lykkehjulet")
    await ask.ws.do("settings", settings={"voice": True})
    assert "Hjulet siger" in await ask("drej lykkehjulet")


def test_every_answer_has_two_languages():
    assert all(len(lines) == 2 and all(lines) for lines in SAY.values())
    assert set(SENTENCES) >= {"ready", "spin", "how", "pair", "first", "open", "close"}
    assert all(k.get("life", 1) > 0 for k in load_catalog()["kinds"].values())
