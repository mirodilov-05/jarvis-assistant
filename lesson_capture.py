"""Запись онлайн-урока с любого сайта: звук компьютера + слайды с экрана → расшифровка → урок (конспект, карточки, тест).

«Запиши урок» — Джарвис слушает то, что играет в колонках/наушниках (WASAPI loopback, без микрофона и без
стерео-микшера), и каждые пару секунд смотрит на активное окно: новый слайд (экран заметно сменился и замер) или
раз в ~25 секунд — снимок кадра. «Стоп, урок закончился» (или долгая тишина, или 20 минут) — запись кончается, и:

    1. звук режется на куски до 5 минут (по самому тихому месту) и уходит в Groq Whisper large-v3 — язык не задаём,
       японский/русский/английский остаются как сказаны;
    2. снимки читает Gemini (cloud.look): кана, кандзи, чтения, примеры предложений — дословно;
    3. речь и слайды склеиваются по времени ([мм:сс]) и идут в study.learn → конспект, карточки, тест;
    4. study.deep_dive пишет «разбор глубже» (deep.md).

Всё лежит в папке урока: capture/<дата время>/ — transcript.txt, slides.md, lesson.md (склейка), slides/*.png,
audio.wav (только если расшифровать не удалось — тогда «перепиши запись урока» повторит попытку).

Модуль ничего не говорит сам: голос (plugins/study.py) передаёт say(). Для тестов подменяются open_source(),
grab_screen(), transcribe_piece() и read_slide().
"""

from __future__ import annotations

import base64
import ctypes
import datetime as dt
import difflib
import re
import threading
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

import core
import study

RATE = 16000
_clock = time.monotonic          # часы записи (в тестах подменяются)
PIECE_S = 300                      # кусок для Whisper: 5 минут = 9,6 МБ WAV (бесплатный предел Groq — 25 МБ)
SCREEN_EVERY = 2.0                 # как часто смотреть на экран
SLIDE_PERIOD = 25.0                # даже без резкой смены — снимок раз в столько секунд (если кадр хоть чуть другой)
BIG_CHANGE, SMALL_CHANGE, STILL = 12.0, 2.5, 3.0   # средняя разница кадров 0..255: смена слайда / «что-то сдвинулось» / «замер»
MAX_SLIDES = 60
LOUD = 0.003                       # громкость (RMS), выше которой считаем, что звук есть (~ −50 дБ)
_HALLUCINATIONS = re.compile(r"^(?:продолжение следует|субтитры (?:сделал|создавал|делал).*|спасибо за (?:просмотр|внимание)|"
                             r"редактор субтитров.*|ご視聴ありがとうございました|thank you for watching|thanks for watching)[.!…\s]*$", re.I)

STATE: dict = {"running": False, "busy": False, "lesson": "", "folder": "", "dir": "", "started": 0.0, "stop": threading.Event(),
               "reason": "", "slides": 0, "heard": 0.0, "step": "", "result": None, "error": ""}
SLIDE_SYSTEM = (
    "На снимке — кадр онлайн-урока (слайд, доска, презентация, код или окно видеоплеера). Перепиши ДОСЛОВНО весь учебный "
    "текст по порядку: заголовки, правила, таблицы (строками), примеры предложений, код. Японский пиши как есть: кана и "
    "кандзи, чтения (фуригану) в скобках после слова, ромадзи и перевод, если они есть на слайде. Код — моноширинным "
    "блоком как на экране. Меню сайта, кнопки плеера, рекламу, комментарии и имя канала пропускай. "
    "Если учебного текста на кадре нет (только лицо преподавателя, заставка, чёрный экран), ответь одним словом: НЕТ.")


def _cfg(key: str, default):
    try:
        v = core.setting("study", key, default)
        return default if v is None else v
    except Exception:  # noqa: BLE001
        return default


def _mmss(t: float) -> str:
    t = max(0, int(t))
    return f"{t // 60:02d}:{t % 60:02d}"


# ---------------------------------------------------------------------------
# звук компьютера: WASAPI loopback через comtypes (уже стоит ради pycaw), без новых программ и драйверов
# ---------------------------------------------------------------------------

_COM: dict = {}


