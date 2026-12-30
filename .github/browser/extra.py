"""Gæstemenuen fra ende til anden, som en gæst ser den. Med SHOTS=mappe gemmes billeder."""

from __future__ import annotations

import asyncio
import os
from typing import Any

import __main__ as main


async def run(page: Any, house: Any, base: str) -> None:
    async def shot(name: str, where: Any) -> None:
        if folder := os.environ.get("SHOTS"):
            await where.wait_for_timeout(400)
            await where.screenshot(path=f"{folder}/{name}.png")

    async def do(action: str, **data: Any) -> Any:
        return await house.ask({"type": "barmate/do", "action": action, "data": data})

    await do("open", open=True)
    await do("guest", on=True)
    await page.goto(f"{base}/barmate", timeout=90000)
    panel = page.locator("barmate-panel")
    await panel.wait_for(timeout=60000)
    path = await panel.evaluate("(el) => el.s.guest.path")
    bad: list[str] = []
    guest = await main.new_page(page.context.browser, house, 390, "gæsten", bad, [])
    await guest.goto(base + path, timeout=90000)
    await guest.locator("#who").fill("Anna", timeout=60000)

    async def slow(route: Any) -> None:
        await asyncio.sleep(0.6 if route.request.method == "POST" else 0)
        await route.continue_()

    await guest.route("**/menu", slow)
    for n in range(2):  # efter to med alkohol bliver der foreslået vand
        assert not await guest.locator(".water").count()
        await guest.locator(".list button").first.click()
        await guest.locator("#go").click()
        if n == 0:  # skriver man et ønske, før svaret er kommet, bliver det stående
            await guest.locator("#text").fill("Noget friskt")
            await guest.locator(".mine p").first.wait_for()
            await guest.locator("#go:not([disabled])").wait_for()
            assert await guest.locator("#text").input_value() == "Noget friskt"
            await guest.locator("#text").fill("")
        await guest.locator("#go[disabled]", has_text="Vælg en drink").wait_for()
    await guest.locator(".water").wait_for()
    await shot("vand", guest)
    await guest.locator("[data-water='1']").click()
    await guest.locator(".mine p", has_text="glas").wait_for()
    await guest.locator(".water").wait_for(state="hidden")
    await guest.reload()
    await guest.locator(".mine p", has_text="glas").wait_for()
    assert not await guest.locator(".water").count()
    # En smagning får en vinder, og resultatet kan findes igen
    await do("tasting", do="start", name="Rødvin <b>", samples=["Rioja", "Chianti"], blind=True)
    await guest.reload()
    await guest.locator("[data-stars], [data-star], .stars button").last.click(timeout=60000)
    await panel.evaluate("(el) => el.s")
    for _ in range(40):
        if (await panel.evaluate("(el) => el.s.tasting.voters")) == 1:
            break
        await asyncio.sleep(0.25)
    await do("tasting", do="stop")
    await do("tasting", do="clear")
    await panel.evaluate("(el) => el.open({ type: 'newtasting' })")
    await panel.locator("[data-a=tasted]").click()
    await panel.locator("details.old summary").click()
    await shot("smagninger", page)
    for _ in range(2):  # der spørges en gang
        await panel.locator("[data-a=tasteforget]").click()
    await panel.locator("details.old").wait_for(state="detached")
    # Aftenens regnskab: to flasker med pris, en drink og to om at dele
    bottles = [{"name": "Prøvegin", "kind": "gin", "size": 70, "left": 70, "price": 140},
               {"name": "Prøvetonic", "kind": "tonic", "size": 100, "left": 100}]  # fmt: skip
    await do("items", items=bottles)
    rows = await panel.evaluate("(el) => el.s.bar.items.map((i) => [i.name, i.id])")
    gin = next(key for name, key in rows if name == "Prøvegin")
    await do("make", recipe="gin_tonic", servings=2, used=[{"id": gin, "amt": 10}])
    await panel.locator("[data-a=close]").first.click()  # smagningens vindue
    await panel.locator("nav [data-v=wishes]").click()
    await panel.locator("[data-a=bill]").click()
    await panel.locator("[data-a=billpeople][data-v='1']").click()
    await panel.locator("#bx").fill("30")
    await panel.locator("#bx").press("Tab")
    await panel.locator(".sheet.bill .figs", has_text="25").wait_for()
    await shot("regnskab", page)
    # På et langsomt net må den ene ændring ikke slette den anden eller det, der bliver skrevet
    await panel.evaluate("""(el) => { const real = el.backend.do.bind(el.backend);
        el.backend.do = async (...x) => {
            await new Promise((go) => setTimeout(go, 700)); return real(...x); };
        el.quick = () => { el.backend.do = real; }; }""")
    await panel.locator("[data-a=billpeople][data-v='1']").click()
    await panel.locator("#bx").fill("40")
    await asyncio.sleep(1)
    assert await panel.locator("#bx").input_value() == "40"
    await panel.locator("#bx").press("Tab")
    await panel.locator(".sheet.bill .figs", has_text="20").wait_for()
    await panel.evaluate("(el) => el.quick()")
    # Når flasken er ved at være tom, kan den komme på indkøbslisten eller kopieres
    sheet = panel.locator(".sheet.bill")
    await sheet.get_by_text("Der er nok tilbage").wait_for()
    assert not await panel.locator("[data-a=billshop]").count()
    await do("make", recipe="gin_tonic", servings=1, used=[{"id": gin, "amt": 55}])
    await panel.locator("[data-a=close]").first.click()
    await panel.locator("[data-a=bill]").click()
    await sheet.locator("li", has_text="Prøvegin").get_by_text("næsten tom").wait_for()
    await shot("regnskab-koeb", page)
    await panel.locator("[data-a=billshop]").click()
    await panel.locator(".toast").wait_for()
    await panel.locator("[data-a=close]").first.click()
    # Vinduet, alle Mate-apps deler: godnat og sundhedstjek
    await panel.locator("[data-a=hub]").first.click()
    hub = page.locator("dialog[open]").last
    await hub.locator("[data-v=sleep]").click()
    await hub.locator("h3", has_text="I morgen").wait_for()
    await shot("godnat", page)
    await hub.locator("[data-a=go][data-v=home]").first.click()
    await hub.locator("[data-v=health]").click()
    await hub.locator("[data-a=go][data-v=health]").click()  # tjek igen
    await hub.locator(".row b").first.wait_for()
    await shot("sundhedstjek", page)
    assert not bad, bad
    await guest.context.close()
    await do("guest", on=False)
    await do("open", open=False)
