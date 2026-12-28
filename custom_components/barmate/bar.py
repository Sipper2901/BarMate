"""Baren uden Home Assistant: flasker, opskrifter, ønsker og regnestykket bag "Kan laves nu".

frontend/logic.js regner på samme måde, og testene holder de to op mod hinanden.
"""

from __future__ import annotations

import copy
import json
import math
import re
import secrets
import unicodedata
from datetime import date
from pathlib import Path
from typing import Any

MAX_ITEMS = 500
MAX_LOG = 100
MAX_LIST = 200
MAX_INGREDIENTS = 30
BOTTLE = "bottle"  # i loggen: hældt op uden at være en drink
ALCOHOL = ("spirit", "liqueur", "wine")
NOT_REQUIRED = ("gar", "opt")
GLASSES = ("low", "high", "martini", "margarita", "wine", "flute", "shot", "mug")
METHODS = ("shake", "stir", "build", "hot", "layer")
ROLES = ("", "mud", "top", "gar", "opt", "float", "sink", "hot")
UNITS = ("", "leaf", "slice", "tsp", "dash", "stk", "pinch", "cl", "rim", "sprig")
COLOUR = re.compile(r"^#[0-9a-fA-F]{6}\Z")
DAY = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
KEY = re.compile(r"^[A-Za-z0-9_-]{1,40}\Z")

ENTITIES = {"todo": ("todo",), "scene": ("scene", "script"), "ai": ("ai_task",)}

DEFAULTS: dict[str, Any] = {
    "name": "BarMate",
    "keeper": "",
    "language": "auto",
    "low": 25,
    "menumate": True,
    "pair": False,
    "voice": True,
    "todo": "",
    "scene": "",
    "ai": "",
    "exclude": [],
}


class BarError(ValueError):
    """Noget, brugeren har skrevet, kan ikke bruges."""


def load_catalog() -> dict[str, Any]:
    """Læs opskrifterne. Kaldes uden for Home Assistants tråd."""
    path = Path(__file__).parent / "frontend" / "catalog.json"
    return json.loads(path.read_text(encoding="utf-8"))


def norm(text: str) -> str:
    text = unicodedata.normalize("NFC", str(text or "").lower())
    return re.sub(r"\s+", " ", re.sub("[’´`]", "'", text)).strip()


def guess(catalog: dict[str, Any], name: str, *, whole: bool = False) -> str | None:
    """Det længste kendte ord, der står som et helt ord (eller starten af et) i navnet.

    Med whole tæller kun hele ord, så "sukkerærter" ikke bliver til sukker. Et ord for spiritus
    vinder over frugt og juice, så "Rhubarb & Ginger Gin" er gin og ikke ingefær.
    """
    text = norm(name)
    best, size = None, 0
    for key, kind in catalog["kinds"].items():
        for word in kind["syn"]:
            weight = len(word) + (100 if kind["g"] in ALCOHOL else 0)
            if weight <= size:
                continue
            at = text.find(word)
            while at >= 0:
                before = text[at - 1] if at else " "
                after = text[at + len(word)] if at + len(word) < len(text) else " "
                if not before.isalnum() and (not after.isalnum() or (len(word) >= 5 and not whole)):
                    best, size = key, weight
                    break
                at = text.find(word, at + 1)
    return best


def says(text: str, word: str) -> bool:
    """Står ordet i retten? "=ost" er kun hele ordet, "*bøf" også sidst i et ord, ellers starten."""
    mode, plain = (word[0], word[1:]) if word[0] in "=*" else ("", word)
    at = text.find(plain)
    while at >= 0:
        start = at == 0 or not text[at - 1].isalnum()
        end = at + len(plain)
        whole = end == len(text) or not text[end].isalnum()
        if mode == "*" or (start and (mode == "" or whole)):
            return True
        at = text.find(plain, at + 1)
    return False


def _text(value: Any, limit: int, what: str, *, required: bool = True) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()[:limit]
    if required and not text:
        raise BarError(what)
    return text


def _number(value: Any, low: float, high: float, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float) or not low <= value <= high:
        raise BarError(what)
    return round(float(value), 2)


