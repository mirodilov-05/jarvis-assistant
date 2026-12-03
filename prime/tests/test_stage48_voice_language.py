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


def test_a_russian_speaker_is_decoded_as_russian():
    import assistant as a
    calls = []

    def fake(pcm, lang, prompt, timeout=15, **kw):
        calls.append(lang)
        return {"text": "Почему я говорю на русском", "lang": lang or "en", "segments": SEG}

    audio = np.zeros(16000, dtype=np.int16)
    quiet = mock.patch.object(a.log, "info", lambda *x, **k: None)
    with mock.patch.object(a.cloud, "transcribe", fake), mock.patch.object(a, "langs", lambda: ["ru", "en", "ja"]), quiet:
        text, lang, ok = a._transcribe_cloud(audio, True, None)
        check("a command is decoded with Russian fixed, in one request", lang == "ru" and calls == ["ru"] and ok)
    calls.clear()
    poor = [{"avg_logprob": -1.2, "no_speech_prob": 0.0, "compression_ratio": 1.0}]

    def fake_en(pcm, lang, prompt, timeout=15, **kw):
        calls.append(lang)
        return ({"text": "абракадабра", "lang": "ru", "segments": poor} if lang == "ru"
                else {"text": "open the browser", "lang": "en", "segments": SEG})

    with mock.patch.object(a.cloud, "transcribe", fake_en), mock.patch.object(a, "langs", lambda: ["ru", "en", "ja"]), quiet:
        text, lang, ok = a._transcribe_cloud(audio, True, None)
        check("a poor Russian result lets Whisper guess: real English still works", (text, lang) == ("open the browser", "en") and calls == ["ru", None])
    with mock.patch.object(a.cloud, "transcribe", lambda *x, **k: {"text": "Почему так", "lang": "en", "segments": SEG}),             mock.patch.object(a, "langs", lambda: ["en", "ru"]), quiet:
        check("Cyrillic words under another label are Russian", a._transcribe_cloud(audio, True, None)[1] == "ru")


def test_commands_use_the_exact_model_with_a_safety_net():
    import cloud
    src = (ROOT / "cloud.py").read_text(encoding="utf-8")
    check("commands go to whisper-large-v3 first, turbo is the fallback", "stt_accurate_model" in src and "whisper-large-v3\"" in src and "turbo" in src)
    calls = []

    class R:
        def __init__(self, code, js=None):
            self.status_code, self._js, self.text = code, js or {}, "x"

        def json(self):
            return self._js

    def fake_post(url, headers=None, data=None, files=None, timeout=0):
        calls.append(data["model"])
        return R(429) if data["model"] == "whisper-large-v3" else R(200, {"text": "привет", "language": "russian", "segments": []})

    with mock.patch.object(cloud, "key", lambda n: "k"), mock.patch.object(cloud._http, "post", fake_post):
        res = cloud.transcribe(np.zeros(1600, dtype=np.int16), "ru", None, accurate=True)
        check("when the big model is over its limit, turbo answers", res["text"] == "привет" and calls == ["whisper-large-v3", "whisper-large-v3-turbo"])
        calls.clear()
        cloud.transcribe(np.zeros(1600, dtype=np.int16), "ru", None)
        check("the name check stays on the fast model", calls == ["whisper-large-v3-turbo"])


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
