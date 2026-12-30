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
    assert not bad, bad
    await guest.context.close()
    await do("guest", on=False)
    await do("open", open=False)
