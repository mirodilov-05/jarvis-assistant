"""Stage 48: Russian speech is never answered in English; «стоп презентация» stops the presentation."""
import sys
from pathlib import Path
from unittest import mock

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "prime" / "tests"))

import core  # noqa: E402
import test_stage36_wayvel_plus as s36  # noqa: E402


def check(name, ok):
    print(("OK   " if ok else "FAIL ") + name)
    assert ok, name


SEG = [{"avg_logprob": -0.3, "no_speech_prob": 0.0, "compression_ratio": 1.0}]


def test_cyrillic_words_labelled_english_are_russian():
    import assistant as a
    calls = []

    def fake(pcm, lang, prompt, timeout=15):
        calls.append(lang)
        return {"text": "Пачему я говорю на русском" if not lang else "Почему я говорю на русском", "lang": lang or "en", "segments": SEG}

    audio = np.zeros(16000, dtype=np.int16)
    with mock.patch.object(a.cloud, "transcribe", fake), mock.patch.object(a, "langs", lambda: ["ru", "en", "ja"]), \
            mock.patch.object(a.log, "info", lambda *x, **k: None):
        text, lang, ok = a._transcribe_cloud(audio, True, None)
        check("a Russian phrase guessed as «en» is answered as Russian", lang == "ru")
        check("it is decoded again with the language fixed (the better text is used)", calls == [None, "ru"] and text == "Почему я говорю на русском")
        calls.clear()
    with mock.patch.object(a.cloud, "transcribe", lambda *x, **k: {"text": "open the browser", "lang": "en", "segments": SEG}), \
            mock.patch.object(a, "langs", lambda: ["ru", "en", "ja"]), mock.patch.object(a.log, "info", lambda *x, **k: None):
        check("real English stays English", a._transcribe_cloud(audio, True, None)[1] == "en")


def test_stop_the_presentation_in_any_wording():
    s36.setup()
    sk = next(s for s in core.SKILLS if s.name == "show.stop")
    for phrase in ("Стоп презентация", "Стоп, презентация!", "Хватит презентации", "Закончи презентацию", "Выключи показ",
                   "Презентация стоп", "Прекрати презентацию"):
        check(f"«{phrase}» stops it", any(p.search(core.normalize(phrase, "ru")) for p in sk.patterns["ru"]))
    for phrase in ("стоп музыка", "стоп", "хватит"):
        check(f"«{phrase}» is not taken", not any(p.search(core.normalize(phrase, "ru")) for p in sk.patterns["ru"]))


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
    print("stage48: all passed")
