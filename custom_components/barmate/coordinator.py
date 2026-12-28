"""Baren i Home Assistant: gemmer, henter fra MenuMate og giver besked, når noget ændres."""

from __future__ import annotations

import random
from collections.abc import Callable
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_SERVICE_REGISTERED, EVENT_SERVICE_REMOVED
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .bar import Bar, BarError, from_menumate, menumate_change, norm
from .const import (
    EVENT_DRINK_MADE,
    EVENT_WISH,
    PHOTO_KEY,
    SIGNAL,
    STORAGE_KEY,
    STORAGE_VERSION,
)
from .guest import Guests
from .voice import Voice

MENUMATE = "menumate"
MAX_PHOTO = 160_000
MAX_PHOTOS = 700

type BarMateEntry = ConfigEntry[BarMate]


class BarMate:
    """Én bar."""

    def __init__(self, hass: HomeAssistant, entry: BarMateEntry, catalog: dict[str, Any]) -> None:
        self.hass = hass
        self.entry = entry
        self.catalog = catalog
        self.bar = Bar(catalog)
        self.open = False
        self.kitchen: list[dict[str, Any]] = []
        self.photos: dict[str, str] = {}
        self._store: Store[dict[str, Any]] = Store(hass, STORAGE_VERSION, STORAGE_KEY)
        self._photo_store: Store[dict[str, str]] = Store(hass, STORAGE_VERSION, PHOTO_KEY)
        self._pantry: str | None = None
        self._stop_pantry: Callable[[], None] | None = None
        self._ready: list[dict[str, Any]] | None = None
        self.guests = Guests(self)
        self.voice = Voice(self)

    async def load(self) -> None:
        stored = await self._store.async_load()
        self.bar = Bar(self.catalog, stored)
        self.guests.load((stored or {}).get("guest"))
        if stored is None and (name := self.entry.data.get("name", "").strip()):
            self.bar.settings({"name": name})
        photos = await self._photo_store.async_load() or {}
        used = self._used_photos()
        self.photos = {key: photo for key, photo in photos.items() if key in used}
        self.watch_menumate()
        self.entry.async_on_unload(
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed)
        )
        for event in (EVENT_SERVICE_REGISTERED, EVENT_SERVICE_REMOVED):
            self.entry.async_on_unload(self.hass.bus.async_listen(event, self._service_changed))
        self.entry.async_on_unload(self._forget_pantry)
        self.voice.listen()
        self.entry.async_on_unload(self.voice.stop)

    def _used_photos(self) -> set[str]:
        rows = [*self.bar.data["items"], *self.bar.data["ratings"].values()]
        return {row["photo"] for row in rows if row.get("photo")}

    async def changed(self) -> None:
        # Gæstelinket ligger ved siden af baren, så det aldrig kommer med i en sikkerhedskopi
        await self._store.async_save({**self.bar.data, "guest": self.guests.save()})
        self.tell()

    @callback
    def tell(self) -> None:
        self._ready = None
        async_dispatcher_send(self.hass, SIGNAL)

    def ready(self) -> list[dict[str, Any]]:
        """Drinks, der kan laves nu. Regnes kun ud igen, når noget er ændret."""
        if self._ready is None:
            self._ready = self.bar.can_make(self.extra)
        return self._ready

    # ---- MenuMate ----

    @property
    def settings(self) -> dict[str, Any]:
        return self.bar.data["settings"]

    @property
    def extra(self) -> list[dict[str, Any]]:
        """Det, køkkenet kan bidrage med. Tomt, når forbindelsen er slået fra."""
        if not self.settings["menumate"]:
            return []
        return [i for i in self.kitchen if i["id"] not in self.settings["exclude"]]

    def _find_pantry(self) -> str | None:
        for entity in er.async_get(self.hass).entities.values():
            if (
                entity.platform == MENUMATE
                and entity.domain == "sensor"
                and entity.unique_id.endswith("_pantry")
            ):
                return entity.entity_id
        return None

    @callback
    def _registry_changed(self, event: Event[Any]) -> None:
        # Der kan komme tusindvis af de her under opstart, så kun MenuMates egne undersøges
        entity_id = event.data["entity_id"]
        entity = er.async_get(self.hass).async_get(entity_id)
        known = self._pantry in (entity_id, event.data.get("old_entity_id"))
        if not known and (entity is None or entity.platform != MENUMATE):
            return
        if self._find_pantry() != self._pantry:
            self.watch_menumate()
            self.tell()

    @callback
    def _service_changed(self, event: Event[Any]) -> None:
        """MenuMate er startet eller stoppet, så indkøbslisten kan være kommet eller gået."""
        if (event.data["domain"], event.data["service"]) == (MENUMATE, "add_shopping_item"):
            self.tell()

    @callback
    def _forget_pantry(self) -> None:
        if self._stop_pantry:
            self._stop_pantry()
            self._stop_pantry = None

    @callback
    def watch_menumate(self) -> None:
        """Følg MenuMates lager, hvis den er installeret."""
        self._forget_pantry()
        self._pantry = self._find_pantry()
        self.kitchen = []
        if self._pantry is None:
            return
        self._read_pantry(self.hass.states.get(self._pantry))
        self._stop_pantry = async_track_state_change_event(
            self.hass, self._pantry, self._pantry_changed
        )

    @callback
    def _read_pantry(self, state: Any) -> None:
        self.kitchen = from_menumate(self.catalog, state.attributes.get("items") if state else [])

    @callback
    def _pantry_changed(self, event: Event[EventStateChangedData]) -> None:
        before = self.kitchen
        self._read_pantry(event.data["new_state"])
        if before != self.kitchen:
            self.tell()

    # ---- det, skærmen skal bruge ----

    def _entities(self, domain: str) -> list[dict[str, str]]:
        states = self.hass.states.async_all(domain)
        return sorted(
            ({"id": s.entity_id, "name": s.name} for s in states), key=lambda e: e["name"]
        )

    def _has_menumate(self) -> bool:
        return self.hass.services.has_service(MENUMATE, "add_shopping_item")

    def public(self) -> dict[str, Any]:
        return {
            "bar": self.bar.data,
            "kitchen": self.extra,
            "kitchen_all": [{"id": i["id"], "name": i["name"]} for i in self.kitchen],
            "open": self.open,
            "guest": self.guests.public(),
            "links": {
                "menumate": self._has_menumate(),
                "shopping": self._shopping_target() is not None,
                "ai": self._entities("ai_task"),
                "todo": self._entities("todo"),
                "scene": [*self._entities("scene"), *self._entities("script")],
            },
        }

    # ---- handlinger ----

    def _shopping_target(self) -> tuple[str, str] | None:
        if self.settings["menumate"] and self._has_menumate():
            return (MENUMATE, "add_shopping_item")
        if self.settings["todo"]:
            return ("todo", "add_item")
        return None

    async def shop(self, items: list[str]) -> int:
        """Skriv på MenuMates indkøbsliste eller den valgte liste."""
        if (target := self._shopping_target()) is None:
            raise BarError("no_list")
        for item in items:
            text = item.strip()[:80]
            if not text:
                raise BarError("name")
            data: dict[str, Any] = {"item": text}
            if target[0] == "todo":
                data["entity_id"] = self.settings["todo"]
            await self.hass.services.async_call(*target, data, blocking=True)
        return len(items)

    async def make(
        self, recipe: str, servings: int, used: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Drinken er lavet: træk fra på hylden og i køkkenet."""
        drink = self.bar.recipe(recipe)
        if used is None:
            plan = self.bar.plan(drink, servings, self.extra)
            if not plan["ok"]:
                raise BarError("missing")
            used = plan["used"]
        kitchen = {i["id"]: i for i in self.extra}
        other = self.bar.made(recipe, servings, used, dt_util.now().isoformat(timespec="seconds"))
        log = self.bar.data["log"][-1]["id"]
        self.guests.done.extend(self.bar.served(recipe, servings))
        await self.changed()
        failed = False
        for use in other:
            item = kitchen.get(use["id"])
            change = menumate_change(item, use["amt"]) if item else None
            if change is None or not self.hass.services.has_service(MENUMATE, "update_pantry_item"):
                continue
            try:
                await self.hass.services.async_call(
                    MENUMATE, "update_pantry_item", change, blocking=True
                )
            except (HomeAssistantError, vol.Invalid):
                failed = True  # drinken er lavet, selv om MenuMate ikke svarer
        self.hass.bus.async_fire(
            EVENT_DRINK_MADE, {"recipe": recipe, "name": drink["name"], "servings": servings}
        )
        return {"kitchen_failed": failed, "log": log}

    async def add_wish(self, row: dict[str, Any]) -> dict[str, Any]:
        wish = self.bar.wish(row)
        await self.changed()
        self.hass.bus.async_fire(
            EVENT_WISH,
            {"who": wish["who"], "text": wish["text"], "order": bool(wish.get("order"))},
        )
        return wish

    def spin(self) -> dict[str, Any]:
        """En tilfældig drink, der kan laves nu. Ikke en af de tre seneste, hvis der er andre."""
        ready = self.ready()
        if not ready:
            raise BarError("missing")
        recent = {row["recipe"] for row in self.bar.data["log"][-3:]}
        return random.choice([r for r in ready if r["id"] not in recent] or ready)

    async def set_open(self, value: bool) -> None:
        """Åbn eller luk baren. Når den åbnes, startes den valgte scene."""
        was, self.open = self.open, value
        self.tell()
        scene = self.settings["scene"]
        if value and not was and scene and self.hass.states.get(scene):
            await self.hass.services.async_call(
                scene.split(".")[0], "turn_on", {"entity_id": scene}, blocking=False
            )

    def backup(self) -> dict[str, Any]:
        """Hele baren med fotos, som den gemmes i en fil."""
        used = self._used_photos()
        return {
            "barmate": 1,
            "saved": dt_util.now().isoformat(timespec="seconds"),
            "bar": self.bar.data,
            "photos": {key: photo for key, photo in self.photos.items() if key in used},
        }

    async def save_photo(self, key: str, image: str) -> None:
        if len(image) > MAX_PHOTO or not image.startswith("data:image/jpeg;base64,/9j/"):
            raise BarError("photo")
        if len(self.photos) >= MAX_PHOTOS:  # ryd op efter slettede flasker, før der siges nej
            used = self._used_photos()
            self.photos = {k: photo for k, photo in self.photos.items() if k in used}
        if len(self.photos) >= MAX_PHOTOS:
            raise BarError("full")
        self.photos[key] = image
        await self._photo_store.async_save(self.photos)

    def drink_first(self) -> list[tuple[dict[str, Any], int]]:
        """Åbne flasker og antal dage, den mest presserende først."""
        return self.bar.drink_first(dt_util.now().date())

    def language(self) -> str:
        chosen = self.settings["language"]
        return chosen if chosen != "auto" else norm(self.hass.config.language)[:2]

    def title(self, recipe: dict[str, Any]) -> str:
        return recipe["name"] if self.language() == "da" else recipe.get("en", recipe["name"])
