"""Slå en stregkode op i den åbne varedatabase Open Food Facts. Kun tallene i koden sendes."""

from __future__ import annotations

import re
from typing import Any

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .bar import BarError, clean_code, guess

URL = "https://world.openfoodfacts.org/api/v2/product/{code}.json"
FIELDS = "product_name,product_name_da,product_name_en,brands,quantity,categories_tags,nutriments"
HEADERS = {"User-Agent": "BarMate (Home Assistant integration)"}
TIMEOUT = aiohttp.ClientTimeout(total=12)
SIZE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(cl|ml|dl|l|liter|litre)\b", re.IGNORECASE)
TO_CL = {"ml": 0.1, "cl": 1, "dl": 10, "l": 100, "liter": 100, "litre": 100}


def parse(catalog: dict[str, Any], product: Any) -> dict[str, Any] | None:
    """Gør varen til en flaske. None, når der ikke er et navn at bruge."""
    if not isinstance(product, dict):
        return None

    def text(key: str) -> str:
        value = product.get(key)
        return re.sub(r"\s+", " ", value).strip() if isinstance(value, str) else ""

    name = text("product_name_da") or text("product_name") or text("product_name_en")
    brand = text("brands").split(",")[0].strip()
    # "COCA-COLA SERVICES SA/NV" skal ikke stå foran "Coca-Cola Original"
    if brand and brand.lower().split()[0] not in name.lower():
        name = f"{brand} {name}".strip()
    if not name:
        return None
    name = name[:80].strip()
    # Navnet siger mest. Ellers bruges varegruppen, den mest præcise først ("en:gins" er gin)
    kind = guess(catalog, name)
    groups = product.get("categories_tags")
    for group in reversed(groups if isinstance(groups, list) else []):
        if kind:
            break
        words = str(group).split(":")[-1].replace("-", " ")
        kind = guess(catalog, words) or guess(catalog, words.removesuffix("s"))
    kind = kind or "other"
    info = catalog["kinds"][kind]
    size = float(info["size"])
    if info["u"] == "cl" and (found := SIZE.findall(text("quantity"))):
        amount, unit = found[-1]  # "6 x 33 cl"
        cl = round(float(amount.replace(",", ".")) * TO_CL[unit.lower()], 2)
        size = cl if 1 <= cl <= 1000 else size
    out = {"name": name, "kind": kind, "size": size, "left": size}
    facts = product.get("nutriments")
    abv = facts.get("alcohol") if isinstance(facts, dict) else None
    good = isinstance(abv, int | float) and not isinstance(abv, bool)
    if good and info.get("abv") and 0 < abv <= 96:
        out["abv"] = round(float(abv), 1)
    return out


async def lookup(hass: HomeAssistant, catalog: dict[str, Any], code: Any) -> dict[str, Any] | None:
    """Varen bag koden. None, når databasen ikke kender den."""
    code = clean_code(code)
    try:
        async with async_get_clientsession(hass).get(
            URL.format(code=code), params={"fields": FIELDS}, headers=HEADERS, timeout=TIMEOUT
        ) as response:
            if response.status == 404:
                return None
            response.raise_for_status()
            data = await response.json(content_type=None)
    except (TimeoutError, aiohttp.ClientError, ValueError) as err:
        raise BarError("lookup") from err
    if not isinstance(data, dict) or not data.get("status"):
        return None
    if (item := parse(catalog, data.get("product"))) is None:
        return None
    return {**item, "code": code}
