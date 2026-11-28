"""A catalogue of voice packs, made here from your own Piper voices: no clips of film or game characters.

«Какие есть голосовые пакеты» — the styles. «Установи пакет дворецкий голосом Руслан» — Jarvis writes the short
phrases (start, done, error, the answer to his name) as WAV files into voices/packs/<style>_<voice>/ and turns the pack
on; they then sound at once, with no synthesis. «Выключи голосовой пакет» — back to the plain voice.
"""
from __future__ import annotations

import threading
import wave

import core
from core import Ctx, skill

PACKS = core.BASE / "voices" / "packs"
VOICES = core.BASE / "voices"
VOICE_WORDS = {"дмитри": "dmitri", "денис": "denis", "руслан": "ruslan", "ирин": "irina"}
CATALOG = {
    "дворецкий": {"title": "Дворецкий: вежливо, «сэр»",
                  "start": ["Системы в норме, сэр. Я на связи.", "Доброго дня, сэр. Всё готово к работе."],
                  "ok": ["Будет сделано, сэр.", "Готово, сэр.", "Исполнено.", "Как пожелаете."],
                  "error": ["Прошу прощения, сэр, не вышло.", "Увы, сэр, это не удалось."],
                  "wake": ["Да, сэр?", "Слушаю, сэр.", "К вашим услугам."]},
    "друг": {"title": "Друг: просто и тепло",
             "start": ["Привет! Я тут, если что.", "Я снова с тобой."],
             "ok": ["Сделал!", "Готово.", "Есть!", "Легко."],
             "error": ["Ой, не получилось.", "Хм, что-то не вышло."],
             "wake": ["Да?", "Слушаю!", "Чего хочешь?"]},
    "тактик": {"title": "Тактик: коротко, как в рации",
               "start": ["Система онлайн. Жду приказов.", "Все системы готовы."],
               "ok": ["Принято.", "Выполнено.", "Есть.", "Задача закрыта."],
               "error": ["Отказ. Повторите.", "Сбой выполнения."],
               "wake": ["На связи.", "Приём.", "Слушаю."]},
    "ассистент": {"title": "Ассистент: деловой и спокойный",
                  "start": ["Здравствуйте. Я готов помочь.", "Добрый день. Чем займёмся?"],
                  "ok": ["Готово.", "Сделано.", "Выполнил."],
                  "error": ["Не удалось. Попробуйте иначе.", "Не получилось, давайте ещё раз."],
                  "wake": ["Слушаю вас.", "Да, я здесь.", "Говорите."]},
}
BUILD: dict = {"busy": False}


def installed_voices() -> list[str]:
    return sorted(p.name.split("-")[1] for p in VOICES.glob("ru_RU-*-medium.onnx"))


def build(style: str, voice: str) -> str:
    """Write the pack's WAV files. Returns its folder name."""
    from piper import PiperVoice
    v = PiperVoice.load(str(VOICES / f"ru_RU-{voice}-medium.onnx"))
    name = f"{style}_{voice}"
    for kind in ("start", "ok", "error", "wake"):
        folder = PACKS / name / kind
        folder.mkdir(parents=True, exist_ok=True)
        for old in folder.glob("*.wav"):
            old.unlink()
        for i, phrase in enumerate(CATALOG[style][kind], 1):
            with wave.open(str(folder / f"{i:02d}.wav"), "wb") as w:
                v.synthesize_wav(phrase, w)
    (PACKS / name / "about.txt").write_text(f"{CATALOG[style]['title']}. Голос Piper: {voice}. Сделан Джарвисом.\n",
                                            encoding="utf-8")
    return name


@skill("packs.list", title={"ru": "Каталог голосовых пакетов"},
       patterns={"ru": [r"^(?:джарвис )?(?:какие (?:есть )?|покажи |каталог )(?:голосов\w* )?(?:пак\w*|пакет\w*)(?: голосов)?$"]},
       examples={"ru": ["Какие есть голосовые пакеты"]}, priority=5)
def packs_list(ctx: Ctx) -> str:
    styles = "; ".join(f"«{k}» — {v['title'].split(': ')[1]}" for k, v in CATALOG.items())
    voices = ", ".join(installed_voices()) or "нет голосов Piper"
    return f"Стили: {styles}. Голоса: {voices}. Скажите «установи пакет дворецкий голосом Руслан»."


@skill("packs.install", title={"ru": "Установить голосовой пакет"},
       patterns={"ru": [r"^(?:джарвис )?(?:установи|включи|поставь|сделай|собери) (?:голосов\w* )?(?:пак\w*|пакет\w*) (?P<s>[а-яё]+)"
                        r"(?: (?:голосом|с голосом|голос) (?P<v>[а-яёa-z]+))?$"]},
       examples={"ru": ["Установи пакет дворецкий голосом Руслан"]}, priority=5)
def packs_install(ctx: Ctx) -> str:
    style = next((k for k in CATALOG if ctx.match.group("s").startswith(k[:5])), None)
    if not style:
        return "Такого стиля нет. Есть: " + ", ".join(CATALOG) + "."
    spoken = (ctx.match.group("v") or "").lower()
    voice = next((v for k, v in VOICE_WORDS.items() if spoken.startswith(k)), None) or \
        core.setting("voice", "piper_voice_ru", "dmitri")
    if voice not in installed_voices():
        return f"Голоса {voice} нет на компьютере. Есть: {', '.join(installed_voices()) or 'ни одного'}."
    if BUILD["busy"]:
        return "Уже собираю пакет, подождите пару секунд."

    def run() -> None:
        BUILD["busy"] = True
        try:
            name = build(style, voice)
            core.save_setting("voice", "pack", name)
            core.emit({"type": "v3"})
            core.speak(CATALOG[style]["ok"][0] + " Пакет установлен.", "ru")
        except Exception:  # noqa: BLE001
            core.log.exception("voice pack build failed")
            core.speak("Не получилось собрать пакет.", "ru")
        finally:
            BUILD["busy"] = False

    threading.Thread(target=run, daemon=True, name="pack-build").start()
    return f"Собираю пакет «{style}» голосом {voice}. Это несколько секунд."


@skill("packs.off", title={"ru": "Выключить голосовой пакет"},
       patterns={"ru": [r"^(?:джарвис )?(?:выключи|убери|отключи) (?:голосов\w* )?(?:пак\w*|пакет\w*)$"]},
       examples={"ru": ["Выключи голосовой пакет"]}, priority=5)
def packs_off(ctx: Ctx) -> str:
    core.save_setting("voice", "pack", "")
    core.emit({"type": "v3"})
    return "Голосовой пакет выключен, говорю обычным голосом."


core._LONG_OK.update({"packs.install"})
