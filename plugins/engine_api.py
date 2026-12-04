"""Адреса движка намерений для окна и 3D-сферы: /api/engine/* (состояние, трасса, «Стоп», подтверждения, сухой прогон)."""

import core
from cognition import api, intent_engine

for _m, _p, _h in api.build_routes(intent_engine.get_engine, intent_engine.engine_enabled):
    if not any(r[0] == _m and r[1] == _p for r in core.API_ROUTES):      # перезагрузка плагинов не дублирует адреса
        core.API_ROUTES.append((_m, _p, _h))
