"""The neural sphere is the core of Jarvis's own window: «покажи нейроядро» turns it on on the home screen.

web/jarvis_neural_core.html is shown inside the window (an iframe, /neural?embed=1) and shows what Jarvis really does:
a command heard, the route through the nodes, the answer, the voice level. It needs the internet once for its 3D
library; without it the window keeps the old globe. In «Персонализация» the core can be switched: sphere, globe, ball.
The page also works on its own with the cognitive graph's server (prime/interfaces/events_server.py), but Jarvis
does not open or start it: that is a developer's tool, not a second version of the window.
"""
from __future__ import annotations

import core
from core import Ctx, skill

PAGE = core.BASE / "web" / "jarvis_neural_core.html"


@skill("neural.open", title={"ru": "Включить нейро-сферу на главной (вместо глобуса)"},
       patterns={"ru": [r"^(?:джарвис )?(?:покажи|открой|включи|верни|поставь) (?:мне )?(?:на главной )?(?:3d |трёхмерное |трехмерное )?(?:нейро\s?ядро|нейронное ядро|нейросеть|нейро\s?сферу|сферу|3d ядро|3d сферу)$"]},
       examples={"ru": ["Покажи нейроядро", "Включи нейро-сферу"]}, priority=5)
def neural_open(ctx: Ctx) -> str:
    if not PAGE.exists():
        return "Страницы нейро-сферы нет в проекте: web/jarvis_neural_core.html."
    core.emit({"type": "core", "v": "neural"})
    return "Включил нейро-сферу на главной. Вернуть глобус: «включи глобус»."


@skill("neural.globe", title={"ru": "Вернуть глобус вместо нейро-сферы"},
       patterns={"ru": [r"^(?:джарвис )?(?:верни|включи|покажи|поставь) (?:мне )?(?:на главной )?(?:старый )?(?:глобус|земной шар|шар)$"]},
       examples={"ru": ["Включи глобус"]}, priority=5)
def neural_globe(ctx: Ctx) -> str:
    core.emit({"type": "core", "v": "globe"})
    return "Вернул глобус на главной."


@core.api_route("GET", "/neural")
async def neural_page(_r):
    from aiohttp import web
    if not PAGE.exists():
        raise web.HTTPNotFound()
    return web.FileResponse(PAGE, headers={"Cache-Control": "no-store"})