def _com():
    """Описания COM-интерфейсов Core Audio (строятся один раз, при первой записи)."""
    if _COM:
        return _COM
    from ctypes import POINTER, Structure, c_int, c_int64, c_ubyte, c_uint16, c_uint32, c_uint64, c_void_p

    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown

    class WAVEFORMATEX(Structure):
        _pack_ = 1
        _fields_ = [("wFormatTag", c_uint16), ("nChannels", c_uint16), ("nSamplesPerSec", c_uint32),
                    ("nAvgBytesPerSec", c_uint32), ("nBlockAlign", c_uint16), ("wBitsPerSample", c_uint16),
                    ("cbSize", c_uint16), ("wValidBitsPerSample", c_uint16), ("dwChannelMask", c_uint32),
                    ("SubFormat", GUID)]

    class IMMDevice(IUnknown):
        _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], c_uint32, "ctx"),
                      (["in"], c_void_p, "params"), (["out"], POINTER(POINTER(IUnknown)), "out")),
        ]

    class IMMDeviceEnumerator(IUnknown):
        _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
        _methods_ = [
            COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint32, "flow"), (["in"], c_uint32, "mask"),
                      (["out"], POINTER(c_void_p), "out")),
            COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint32, "flow"), (["in"], c_uint32, "role"),
                      (["out"], POINTER(POINTER(IMMDevice)), "out")),
        ]

    class IAudioClient(IUnknown):
        _iid_ = GUID("{1CB9AD4C-DBFA-4c32-B178-C2F568A703B2}")
        _methods_ = [
            COMMETHOD([], HRESULT, "Initialize", (["in"], c_int, "mode"), (["in"], c_uint32, "flags"),
                      (["in"], c_int64, "buffer"), (["in"], c_int64, "period"), (["in"], POINTER(WAVEFORMATEX), "fmt"),
                      (["in"], c_void_p, "session")),
            COMMETHOD([], HRESULT, "GetBufferSize", (["out"], POINTER(c_uint32), "n")),
            COMMETHOD([], HRESULT, "GetStreamLatency", (["out"], POINTER(c_int64), "t")),
            COMMETHOD([], HRESULT, "GetCurrentPadding", (["out"], POINTER(c_uint32), "n")),
            COMMETHOD([], HRESULT, "IsFormatSupported", (["in"], c_int, "mode"), (["in"], POINTER(WAVEFORMATEX), "fmt"),
                      (["out"], POINTER(POINTER(WAVEFORMATEX)), "closest")),
            COMMETHOD([], HRESULT, "GetMixFormat", (["out"], POINTER(POINTER(WAVEFORMATEX)), "fmt")),
            COMMETHOD([], HRESULT, "GetDevicePeriod", (["out"], POINTER(c_int64), "d"), (["out"], POINTER(c_int64), "m")),
            COMMETHOD([], HRESULT, "Start"),
            COMMETHOD([], HRESULT, "Stop"),
            COMMETHOD([], HRESULT, "Reset"),
            COMMETHOD([], HRESULT, "SetEventHandle", (["in"], c_void_p, "h")),
            COMMETHOD([], HRESULT, "GetService", (["in"], POINTER(GUID), "iid"), (["out"], POINTER(POINTER(IUnknown)), "out")),
        ]

    class IAudioCaptureClient(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
        _methods_ = [
            COMMETHOD([], HRESULT, "GetBuffer", (["out"], POINTER(POINTER(c_ubyte)), "data"), (["out"], POINTER(c_uint32), "frames"),
                      (["out"], POINTER(c_uint32), "flags"), (["out"], POINTER(c_uint64), "pos"), (["out"], POINTER(c_uint64), "qpc")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames")),
            COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "n")),
        ]

    _COM.update(GUID=GUID, WAVEFORMATEX=WAVEFORMATEX, IMMDeviceEnumerator=IMMDeviceEnumerator, IAudioClient=IAudioClient,
                IAudioCaptureClient=IAudioCaptureClient, FLOAT=GUID("{00000003-0000-0010-8000-00aa00389b71}"))
    return _COM


