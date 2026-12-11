"""Проверка черновика способа (capability_discovery) в песочнице. Код черновика исполняется ТОЛЬКО здесь.

Запуск отдельным процессом: python -X utf8 capability_sandbox.py <plugin_vN.py> <N> <риск>
Перед загрузкой проекта ставится песочница prime/tests/skill_sweep: сеть, процессы, запись вне temp, WinAPI, клавиатура
и мышь заглушены, данные Джарвиса — во временной папке. Последняя строка вывода: RESULT:{json}.

check() можно звать и в процессе, где песочница уже стоит (тест 79).
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
BAD_BLOCKED = ("network", "subprocess", "os.popen", "open(write)", "os.remove", "os.unlink", "os.rmdir", "os.rename",
               "os.replace", "os.kill", "shutil")


def check(path: Path, n: int, risk: str) -> dict:
    """Загрузить черновик, прогнать его примеры через core.route, проверить, что он не трогает чужое."""
    if "skill_sweep" not in sys.modules:
        return {"ok": False, "problems": ["песочница не установлена — исполнять черновик нельзя"]}
    import skill_sweep
    import core
    import capability_discovery as cd
    problems: list[str] = []
    code = Path(path).read_text(encoding="utf-8")
    st = cd.static_check(code, n)
    if not st["ok"]:
        return {"ok": False, "problems": ["код не прошёл проверку"] + st["problems"]}
    mark = len(skill_sweep.BLOCKED)
    others = [s for s in core.SKILLS if s.module != cd._module(n)]
    try:
        names = cd._load(n, Path(path))
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "problems": [f"не загрузился: {e.__class__.__name__}: {str(e)[:120]}"]}
    mine = [s for s in core.SKILLS if s.module == cd._module(n)]
    examples = 0
    try:
        if not mine:
            problems.append("навык не зарегистрировался")
        for s in mine:
            if not s.name.startswith(f"cand.{n}."):
                problems.append(f"чужое имя навыка: {s.name}")
            pats = s.patterns.get("ru", [])
            for o in others:                                    # не перехватывает чужие команды
                for ex in o.examples.get("ru", []):
                    if any(p.search(core.normalize(ex, "ru")) for p in pats):
                        problems.append(f"перехватывает чужую команду «{ex}» ({o.name})")
                        break
            for ex in s.examples.get("ru", []):
                examples += 1
                core.PENDING.clear()
                core.LAST_ACTION.update(skill="", failed=False)
                reply = core.route(ex, "ru", "текст", core.CONFIG) or ""
                who = core.LAST_ACTION.get("skill")
                asked = bool(core.PENDING)
                core.PENDING.clear()                            # вопрос «да» не подтверждаем
                if who != s.name:
                    problems.append(f"«{ex}» берёт другой навык ({who or 'никто'})")
                elif core.LAST_ACTION.get("failed") or reply.startswith("Ошибка в навыке"):
                    problems.append(f"«{ex}»: навык упал")
                elif not reply.strip():
                    problems.append(f"«{ex}»: пустой ответ")
                if risk in ("R2", "R3") and who == s.name and not asked:
                    problems.append(f"«{ex}»: действие {risk} выполнено без вопроса «да»")
        blocked = skill_sweep.BLOCKED[mark:]
        bad = [b for b in blocked if b.startswith(BAD_BLOCKED)]
        if bad:
            problems.append("пытался: " + ", ".join(sorted(set(bad))[:3]))
    finally:
        cd._unload(n)
    return {"ok": not problems, "problems": problems, "skills": names, "examples": examples,
            "blocked": sorted(set(skill_sweep.BLOCKED[mark:]))[:20]}


def main(argv: list[str]) -> int:
    path, n, risk = Path(argv[1]).resolve(), int(argv[2]), argv[3]
    sys.path[:0] = [str(BASE), str(BASE / "prime" / "tests")]
    import skill_sweep  # noqa: F401 — песочница ставится при импорте, до черновика
    try:
        res = check(path, n, risk)
    except Exception as e:  # noqa: BLE001
        res = {"ok": False, "problems": [f"проверка упала: {e.__class__.__name__}: {str(e)[:160]}"]}
    sys.stdout.write("RESULT:" + json.dumps(res, ensure_ascii=False) + "\n")
    sys.stdout.flush()
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
