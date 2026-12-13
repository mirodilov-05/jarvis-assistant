"""Stage 104: голос, который не Джарвису, — шум (core.is_noise). Примеры шума — из настоящего журнала 12–13.12.

Шум: чужая кириллица (казахский), чужая письменность, концовки роликов и галлюцинации распознавания, обращение к
другому человеку без команды, чужой разговор из вопросов. Не шум: всё, что похоже на команду, «Джарвис», вопросы
владельцу, узбекский (латиница и кириллица), длинные просьбы. Текст из окна и Telegram фильтром не трогается.
Шум не доходит ни до навыков, ни до Gemini-агента.
"""
import sys
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import skill_sweep  # noqa: E402,F401
import core  # noqa: E402

FAILS: list[str] = []


def check(name, ok, detail=""):
    print(("OK   " if ok else "FAIL ") + name + (f" — {detail}" if detail and not ok else ""), flush=True)
    if not ok:
        FAILS.append(name)


NOISE = [
    "Күй күй емем? Ашты күй, сіздің түкек епті болады? Күй күй емем. Ярым күл ақып бар.",
    "Тәк... Мұға деймін, жару есті бұтыны қылды мұны.",
    "Подпишись на канал.", "Подпишись на канал, ставь лайк и подписывайся.", "Продолжение следует...",
    "Спасибо за просмотр!", "Субтитры сделал DimaTorzok", "Thanks for watching!",
    "Маньяк, ты что делаешь? Маньяк? Ты не делаешь ничего? Нет. Маньяк, брат, ты что делаешь?",
    "Мэн, ты же знаешь, как он работает?", "جس راہ رو", "พร้อมไหม", "მაშიგე იგიე მასიდან ბოსტანებ",
    "Кто это был? Ты его видел? Не знаю. Где он теперь?",
]
OWNER = [
    "Джарвис, открой телеграм", "Открой ютуб", "Сколько будет 2+2?", "Как дела?", "Ну что, тесты прошли?",
    "Брат, открой ютуб", "Слушай, ты можешь включить музыку?", "Подпиши документ отчёт", "Telegramni och",
    "Телеграмни оч", "Слушай. Мне нужно подготовиться к экзамену. Что посоветуешь?",
    "У меня задача: подготовиться к экзамену по физике в пятницу", "Нет.", "Да", "Громче",
    "Джарвис, ты что делаешь? Ты завис? Ответь!", "Какая погода в Ташкенте?", "Выключи компьютер",
]


def main():
    core.load_plugins()
    missed = [t for t in NOISE if not core.is_noise(t, "голос")]
    check(f"шум из настоящего журнала ({len(NOISE)} фраз) пойман", not missed, missed)
    eaten = [t for t in OWNER if core.is_noise(t, "голос")]
    check(f"команды и вопросы владельца ({len(OWNER)}) проходят", not eaten, eaten)
    check("из окна и Telegram фильтр не трогает", not any(core.is_noise(t, src) for t in NOISE[:4] for src in ("текст", "telegram")))

    called = []
    with mock.patch.object(core, "_ask_agent", lambda text, source: called.append(text) or "ответ агента"):
        replies = [core.route(t, "ru", "голос", core.CONFIG) for t in NOISE]
    check("шум не доходит ни до навыков, ни до Gemini-агента — Джарвис молчит", not called and all(r == "" for r in replies), (called, replies))
    print("stage 104:", "FAIL" if FAILS else "OK")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    main()