def _day(value: Any) -> str:
    """En dato som 2026-12-28."""
    if not isinstance(value, str) or not DAY.match(value):
        raise BarError("opened")
    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as err:
        raise BarError("opened") from err


def _key(value: Any, what: str) -> str:
    if not isinstance(value, str) or not KEY.match(value):
        raise BarError(what)
    return value


def _round(value: float) -> float:
    """To decimaler, afrundet som i JavaScript, så skærmen og Home Assistant altid er enige."""
    return math.floor(value * 100 + 0.5) / 100


def new_id() -> str:
    return secrets.token_hex(5)


class Bar:
    """Alt, der gemmes, og de ændringer, man kan lave."""

    def __init__(self, catalog: dict[str, Any], data: dict[str, Any] | None = None) -> None:
        self.catalog = catalog
        self.kinds: dict[str, Any] = catalog["kinds"]
        self.data = self._clean(data or {})

    def _clean(self, data: dict[str, Any]) -> dict[str, Any]:
        """Tag kun det, der kan bruges, så en ødelagt fil aldrig lukker baren."""

        def keep(key: str, check: Any, limit: int) -> list[Any]:
            out = []
            rows = data.get(key)
            for row in rows if isinstance(rows, list) else []:
                try:
                    out.append(check(row))
                except (BarError, TypeError, KeyError, AttributeError, ValueError):
                    continue
            unique = {row["id"]: row for row in out}  # to med samme id ville følges ad
            return list(unique.values())[:limit]

        ratings = {}
        rows = data.get("ratings")
        for key, row in (rows if isinstance(rows, dict) else {}).items():
            try:
                ratings[_key(key, "recipe")] = self._rating(row)
            except (BarError, TypeError, AttributeError):
                continue
        try:
            settings = self._settings({**DEFAULTS, **(data.get("settings") or {})})
        except (BarError, TypeError):
            settings = copy.deepcopy(DEFAULTS)
        log = data.get("log")
        return {
            "settings": settings,
            "items": keep("items", self._item, MAX_ITEMS),
            "recipes": keep("recipes", self._recipe, MAX_LIST),
            "ratings": ratings,
            "wishes": keep("wishes", self._wish, MAX_LIST),
            "log": keep("log", self._log, len(log))[-MAX_LOG:] if isinstance(log, list) else [],
        }

    # ---- kontrol af det, der kommer ind ----

    def _item(self, row: dict[str, Any]) -> dict[str, Any]:
        kind = row.get("kind")
        if kind not in self.kinds:
            raise BarError("kind")
        item = {
            "id": _key(row.get("id") or new_id(), "id"),
            "name": _text(row.get("name"), 80, "name"),
            "kind": kind,
            "size": _number(row.get("size", self.kinds[kind]["size"]), 1, 1000, "size"),
            "left": _number(row.get("left", 0), 0, 100_000, "left"),
        }
        if row.get("price") is not None:
            item["price"] = _number(row["price"], 0, 1_000_000, "price")
        if row.get("abv") is not None:
            item["abv"] = _number(row["abv"], 0, 96, "abv")
        if row.get("photo"):
            item["photo"] = _key(row["photo"], "photo")
        if row.get("opened"):
            item["opened"] = _day(row["opened"])
        if row.get("keep") is True:
            item["keep"] = True  # må ikke røres: tæller med på hylden, men bruges aldrig
        if row.get("est") is True and "price" in item:
            item["est"] = True  # prisen er AI'ens skøn
        return item

    def _recipe(self, row: dict[str, Any]) -> dict[str, Any]:
        lines = row.get("ing")
        if not isinstance(lines, list) or not 1 <= len(lines) <= MAX_INGREDIENTS:
            raise BarError("ingredients")
        ing: list[list[Any]] = []
        for line in lines:
            kind, amount, role, unit = (*line, "", "")[:4] if len(line) == 2 else (*line, "")[:4]
            if kind not in self.kinds or role not in ROLES or unit not in UNITS:
                raise BarError("ingredients")
            ing.append([kind, _number(amount, 0.01, 200, "amount"), role, unit])
        glass, how = row.get("glass", "low"), row.get("how", "build")
        colour = row.get("col", "#eebc62")
        if glass not in GLASSES or how not in METHODS or not COLOUR.match(str(colour)):
            raise BarError("recipe")
        return {
            "id": _key(row.get("id") or f"own-{new_id()}", "id"),
            "name": _text(row.get("name"), 60, "name"),
            "own": True,
            "glass": glass,
            "how": how,
            "col": colour,
            "tags": [t for t in row.get("tags", []) if isinstance(t, str) and KEY.match(t)][:10],
            "ing": ing,
        }

    @staticmethod
    def _rating(row: dict[str, Any]) -> dict[str, Any]:
        out: dict[str, Any] = {"stars": int(_number(row.get("stars", 0), 0, 5, "stars"))}
        if row.get("photo"):
            out["photo"] = _key(row["photo"], "photo")
        if note := _text(row.get("note"), 300, "note", required=False):
            out["note"] = note
        return out

    @staticmethod
    def _wish(row: dict[str, Any]) -> dict[str, Any]:
        out = {
            "id": _key(row.get("id") or new_id(), "id"),
            "who": _text(row.get("who"), 30, "who", required=False),
            "text": _text(row.get("text"), 140, "text"),
        }
        if row.get("recipe"):
            out["recipe"] = _key(row["recipe"], "recipe")
        if row.get("order") is True:
            out["order"] = True  # bestilt af en gæst og ikke lavet endnu
        return out

    @staticmethod
    def _log(row: dict[str, Any]) -> dict[str, Any]:
        used = [
            {"id": str(use["id"]), "amt": _number(use["amt"], 0, 10_000, "amount")}
            for use in row.get("used", [])
        ]
        return {
            "id": _key(row.get("id") or new_id(), "id"),
            "recipe": _key(row["recipe"], "recipe"),
            "servings": int(_number(row.get("servings", 1), 1, 24, "servings")),
            "at": _text(row.get("at"), 40, "at", required=False),
            "used": used,
        }

    def _settings(self, row: dict[str, Any]) -> dict[str, Any]:
        language = row.get("language", "auto")
        if language not in ("auto", "da", "en"):
            raise BarError("language")
        for key, domains in ENTITIES.items():
            if (entity := row.get(key)) and str(entity).split(".")[0] not in domains:
                raise BarError(key)
        exclude = row.get("exclude", [])
        return {
            "name": _text(row.get("name"), 24, "name", required=False) or DEFAULTS["name"],
            "keeper": _text(row.get("keeper"), 14, "keeper", required=False),
            "language": language,
            "low": int(_number(row.get("low", 25), 5, 90, "low")),
            "menumate": bool(row.get("menumate", True)),
            "pair": bool(row.get("pair", False)),
            "voice": bool(row.get("voice", True)),
            "todo": _text(row.get("todo"), 255, "todo", required=False),
            "scene": _text(row.get("scene"), 255, "scene", required=False),
            "ai": _text(row.get("ai"), 255, "ai", required=False),
            "exclude": [e for e in exclude if isinstance(e, str)][:200]
            if isinstance(exclude, list)
            else [],
        }

    # ---- ændringer ----

    @staticmethod
    def _put(rows: list[dict[str, Any]], row: dict[str, Any], limit: int) -> None:
        for index, old in enumerate(rows):
            if old["id"] == row["id"]:
                rows[index] = row
                return
        if len(rows) >= limit:
            raise BarError("full")
        rows.append(row)

    def _pour(self, item: dict[str, Any], left: float, day: str) -> None:
        """Sæt mængden, og husk, hvornår den åbne flaske blev åbnet."""
        before, item["left"] = item["left"], round(max(0, left), 2)
        self._opened(item, before, day)

    def _opened(self, item: dict[str, Any], before: float, day: str) -> None:
        size, after = item["size"], item["left"]
        if self.kinds[item["kind"]]["u"] != "cl" or not round(after % size, 2):
            item.pop("opened", None)  # ingen flaske er åben
        elif (
            DAY.match(day)
            and after < before
            and (not round(before % size, 2) or math.ceil(after / size) < math.ceil(before / size))
        ):
            item["opened"] = day

    def save_items(self, items: list[dict[str, Any]], day: str = "") -> list[str]:
        """Gem flere ting på én gang. Er én af dem forkert, gemmes ingen."""
        rows, saved = list(self.data["items"]), []
        for raw in items:
            item = self._item(raw)
            old = next((i for i in rows if i["id"] == item["id"]), None)
            # Har nogen selv skrevet en ny dato, gælder den
            if old and day and item.get("opened") in (None, old.get("opened")):
                self._opened(item, old["left"], day)
            elif self.kinds[item["kind"]]["u"] != "cl" or not round(item["left"] % item["size"], 2):
                item.pop("opened", None)
            self._put(rows, item, MAX_ITEMS)
            saved.append(item["id"])
        self.data["items"] = rows
        return saved

    def remove(self, what: str, key: str) -> None:
        if what not in ("items", "recipes", "wishes"):
            raise BarError("what")
        rows = [row for row in self.data[what] if row["id"] != key]
        if len(rows) == len(self.data[what]):
            raise BarError("not_found")
        self.data[what] = rows
        if what == "recipes":
            self.data["ratings"].pop(key, None)

    def save_recipe(self, row: dict[str, Any]) -> str:
        recipe = self._recipe(row)
        if any(recipe["id"] == known["id"] for known in self.catalog["recipes"]):
            raise BarError("id")
        self._put(self.data["recipes"], recipe, MAX_LIST)
        return recipe["id"]

    def rate(self, recipe: str, row: dict[str, Any]) -> None:
        self.recipe(recipe)
        self.data["ratings"][recipe] = self._rating(row)

    def wish(self, row: dict[str, Any]) -> dict[str, Any]:
        wish = self._wish(row)
        self._put(self.data["wishes"], wish, MAX_LIST)
        return wish

    def orders(self) -> list[dict[str, Any]]:
        return [w for w in self.data["wishes"] if w.get("order")]

    def served(self, recipe: str, servings: int) -> list[str]:
        """Drinken er lavet, så de ældste bestillinger på den er klar."""
        rows = [w for w in self.orders() if w.get("recipe") == recipe][:servings]
        for row in rows:
            self.data["wishes"].remove(row)
        return [row["id"] for row in rows]

    def settings(self, row: dict[str, Any]) -> None:
        self.data["settings"] = self._settings({**self.data["settings"], **row})

    def restore(self, data: dict[str, Any]) -> None:
        """Hent en sikkerhedskopi. Den skal ligne en bar, ellers røres intet."""
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise BarError("backup")
        self.data = self._clean(data)

    def add_missing(self, data: dict[str, Any]) -> int:
        """Tilføj det fra en sikkerhedskopi, som ikke er her. Alt eller intet."""
        if not isinstance(data, dict) or not isinstance(data.get("items"), list):
            raise BarError("backup")
        new = Bar(self.catalog, data).data
        result: dict[str, list[dict[str, Any]]] = {}
        renamed: dict[str, str] = {}
        added = 0
        for what, limit in (("items", MAX_ITEMS), ("recipes", MAX_LIST), ("wishes", MAX_LIST)):

            def same(row: dict[str, Any]) -> tuple[Any, ...]:
                """Det, der gør to ens for et menneske. Id'et kan være forskelligt."""
                return (
                    norm(row.get("name") or row.get("text")),
                    row.get("kind"),
                    row.get("size"),
                    norm(row.get("who", "")),
                )

            rows = self.data[what]
            known, ids = {same(row) for row in rows}, {row["id"] for row in rows}
            wanted = [row for row in new[what] if same(row) not in known]
            if len(rows) + len(wanted) > limit:
                raise BarError("full")
            for row in wanted:
                old = row["id"]
                if old in ids:
                    row["id"] = f"own-{new_id()}" if what == "recipes" else new_id()
                    renamed[old] = row["id"]
            result[what] = [*rows, *wanted]
            added += len(wanted)
        self.data.update(result)
        mine = {recipe["id"] for recipe in self.recipes}
        for old, rating in new["ratings"].items():
            key = renamed.get(old, old)
            if key in mine:
                self.data["ratings"].setdefault(key, rating)
        return added

    def clear(self) -> None:
        self.data = self._clean({"settings": self.data["settings"]})

    def made(self, recipe: str, servings: int, used: list[dict[str, Any]], when: str) -> list[Any]:
        """Træk det brugte fra. Giver det, der hører til MenuMates lager."""
        self.recipe(recipe)
        # Alt kontrolleres, før noget hældes op, så en fejl aldrig efterlader halve ændringer
        checked = [(str(row["id"]), _number(row["amt"], 0, 10_000, "amount")) for row in used]
        mine = {item["id"]: item for item in self.data["items"]}
        done, other = [], []
        for key, amount in checked:
            if (item := mine.get(key)) is not None:
                taken = round(min(amount, item["left"]), 2)
                self._pour(item, item["left"] - taken, when[:10])
                done.append({"id": key, "amt": taken})
            elif key.startswith("mm-"):
                other.append({"id": key, "amt": amount})
        self.data["log"].append(
            {"id": new_id(), "recipe": recipe, "servings": servings, "at": when, "used": done}
        )
        self.data["log"] = self.data["log"][-MAX_LOG:]
        return other

    def use_bottle(self, wanted: str, amount: float | None, when: str) -> dict[str, Any]:
        """Hæld op af en flaske uden at lave en drink. Uden mængde bruges resten af den åbne."""
        name = norm(wanted)
        rows = [i for i in self.data["items"] if i["id"] == wanted]
        rows = rows or [i for i in self.data["items"] if name and norm(i["name"]) == name]
        rows = [i for i in rows if self.kinds[i["kind"]]["u"] == "cl"]
        if not rows:
            raise BarError("bottle")
        if all(i.get("keep") for i in rows):
            raise BarError("locked")
        item = next((i for i in rows if i["left"] > 0 and not i.get("keep")), None)
        if item is None:
            raise BarError("empty")
        if amount is None:
            amount = self.open_left(item)
        taken = round(min(_number(amount, 0.1, 10_000, "amount"), item["left"]), 2)
        self._pour(item, item["left"] - taken, when[:10])
        log = {
            "id": new_id(),
            "recipe": BOTTLE,
            "servings": 1,
            "at": when,
            "used": [{"id": item["id"], "amt": taken}],
        }
        self.data["log"] = [*self.data["log"], log][-MAX_LOG:]
        return {
            "id": item["id"],
            "name": item["name"],
            "used": taken,
            "left": item["left"],
            "log": log["id"],
        }

    def set_prices(self, prices: dict[str, float]) -> int:
        """Skriv skøn på flasker uden pris. En pris, nogen selv har skrevet, røres ikke."""
        found = 0
        for item in self.data["items"]:
            if "price" not in item and (price := prices.get(item["id"])):
                item["price"], item["est"] = price, True
                found += 1
        return found

    def undo(self, key: str | None = None) -> None:
        """Fortryd en drink, og hæld tilbage på flaskerne. Uden key er det den seneste."""
        rows = self.data["log"]
        row = next((r for r in reversed(rows) if key is None or r["id"] == key), None)
        if row is None:
            raise BarError("nothing")
        rows.remove(row)
        mine = {item["id"]: item for item in self.data["items"]}
        for use in row["used"]:
            if (item := mine.get(use["id"])) is not None:
                self._pour(item, item["left"] + use["amt"], "")

    # ---- opslag ----

    @property
    def recipes(self) -> list[dict[str, Any]]:
        return [*self.catalog["recipes"], *self.data["recipes"]]

    def recipe(self, key: str) -> dict[str, Any]:
        for recipe in self.recipes:
            if recipe["id"] == key:
                return recipe
        raise BarError("recipe")

    def find_recipe(self, text: str) -> dict[str, Any]:
        """Find en drink på navn eller id."""
        wanted = norm(text)
        for recipe in self.recipes:
            names = {recipe["id"], norm(recipe["name"]), norm(recipe.get("en", ""))}
            if wanted and wanted in names:
                return recipe
        raise BarError("recipe")

    def _ways(self, kind: str) -> list[tuple[str, float]]:
        """Tingen selv, frugten den presses af, og til sidst det, der kan erstatte den."""

        def own(key: str) -> list[tuple[str, float]]:
            source = self.kinds[key].get("from")
            return [
                (key, 1.0),
                *([(source[0], 1 / source[1] if source[1] else 0.0)] if source else []),
            ]

        out = own(kind)
        for other in self.kinds[kind].get("alt", []):
            out += own(other)
        return out

    def _take(self, pool: list[dict[str, Any]], kind: str, need: float) -> list[Any] | None:
        if self.kinds[kind]["u"] == "-":
            found = next((i for i in pool if i["kind"] == kind and i["left"] > 0), None)
            return [{"id": found["id"], "amt": 0}] if found else None
        mine = sorted(
            (i for i in pool if i["kind"] == kind and i["left"] > 0.001),
            key=lambda i: (i["left"] / i["size"], i.get("price") or 0, i["id"]),
        )
        if _round(sum(i["left"] for i in mine)) + 0.001 < need:
            return None
        used = []
        for item in mine:
            amount = _round(min(need, item["left"]))
            if amount <= 0:
                break
            item["left"] = _round(item["left"] - amount)
            need = _round(need - amount)
            used.append({"id": item["id"], "amt": amount})
            if need <= 0.001:
                break
        return used

    def plan(
        self, recipe: dict[str, Any], servings: int = 1, extra: list[dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Kan drinken laves, hvad mangler der, og hvad bliver brugt?"""
        pool = [
            dict(i)
            for i in [*self.data["items"], *(extra or [])]
            if i["left"] > 0 and not i.get("keep")
        ]
        missing: list[str] = []
        used: list[dict[str, Any]] = []
        for line in recipe["ing"]:
            kind, amount = line[0], line[1]
            if kind == "water":
                continue
            got = None
            for other, factor in self._ways(kind):
                got = self._take(pool, other, _round(amount * servings * factor))
                if got is not None:
                    break
            if got is not None:
                used += [u for u in got if u["amt"] > 0]
            elif (line[2] if len(line) > 2 else "") not in NOT_REQUIRED and kind not in missing:
                missing.append(kind)
        return {"ok": not missing, "missing": missing, "used": used}

    def can_make(self, extra: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
        return [r for r in self.recipes if self.plan(r, extra=extra)["ok"]]

    def _food(self, dish: str) -> dict[str, Any] | None:
        text = norm(dish)
        return next(
            (f for f in self.catalog["food"] if any(says(text, w) for w in f["words"])), None
        )

    def bottles_for(self, dish: str) -> list[dict[str, Any]]:
        """Egne flasker, der passer til maden. Bedst først, og den åbne før den nye."""
        if (rule := self._food(dish)) is None:
            return []
        free = sorted(
            (i for i in self.data["items"] if i["left"] > 0 and not i.get("keep")),
            key=lambda i: (i["left"] / i["size"], i["id"]),
        )
        return [i for kind in rule["kinds"] for i in free if i["kind"] == kind]

    def glass(self, item: dict[str, Any]) -> int:
        """Et almindeligt glas i cl: vin, hedvin eller snaps."""
        kind = self.kinds[item["kind"]]
        if kind["g"] != "wine":
            return 3
        return 15 if kind["abv"] < 15 else 6

    def open_left(self, item: dict[str, Any]) -> float:
        """Hvad der er i den åbne flaske. Er ingen åben, er det en hel."""
        rest = round(item["left"] % item["size"], 2)
        return rest or min(item["left"], item["size"])

    def drink_first(self, today: date) -> list[tuple[dict[str, Any], int]]:
        """Åbne flasker og antal dage. Det, der taber smagen hurtigst, kommer først."""
        rows = []
        for item in self.data["items"]:
            if item.get("keep") or item["left"] <= 0 or "opened" not in item:
                continue
            days = max(0, (today - date.fromisoformat(item["opened"])).days)
            rows.append((-days / self.kinds[item["kind"]].get("life", 365), item["id"], item, days))
        return [(item, days) for _, _, item, days in sorted(rows, key=lambda r: r[:2])]

    def pair_food(
        self, dish: str, extra: list[dict[str, Any]] | None = None
    ) -> dict[str, Any] | None:
        """Hvad på hylden passer til maden? None, når intet gør."""
        if (rule := self._food(dish)) is None:
            return None
        bottle = next(iter(self.bottles_for(dish)), None)
        fits = []
        for recipe in self.recipes:
            hits = len(set(rule["tags"]) & set(recipe["tags"]))
            if hits >= 2 and not {"hot", "shot", "zero"} & set(recipe["tags"]):
                fits.append((-hits, recipe["id"], recipe))
        ready = [r for _, _, r in sorted(fits, key=lambda f: f[:2]) if self.plan(r, 1, extra)["ok"]]
        return {"bottle": bottle, "drinks": ready[:2]} if bottle or ready else None

    def count(self) -> int:
        """Antal flasker med alkohol, talt med den åbne."""
        return sum(
            math.ceil(round(i["left"] / i["size"], 2))
            for i in self.data["items"]
            if self.kinds[i["kind"]]["g"] in ALCOHOL
        )

    def value(self) -> int:
        return round(
            sum(i["left"] / i["size"] * i["price"] for i in self.data["items"] if "price" in i)
        )

    def low(self) -> list[dict[str, Any]]:
        limit = self.data["settings"]["low"]
        return [
            i
            for i in self.data["items"]
            if (
                i["left"] <= i["size"] * limit / 100
                if self.kinds[i["kind"]]["u"] == "cl"
                else i["left"] <= 0
            )
        ]


# ---- MenuMates lager ----

TO_CL = {"cl": 1.0, "dl": 10.0, "l": 100.0, "ml": 0.1, "liter": 100.0}
ONLY_FROM_KITCHEN = ("mixer", "fresh")
# Varer med et kendt ord i navnet, som ikke hører til i en drink
NOT_DRINK = re.compile(
    r"\b(cheese|ost|marmelade|jam|chips|yoghurt|skyr|kage|cake|dressing|sæbe|soap)\b"
)


def from_menumate(catalog: dict[str, Any], rows: Any) -> list[dict[str, Any]]:
    """Gør MenuMates varer til ting på en hylde. Kun det, der hører til i en drink, tages med.

    Mængden regnes kun med, når enheden kan regnes om. Ellers tæller varen som "er der".
    """
    out = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict) or not (name := str(row.get("name") or "").strip()):
            continue
        kind = None if NOT_DRINK.search(norm(name)) else guess(catalog, name, whole=True)
        info = catalog["kinds"].get(kind or "")
        if (
            info is None
            or info["g"] not in ONLY_FROM_KITCHEN
            or (row.get("frozen") and kind != "ice")
        ):
            continue
        amount, unit = row.get("amount"), norm(row.get("unit") or "")
        known = isinstance(amount, int | float) and not isinstance(amount, bool)
        if known and amount <= 0:
            continue
        item = {"id": f"mm-{norm(name)}", "name": name, "kind": kind, "size": info["size"]}
        item["text"] = str(row.get("text") or name)
        if info["u"] == "-":
            item["left"] = 1.0
        elif info["u"] == "cl":
            if known and unit in TO_CL:
                item["left"], item["unit"] = round(amount * TO_CL[unit], 2), unit
            else:
                count = amount if known and unit in ("stk", "ds", "fl", "pk", "") else 1
                item["left"] = round(info["size"] * count, 2)
        else:
            item["left"] = float(amount) if known and unit in ("stk", "") else 1.0
            if known and unit in ("stk", ""):
                item["unit"] = "stk"
        out.append(item)
    return out


def menumate_change(item: dict[str, Any], amount: float) -> dict[str, Any] | None:
    """Det kald, der trækker fra i MenuMate. None, når mængden ikke kan regnes om."""
    unit = item.get("unit")
    if unit is None or amount <= 0:
        return None
    # Frugt trækkes fra i hele stykker, når der er brugt mere end en skive
    taken = amount / TO_CL[unit] if unit in TO_CL else round(amount)
    if taken <= 0:
        return None
    return {"name": item["name"], "unit": unit, "change": -round(taken, 3)}