class Loopback:
    """То, что звучит в устройстве вывода по умолчанию, → float32 моно 16 кГц кусками (read()). Ничего не играет."""

    def __init__(self) -> None:
        self._client = self._cap = None
        self._rate = self._ch = self._block = 0
        self._dtype = np.float32
        self._rest = np.zeros(0, np.float32)

    def start(self) -> None:
        import comtypes
        c = _com()
        comtypes.CoInitialize()
        try:
            en = comtypes.CoCreateInstance(c["GUID"]("{BCDE0395-E52F-467C-8E3D-C4579291692E}"), interface=c["IMMDeviceEnumerator"],
                                           clsctx=comtypes.CLSCTX_ALL)
            dev = en.GetDefaultAudioEndpoint(0, 1)            # eRender, eMultimedia: то, во что играет браузер
            self._client = dev.Activate(ctypes.byref(c["IAudioClient"]._iid_), comtypes.CLSCTX_ALL, None).QueryInterface(c["IAudioClient"])
            fmt = self._client.GetMixFormat()
            f = fmt.contents
            self._rate, self._ch, self._block = int(f.nSamplesPerSec), int(f.nChannels), int(f.nBlockAlign)
            is_float = f.wFormatTag == 3 or (f.wFormatTag == 0xFFFE and str(f.SubFormat) == str(c["FLOAT"]))
            bits = int(f.wBitsPerSample)
            self._dtype = np.float32 if is_float else np.int16 if bits == 16 else np.int32
            if not is_float and bits not in (16, 32):
                raise RuntimeError(f"формат звука {bits} бит не поддерживаю")
            self._client.Initialize(0, 0x00020000, 10_000_000, 0, fmt, None)     # общий режим, LOOPBACK, буфер 1 с
            ctypes.windll.ole32.CoTaskMemFree(ctypes.cast(fmt, ctypes.c_void_p))
            self._cap = self._client.GetService(ctypes.byref(c["IAudioCaptureClient"]._iid_)).QueryInterface(c["IAudioCaptureClient"])
            self._client.Start()
        except Exception as e:  # noqa: BLE001
            self.close()
            raise RuntimeError(f"Не могу слушать звук компьютера: {e}") from e

    def read(self) -> np.ndarray:
        parts = []
        n = self._cap.GetNextPacketSize()
        while n:
            data, frames, flags, _pos, _qpc = self._cap.GetBuffer()
            if frames:
                if flags & 0x2:                                   # AUDCLNT_BUFFERFLAGS_SILENT
                    parts.append(np.zeros(frames, np.float32))
                else:
                    raw = np.frombuffer(ctypes.string_at(data, frames * self._block), dtype=self._dtype).astype(np.float32)
                    if self._dtype is np.int16:
                        raw /= 32768.0
                    elif self._dtype is np.int32:
                        raw /= 2147483648.0
                    parts.append(raw.reshape(-1, self._ch).mean(axis=1))
            self._cap.ReleaseBuffer(frames)
            n = self._cap.GetNextPacketSize()
        if not parts:
            time.sleep(0.05)
            return np.zeros(0, np.float32)
        return self._to16k(np.concatenate(parts))

    def _to16k(self, x: np.ndarray) -> np.ndarray:
        if self._rate == RATE:
            return x
        if self._rate % RATE == 0:                             # 48 кГц → 16 кГц: среднее по тройкам (и простой фильтр)
            f = self._rate // RATE
            x = np.concatenate([self._rest, x])
            cut = len(x) - len(x) % f
            self._rest = x[cut:]
            return x[:cut].reshape(-1, f).mean(axis=1)
        n = int(len(x) * RATE / self._rate)
        return np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32) if n else np.zeros(0, np.float32)

    def close(self) -> None:
        try:
            if self._client is not None:
                self._client.Stop()
        except Exception:  # noqa: BLE001
            pass
        self._cap = self._client = None
        try:
            import comtypes
            comtypes.CoUninitialize()
        except Exception:  # noqa: BLE001
            pass


def open_source():
    """Источник звука (в тестах подменяется на поддельный)."""
    return Loopback()


def grab_screen():
    """(название окна, RGB-кадр) активного окна — тем же GDI-снимком, что и «прочитай экран»."""
    import vision
    return vision.capture()


