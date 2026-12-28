"""Gæstemenuen: gæster scanner en QR-kode og bestiller fra deres egen telefon uden at logge ind.

Siden er slået fra, til en administrator tænder den. Linket har en lang, tilfældig nøgle, som kan
skiftes. En gæst kan kun se, hvad der kan laves nu, og lægge en bestilling, mens baren er åben."""

from __future__ import annotations

import hmac
import secrets
import time
from collections import deque
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aiohttp import web
from homeassistant.components.http import HomeAssistantView
from homeassistant.helpers.http import KEY_HASS
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.util import dt as dt_util

from .bar import BarError, new_id, norm
from .const import DOMAIN

if TYPE_CHECKING:
    from .coordinator import BarMate

URL = "/api/barmate/guest"
MAX_BODY = 2000
MAX_WAITING = 40  # så mange bestillinger kan der ligge på én gang
PER_MINUTE = 15
HEADERS = {
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy": (
        "default-src 'none'; script-src 'self'; style-src 'unsafe-inline'; connect-src 'self'; "
        "img-src data:; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    ),
}


class Guests:
    """Det, gæsterne må."""

    def __init__(self, mate: BarMate) -> None:
        self.mate = mate
        self.on = False
        self.token = ""
        self.done: deque[str] = deque(maxlen=100)  # klar, så gæsten kan få det at vide
        self.had: dict[str, str] = {}  # bestilling med alkohol -> navn, siden baren blev åbnet
        self._recent: deque[float] = deque(maxlen=PER_MINUTE)

    def load(self, data: Any) -> None:
        if isinstance(data, dict) and isinstance(token := data.get("token"), str):
            self.token = token if len(token) >= 20 else ""
            self.on = bool(data.get("on")) and bool(self.token)
            had = data.get("had")
            self.had = {str(k): str(v) for k, v in had.items()} if isinstance(had, dict) else {}

    def save(self) -> dict[str, Any]:
        return {"on": self.on, "token": self.token, "had": self.had}

    async def change(self, on: bool, renew: bool) -> None:
        if on and (renew or not self.token):
            self.token = secrets.token_urlsafe(18)
        self.on = on
        await self.mate.changed()

    def knows(self, token: str) -> bool:
        return self.on and hmac.compare_digest(self.token.encode(), token.encode())

    def public(self) -> dict[str, Any]:
        """Linkene, som skærmen viser. Er begge adresser ens, er der kun ét."""
        links = []
        for kind in ("internal", "external") if self.on else ():
            try:
                base = get_url(
                    self.mate.hass,
                    allow_internal=kind == "internal",
                    allow_external=kind == "external",
                    allow_cloud=kind == "external",
                )
            except NoURLAvailableError:
                continue
            url = f"{base}{URL}/{self.token}"
            if url not in [x["url"] for x in links]:
                links.append({"kind": kind, "url": url})
        return {"on": self.on, "links": links, "path": f"{URL}/{self.token}" if self.on else ""}

    def drinks(self) -> list[dict[str, Any]]:
        """Det, der kan laves nu, og som står på kortet. Er intet valgt, er alt på kortet."""
        known = {r["id"] for r in self.mate.bar.recipes}  # en slettet drink må ikke tømme kortet
        chosen = known.intersection(self.mate.settings["guest_menu"])
        return [r for r in self.mate.ready() if not chosen or r["id"] in chosen]

    def menu(self) -> dict[str, Any]:
        mate = self.mate
        kinds = mate.catalog["kinds"]
        drinks = []
        for recipe in self.drinks() if mate.open else []:
            used = [i[0] for i in recipe["ing"] if i[0] in kinds and i[0] != "ice"]
            drinks.append(
                {
                    **{key: recipe.get(key, "") for key in ("id", "name", "en", "glass", "col")},
                    "tags": recipe["tags"],
                    "ing": recipe["ing"],
                    "has": {k: [kinds[k]["da"], kinds[k]["en"]] for k in used},
                    "strong": any(kinds[k].get("abv") for k in used),
                }
            )
        return {
            "name": mate.settings["name"],
            "keeper": mate.settings["keeper"],
            "language": mate.settings["language"],
            "open": mate.open,
            "max": mate.settings["guest_max"],
            # Kun om der er en mærkedag i dag, aldrig hvis
            "season": mate.settings["season"],
            "special": any(d["day"] == f"{dt_util.now():%m-%d}" for d in mate.settings["days"]),
            "drinks": drinks,
            "waiting": [w["id"] for w in mate.bar.orders()],
            "done": list(self.done),
        }

    async def order(self, data: Any) -> str:
        """Læg en bestilling i baren. Giver dens id, så gæsten kan se, når den er klar."""
        mate = self.mate
        if not mate.open:
            raise BarError("closed")
        if not isinstance(data, dict):
            raise BarError("text")
        now = time.monotonic()
        if len(self._recent) == PER_MINUTE and now - self._recent[0] < 60:
            raise BarError("busy")
        if len(mate.bar.orders()) >= MAX_WAITING:
            raise BarError("busy")
        wish: dict[str, Any] = {"who": data.get("who"), "text": data.get("text"), "order": True}
        wish["at"] = dt_util.now().isoformat(timespec="seconds")
        if not isinstance(wish["who"], str) or not wish["who"].strip():
            raise BarError("who")
        if (key := data.get("recipe")) is not None:
            drink = next((r for r in self.drinks() if r["id"] == key), None)
            if drink is None:
                raise BarError("recipe")
            wish.update(recipe=drink["id"], text=mate.title(drink))
        elif not isinstance(wish["text"], str):
            raise BarError("text")
        # Et ønske med egne ord kan være hvad som helst, så det tæller som en med alkohol
        strong = key is None or "zero" not in drink["tags"]
        name, most = norm(wish["who"])[:30].strip(), mate.settings["guest_max"]
        if strong and most and list(self.had.values()).count(name) >= most:
            raise BarError("limit")
        self._recent.append(now)
        wish["id"] = new_id()
        if strong:
            self.had[wish["id"]] = name
        try:
            return (await mate.add_wish(wish))["id"]
        except BarError:
            self.had.pop(wish["id"], None)
            raise


