"""Samspillet med de andre Mate-apps, også når de ikke er her."""

from pytest_homeassistant_custom_component.common import async_mock_service
from test_integration import open_bar

from custom_components.barmate import mates


async def test_bestillinger_i_dagens_overblik(hass) -> None:
    entry = await open_bar(hass)
    mate = entry.runtime_data
    assert mates.ask(hass, "today") == {"barmate": []}
    mate.bar.data["wishes"].append({"id": "a", "who": "Anna", "order": True, "text": "Gin"})
    assert mates.ask(hass, "today") == {"barmate": []}  # baren er lukket
    mate.open = True
    row = mates.ask(hass, "today")["barmate"][0]
    assert row["text"].startswith("1 drink") and row["note"] == "Anna"
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert mates.ask(hass, "today") == {}


async def test_flasken_er_en_vare_i_menumate(hass) -> None:
    entry = await open_bar(hass)
    mate, bought = entry.runtime_data, []
    service = async_mock_service(hass, "menumate", "add_shopping_item")
    assert await mate.shop(["Gin, London 70 cl"]) == 1
    assert len(service) == 1  # en ældre MenuMate
    mates.join(hass, "menumate", "MenuMate", "", shop=lambda app, x: bought.append(x) or True)
    await mate.shop(["Gin, London 70 cl"])
    assert bought == ["Gin, London 70 cl"] and len(service) == 1