def _sig(img: np.ndarray) -> np.ndarray:
    """Маленький серый отпечаток кадра (≈48×27): по нему видно смену слайда, а шум сжатия видео сглаживается."""
    h, w = img.shape[:2]
    sy, sx = max(1, h // 27), max(1, w // 48)
    g = img[: h - h % sy, : w - w % sx].astype(np.float32).mean(axis=2)
    return g.reshape(g.shape[0] // sy, sy, g.shape[1] // sx, sx).mean(axis=(1, 3))


def _diff(a, b) -> float:
    if a is None or b is None or a.shape != b.shape:
        return 255.0
    return float(np.abs(a - b).mean())


# ---------------------------------------------------------------------------
# запись: звук + кадры, пока не скажут «стоп», не будет долгой тишины или не выйдет время
# ---------------------------------------------------------------------------

def start(lesson: dict, say=None, delay: float | None = None) -> str:
    """Запускает запись в фоне. Возвращает сразу; итог скажет say(текст)."""
    if STATE["running"] or STATE["busy"]:
        raise RuntimeError("Я уже записываю урок." if STATE["running"] else "Я ещё разбираю прошлую запись, подождите немного.")
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H-%M-%S")
    d = study.folder(lesson["folder"]) / "capture" / stamp
    STATE.update(running=True, busy=False, lesson=lesson["title"], folder=lesson["folder"], dir=str(d), started=time.time(),
                 reason="", slides=0, heard=0.0, step="запись", result=None, error="")
    STATE["stop"] = threading.Event()
    threading.Thread(target=_run, args=(lesson, d, say or (lambda t: None),
                                        float(_cfg("capture_delay_s", 3.0) if delay is None else delay)),
                     daemon=True, name="lesson-capture").start()
    return str(d)


def stop(reason: str = "по команде") -> bool:
    if not STATE["running"]:
        return False
    STATE["reason"] = reason
    STATE["stop"].set()
    return True


def _run(lesson: dict, d: Path, say, delay: float) -> None:
    try:
        rec = record(d, STATE["stop"], delay)
        STATE.update(running=False, busy=True, step="расшифровка")
        mins = round(rec["seconds"] / 60)
        say(f"Запись урока закончена ({STATE['reason'] or rec['reason']}), {mins} мин., слайдов {len(rec['frames'])}. "
            "Расшифровываю и читаю слайды, это минута-две.")
        res = process(lesson["folder"], d, rec["pcm"], rec["frames"], rec["seconds"], rec["title"])
        STATE["result"] = res
        say(res["say"])
        if res.get("learned") and _cfg("capture_deep", True):
            STATE["step"] = "разбор глубже"
            if study.deep_dive(lesson["folder"], res["learned"]["source"]):
                say("Разбор глубже готов: скажите «объясни подробнее …» или «чем отличается … от …».")
    except Exception as e:  # noqa: BLE001
        core.log.exception("lesson capture failed")
        STATE["error"] = str(e)
        say(str(e) or "Запись урока не получилась.")
    finally:
        STATE.update(running=False, busy=False, step="готово")


def record(d: Path, stop_ev: threading.Event, delay: float = 0.0) -> dict:
    """Пишет звук и кадры, пока stop_ev не выставлен. Тишина в loopback (ничего не играет) дописывается нулями,
    чтобы время речи совпадало со временем слайдов."""
    max_s = float(_cfg("capture_max_min", 20)) * 60
    quiet_s = float(_cfg("capture_silence_s", 120))
    if delay > 0:
        stop_ev.wait(delay)                       # даём договорить «записываю урок», чтобы это не попало в запись
    src = open_source()
    src.start()
    (d / "slides").mkdir(parents=True, exist_ok=True)
    pcm: list[np.ndarray] = []
    got = 0
    frames: list[dict] = []
    t0 = _clock()
    last_sound = None
    next_screen = 0.0
    last_saved_sig = prev_sig = None
    last_saved_t = -1e9
    title0 = ""
    reason = ""
    try:
        while not stop_ev.is_set():
            now = _clock() - t0
            x = src.read()
            if len(x):
                pcm.append(x)
                got += len(x)
                if float(np.sqrt(np.mean(x * x))) > LOUD:
                    last_sound = now
            gap = int(now * RATE) - got
            if gap > RATE // 2:                                   # ничего не играло: заполняем время тишиной
                pcm.append(np.zeros(gap, np.float32))
                got += gap
            STATE["heard"] = got / RATE
            if now >= next_screen:
                next_screen = now + SCREEN_EVERY
                try:
                    title, img = grab_screen()
                except Exception:  # noqa: BLE001 — экран не снялся: звук важнее, продолжаем
                    title, img = "", None
                if img is not None and img.size and float(img.std()) >= 3.0 and len(frames) < MAX_SLIDES:
                    title0 = title0 or title
                    s = _sig(img)
                    moved, still = _diff(s, last_saved_sig), _diff(s, prev_sig)
                    prev_sig = s
                    if last_saved_sig is None or (moved >= BIG_CHANGE and still <= STILL) or \
                            (now - last_saved_t >= SLIDE_PERIOD and moved >= SMALL_CHANGE):
                        f = d / "slides" / f"{len(frames) + 1:03d}-{_mmss(now).replace(':', '-')}.png"
                        import vision
                        f.write_bytes(vision.png(vision.shrink(img)))
                        frames.append({"t": round(now, 1), "file": f.name, "title": title})
                        last_saved_sig, last_saved_t = s, now
                        STATE["slides"] = len(frames)
            if now >= max_s:
                reason = f"прошло {int(max_s // 60)} минут"
                break
            if last_sound is not None and now - last_sound >= quiet_s:
                reason = "долгая тишина"
                break
            if last_sound is None and now >= quiet_s:
                reason = "звука так и не было"
                break
    finally:
        try:
            src.close()
        except Exception:  # noqa: BLE001
            pass
    audio = np.concatenate(pcm) if pcm else np.zeros(0, np.float32)
    if last_sound is not None and reason == "долгая тишина":           # хвост тишины не нужен ни Whisper, ни диску
        audio = audio[: int((last_sound + 2) * RATE)]
    return {"pcm": (np.clip(audio, -1, 1) * 32767).astype(np.int16), "frames": frames, "seconds": len(audio) / RATE,
            "reason": reason or "по команде", "title": title0, "heard_sound": last_sound is not None}


# ---------------------------------------------------------------------------
# разбор: речь (Groq Whisper) + слайды (Gemini) → склейка по времени → урок
# ---------------------------------------------------------------------------

def pieces(pcm: np.ndarray, piece_s: int = PIECE_S) -> list[tuple[int, np.ndarray]]:
    """Режет запись на куски до piece_s секунд по самому тихому месту в последних 15 секундах куска: слово не рвётся."""
    out, i, n = [], 0, len(pcm)
    step = piece_s * RATE
    while i < n:
        end = min(n, i + step)
        if end < n:
            lo = max(i + RATE, end - 15 * RATE)
            win = RATE // 2
            seg = np.abs(pcm[lo:end].astype(np.float32))
            if len(seg) > win:
                energy = np.convolve(seg, np.ones(win, np.float32), "valid")
                end = lo + int(np.argmin(energy)) + win // 2
        out.append((i, pcm[i:end]))
        i = end
    return out


def transcribe_piece(pcm: np.ndarray, prompt: str = "") -> dict:
    """Один кусок → {"text", "segments"} через Groq Whisper large-v3 (язык не задаём: японский остаётся японским)."""
    import cloud
    return cloud.transcribe(pcm, lang=None, prompt=prompt or None, timeout=180, accurate=True)


def transcribe(pcm: np.ndarray, prompt: str = "") -> list[tuple[float, str]]:
    """[(секунда, фраза)] по всей записи. Пустые/тихие куски не отправляются; галлюцинации Whisper отбрасываются."""
    out: list[tuple[float, str]] = []
    for start, piece in pieces(pcm):
        if len(piece) < RATE // 2 or float(np.sqrt(np.mean((piece.astype(np.float32) / 32768) ** 2))) < LOUD / 2:
            continue
        res = transcribe_piece(piece, prompt)
        base = start / RATE
        segs = res.get("segments") or []
        if not segs and res.get("text"):
            segs = [{"start": 0, "text": res["text"]}]
        for s in segs:
            text = str(s.get("text", "")).strip()
            if not text or _HALLUCINATIONS.match(text):
                continue
            if float(s.get("no_speech_prob", 0) or 0) > 0.6 and float(s.get("avg_logprob", 0) or 0) < -1.0:
                continue
            out.append((round(base + float(s.get("start", 0) or 0), 1), text))
    return out


def read_slide(png_b64: str) -> str:
    import cloud
    return cloud.look(SLIDE_SYSTEM, "Перепиши учебный текст с кадра.", png_b64, max_tokens=1500)


def read_slides(d: Path, frames: list[dict]) -> list[dict]:
    """Текст каждого снимка; кадры без учебного текста и повторы того же слайда выбрасываются."""
    out: list[dict] = []
    for fr in frames:
        try:
            raw = read_slide(base64.b64encode((d / "slides" / fr["file"]).read_bytes()).decode())
        except Exception:  # noqa: BLE001 — один нечитаемый кадр не должен ронять весь урок
            core.log.warning("lesson capture: slide %s not read", fr["file"], exc_info=True)
            continue
        text = re.sub(r"^```\w*\n?|```$", "", (raw or "").strip()).strip()
        if len(text) < 4 or re.fullmatch(r"(?i)\W*(нет|no|none)\W*", text):
            continue
        if out and difflib.SequenceMatcher(None, out[-1]["text"], text).ratio() >= 0.85:
            if len(text) > len(out[-1]["text"]):               # тот же слайд, но дописан (доска): берём полнее
                out[-1].update(text=text, file=fr["file"])
            continue
        out.append({"t": fr["t"], "file": fr["file"], "text": text})
    return out


def paragraphs(speech: list[tuple[float, str]], span: float = 30.0) -> list[tuple[float, str]]:
    """Фразы Whisper → абзацы примерно по 30 секунд, каждый со своим временем."""
    out: list[tuple[float, str]] = []
    for t, text in speech:
        if out and t - out[-1][0] < span:
            out[-1] = (out[-1][0], out[-1][1] + " " + text)
        else:
            out.append((t, text))
    return out


def merge(speech: list[tuple[float, str]], slides: list[dict]) -> str:
    """Речь и слайды одной лентой по времени: «[03:10] …» и «[03:05] СЛАЙД: …»."""
    rows = [(t, 1, f"[{_mmss(t)}] {text}") for t, text in paragraphs(speech)]
    rows += [(s["t"], 0, f"[{_mmss(s['t'])}] СЛАЙД:\n{s['text']}") for s in slides]
    rows.sort(key=lambda r: (r[0], r[1]))
    return "\n\n".join(r[2] for r in rows)


def _save_wav(path: Path, pcm: np.ndarray) -> None:
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.astype(np.int16).tobytes())


def _load_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as w:
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16)


