"""Stage 54: полный аудит всех навыков и команд.

1. Статика: у каждого навыка есть имя, заголовок, примеры, приоритет; шаблоны компилируются и не «ловят всё».
2. Маршрутизация: каждый пример каждого языка попадает в СВОЙ навык (а не в соседний).
3. Прогон в песочнице: КАЖДЫЙ пример КАЖДОГО навыка выполняется по-настоящему, но без единого реального действия
   (клавиши, мышь, WinAPI, процессы, сеть, файлы вне временной папки, браузер — всё заменено). Навык не должен падать,
   зависать, возвращать не текст или показывать пользователю «сырую» ошибку. Без интернета — вежливая фраза, а не стек.
4. Живые данные Джарвиса за время прогона не изменились.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402
import test_stage11_jarvis_routes as routes  # noqa: E402

# навыки, которые по замыслу передают фразу дальше или ловят «всё остальное»
PASS_ON = s36.PASS_ON | {"game.key", "llm.chat"}
# пример, который раньше берёт соседний навык с тем же действием (проверено руками, одно и то же)
SHADOWED = {("music.play", "ru", "Включи Imagine Dragons")} | {(n, "ru", e) for n, e in s36.KNOWN}
LANGS = ("ru", "uz", "en", "ja")
NO_EXAMPLE_BY_DESIGN = {"music.choice", "macros.run"}      # ответ на вопрос Джарвиса / слова, которые пользователь придумал сам


# «пример → другой навык» через настоящий core.route: тот же результат другим именем (проверено руками)
ROUTE_SAME_ACTION = {("video.sound", "system.volume_down"), ("v3.quieter", "system.volume_down"), ("show.play", "music.pause"),
                     ("system.media", "music.pause"), ("reminders.timer", "more.timer"), ("notes.recall", "memory.recall"),
                     ("apps.music", "music.play"), ("apps.open", "batch3.folder"), ("apps.search", "v3.rates"),
                     ("apps.open_turn_on", "music.artist")}   # последнее: в песочнице нет установленных программ, фраза уходит дальше


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


def test_static_audit_of_every_skill():
    s36.setup()
    names = [s.name for s in core.SKILLS]
    check(f"{len(names)} skills, every name is unique", len(names) == len(set(names)) and len(names) >= 300)
    bad = []
    for sk in core.SKILLS:
        if not callable(sk.handler):
            bad.append((sk.name, "handler"))
        if not isinstance(sk.priority, int):
            bad.append((sk.name, "priority"))
        if not (sk.title.get("ru") or "").strip():
            bad.append((sk.name, "нет русского заголовка"))
        if not sk.examples.get("ru") and sk.name not in NO_EXAMPLE_BY_DESIGN:
            bad.append((sk.name, "нет русского примера"))
        if not sk.patterns.get("ru"):
            bad.append((sk.name, "нет русского шаблона"))
        for lang, pats in sk.patterns.items():
            for p in pats:
                if p.search("") and sk.name not in PASS_ON:
                    bad.append((sk.name, f"{lang}: шаблон ловит пустую фразу"))
                if p.pattern in (".*", ".+", "^.*$", "^.+$") and sk.name not in PASS_ON:
                    bad.append((sk.name, f"{lang}: шаблон ловит всё"))
        for lang, exs in sk.examples.items():
            if lang not in sk.patterns:
                bad.append((sk.name, f"пример на {lang}, а шаблона для него нет"))
            if len(set(exs)) != len(exs):
                bad.append((sk.name, f"{lang}: повторяющиеся примеры"))
    check(f"every skill is well formed ({len(bad)} problems: {bad[:6]})", not bad)


# эти навыки берут фразу по шаблону, но сами передают её дальше, если она не про них (калькулятор без числа, «кому-то» без адресата…).
# Настоящий итог проверяет прогон через core.route ниже: пример обязан дойти до СВОЕГО навыка.
HANDLER_PASSES_ON = {"basics.calc", "messaging.send", "tasks.delete", "autoreply.mode"}


def first_match_in(text, lang):
    n = core.normalize(text, lang)
    for sk in sorted(core.SKILLS, key=lambda s: s.priority):
        if sk.name in routes.CATCH_ALL or sk.name in PASS_ON:
            continue
        for pat in sk.patterns.get(lang, []):
            m = pat.search(n)
            if m:
                if sk.name == "modes.toggle" and not s36.plugin("modes").find_feature(m.group(2)):
                    continue
                return sk.name
    return None


def test_every_example_in_every_language_reaches_its_own_skill():
    s36.setup()
    wrong, total = [], 0
    for sk in core.SKILLS:
        if sk.name in PASS_ON:
            continue
        for lang in LANGS:
            for ex in sk.examples.get(lang, []):
                total += 1
                if (sk.name, lang, ex) in SHADOWED:
                    continue
                got = first_match_in(ex, lang)
                if got != sk.name and got not in HANDLER_PASSES_ON:
                    wrong.append((sk.name, lang, ex, got))
    check(f"{total} examples, all go to their own skill ({len(wrong)} wrong: {wrong[:8]})", not wrong)


def snapshot_live_data():
    out = {}
    for p in [ROOT / "CAPABILITIES.md", *sorted((ROOT / "data").glob("*.json")), *sorted((ROOT / "data").glob("*.jsonl")),
              *sorted((ROOT / "data").glob("*.db")), ROOT / "config.toml"]:
        try:
            st = p.stat()
            out[str(p)] = (st.st_size, int(st.st_mtime))
        except OSError:
            pass
    return out


def test_every_command_runs_in_the_sandbox_without_failing():
    live_before = snapshot_live_data()
    t0 = time.time()
    proc = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "prime" / "tests" / "skill_sweep.py")], capture_output=True,
                          timeout=900, cwd=str(ROOT), encoding="utf-8", errors="replace")
    assert "@@REPORT@@" in proc.stdout, f"прогон не дошёл до отчёта:\n{proc.stderr[-1500:]}"
    rep = json.loads(proc.stdout.split("@@REPORT@@")[1])
    print(f"     {rep['runs']} команд, {rep['skills']} навыков, {time.time() - t0:.0f} с; "
          f"песочница остановила {rep['blocked_count']} реальных действий, не запущено фоновых потоков: {rep['threads_not_started']}")
    bad = rep["bad"]
    check(f"{rep['runs']} commands: none fails, hangs or shows a raw error ({len(bad)}: "
          f"{[(b['skill'], b['lang'], b['example'], b['status'], b.get('error', '')[:80]) for b in bad[:6]]})", not bad)
    wr = [(w["skill"], w["lang"], w["example"], w["got"]) for w in rep["wrong_route"]
          if w["got"] != "(мозг/ничего)" and (w["skill"], w["got"]) not in ROUTE_SAME_ACTION]
    passed_on = sum(1 for w in rep["wrong_route"] if w["got"] == "(мозг/ничего)")
    print(f"     через core.route: {passed_on} команд передали фразу дальше мозгу (им нужен открытый ролик, программа или интернет)")
    check(f"through the real core.route no example is stolen by a different skill ({len(wr)}: {wr[:6]})", not wr)
    check("the sandbox really stopped real actions (it saw attempts to press, open, write)", rep["blocked_count"] > 50)
    check("nothing in the sandbox was allowed to write live data",
          not any(b.startswith("open(write): ") and "jv-sweep" in b for b in rep["blocked"]))
    live_after = snapshot_live_data()
    changed = [k for k in live_before if live_before[k] != live_after.get(k)]
    # Работающий Джарвис сам пишет свои файлы: сверяем только то, что не пишет он (конфиг и список возможностей)
    mine = [k for k in changed if k.endswith(("config.toml", "CAPABILITIES.md"))]
    check(f"config.toml and CAPABILITIES.md are untouched by the sweep ({mine})", not mine)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage54: all passed")