def _guests(request: web.Request, token: str) -> Guests | None:
    mate = request.app[KEY_HASS].data.get(DOMAIN, {}).get("mate")
    return mate.guests if mate and mate.guests.knows(token) else None


class GuestPage(HomeAssistantView):
    """Selve siden."""

    url = URL + "/{token}"
    name = "api:barmate:guest"
    requires_auth = False

    async def get(self, request: web.Request, token: str) -> web.Response:
        hass = request.app[KEY_HASS]
        if _guests(request, token) is None:
            return web.Response(status=404, text="404", headers=HEADERS)
        page = await hass.async_add_executor_job(
            (Path(__file__).parent / "frontend" / "guest.html").read_text, "utf-8"
        )
        script = hass.data[DOMAIN]["url"].replace("barmate.js", "guest.js")
        return web.Response(
            text=page.replace("{{script}}", script), content_type="text/html", headers=HEADERS
        )


class GuestMenu(HomeAssistantView):
    """Hvad der kan bestilles, og bestillingerne."""

    url = URL + "/{token}/menu"
    name = "api:barmate:guest:menu"
    requires_auth = False

    async def get(self, request: web.Request, token: str) -> web.Response:
        if (guests := _guests(request, token)) is None:
            return self.json_message("unknown", 404)
        return self.json(guests.menu(), headers={"Cache-Control": "no-store"})

    async def post(self, request: web.Request, token: str) -> web.Response:
        if (guests := _guests(request, token)) is None:
            return self.json_message("unknown", 404)
        if request.content_length is None or request.content_length > MAX_BODY:
            return self.json_message("text", 413)
        try:
            return self.json({"id": await guests.order(await request.json())})
        except BarError as err:
            return self.json_message(str(err), 429 if str(err) == "busy" else 400)
        except ValueError:
            return self.json_message("text", 400)