def process(name: str, d: Path, pcm: np.ndarray, frames: list[dict], seconds: float, window: str = "") -> dict:
    """Запись → файлы в папке урока → study.learn. Возвращает {"say", "learned", "speech", "slides", ...}."""
    d.mkdir(parents=True, exist_ok=True)
    meta = study.get(name) or {"title": name}
    prompt = f"Онлайн-урок: {meta.get('title', '')}. {meta.get('subject', '')}".strip()
    speech: list[tuple[float, str]] = []
    errors = []
    with ThreadPoolExecutor(max_workers=2) as pool:       # слайды читаются, пока идёт расшифровка
        f_slides = pool.submit(read_slides, d, frames)
        try:
            speech = transcribe(pcm, prompt) if len(pcm) else []
        except Exception as e:  # noqa: BLE001
            core.log.warning("lesson capture: transcription failed", exc_info=True)
            errors.append(f"расшифровка речи не удалась ({e.__class__.__name__})")
        try:
            slides = f_slides.result()
        except Exception as e:  # noqa: BLE001
            slides = []
            errors.append(f"слайды не прочитались ({e.__class__.__name__})")
    if errors and len(pcm):                       # звук не потерян: можно повторить «перепиши запись урока»
        _save_wav(d / "audio.wav", pcm)
    try:
        when = dt.datetime.strptime(d.name[:19], "%Y-%m-%d %H-%M-%S").strftime("%d.%m.%Y %H:%M")
    except ValueError:
        when = d.name
    head = f"Запись урока «{meta.get('title', name)}», {when}, длительность {_mmss(seconds)}" + (f", окно «{window}»" if window else "") + "."
    (d / "transcript.txt").write_text(head + "\n\n" + "\n".join(f"[{_mmss(t)}] {x}" for t, x in speech) + "\n", encoding="utf-8")
    (d / "slides.md").write_text(f"# Слайды: {meta.get('title', name)}\n\n" + "\n\n".join(
        f"## [{_mmss(s['t'])}] ![]({'slides/' + s['file']})\n\n{s['text']}" for s in slides) + "\n", encoding="utf-8")
    merged = merge(speech, slides)
    (d / "lesson.md").write_text(head + "\n\n" + merged + "\n", encoding="utf-8")
    info = {"dir": str(d), "seconds": round(seconds), "speech": len(speech), "slides": len(slides), "frames": len(frames),
            "chars": len(merged), "errors": errors, "at": study._now()}
    with study.LOCK:
        lm = study._read(study.folder(name) / "lesson.json", None)
        if lm is not None:
            lm.setdefault("captures", []).append({**info, "dir": d.name})
            study._write(study.folder(name) / "lesson.json", lm)
    if len(merged) < 40:
        why = "; ".join(errors) if errors else "речи не расслышал и учебного текста на экране не увидел"
        return {**info, "learned": None, "say": f"Из записи учиться не по чему: {why}." +
                (" Звук сохранил, скажите «перепиши запись урока», когда будет интернет." if errors and len(pcm) else "")}
    r = study.learn(name, head + "\n\n" + merged, f"Запись урока {when}", "capture")
    bits = [f"речь {len(speech)} фрагм.", f"слайдов {len(slides)}"]
    tail = (" Не всё получилось: " + "; ".join(errors) + ". Звук сохранил, скажите «перепиши запись урока».") if errors else ""
    if r.get("duplicate"):
        return {**info, "learned": None, "say": "Эта запись уже есть в уроке." + tail}
    return {**info, "learned": r, "say": f"Урок «{meta.get('title', name)}» записан и выучен: {', '.join(bits)}, "
            f"карточек {r['cards']}, вопросов теста {r['quiz']}. Расшифровка и слайды лежат в папке урока, capture." + tail}


def latest_capture(name: str) -> Path | None:
    root = study.folder(name) / "capture"
    dirs = sorted((p for p in root.iterdir() if p.is_dir()), key=lambda p: p.name) if root.exists() else []
    return dirs[-1] if dirs else None


def reprocess(name: str) -> dict:
    """Повторная расшифровка последней записи, у которой сохранился звук (не было интернета или ключа)."""
    d = latest_capture(name)
    if not d or not (d / "audio.wav").exists():
        raise RuntimeError("Нет записи урока, которую надо расшифровать заново.")
    pcm = _load_wav(d / "audio.wav")
    frames = [{"t": _frame_time(p.name), "file": p.name, "title": ""} for p in sorted((d / "slides").glob("*.png"))]
    res = process(name, d, pcm, frames, len(pcm) / RATE)
    if res.get("learned") and not res["errors"]:
        (d / "audio.wav").unlink(missing_ok=True)
    return res


def _frame_time(fname: str) -> float:
    m = re.match(r"\d+-(\d+)-(\d+)", fname)
    return int(m.group(1)) * 60 + int(m.group(2)) if m else 0.0


def status() -> str:
    if STATE["running"]:
        t = time.time() - STATE["started"]
        return f"Записываю урок «{STATE['lesson']}»: {_mmss(t)}, слайдов {STATE['slides']}."
    if STATE["busy"]:
        return f"Урок «{STATE['lesson']}» записан, сейчас {STATE['step']}."
    if STATE["result"]:
        return STATE["result"]["say"]
    return "Сейчас я не записываю урок. Скажите «запиши урок», когда включите видео."
